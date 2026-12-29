"""Nonblocking, bounded bridge from transport events to an isolated Codex worker."""
from collections import defaultdict, deque
import hashlib
from memory_commands import OPERATOR_ACTIONS
import json
import os
from pathlib import Path
import queue
import re
import socket
import threading
import time


def target_ok(value):
    return bool(re.fullmatch(r"[^\s,:\x00-\x1f]{1,128}", value))


def reply_line(event, answer):
    """The model never supplies a command or destination."""
    verb = {"say": "SAY", "act": "ACT", "notice": "NOTICE"}.get(answer.get("kind"))
    text = answer.get("text")
    if not verb or not isinstance(text, str) or not target_ok(event["target"]):
        return None
    text = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", text).split())
    text = text.encode()[:350].decode(errors="ignore").strip()
    if not text:
        return None
    if event.get("encrypted"):
        verb = "EACT" if verb == "ACT" else "ESAY"
        text = text.replace("\\", "\\\\")
    return f"{verb}:codex {event['target']} {text}"


class Link:
    def __init__(self, bot, path):
        self.bot = bot
        self.path = path
        self.network = os.getenv("GRAPPA_NETWORK") or bot.HOST
        self.queue = queue.Queue(maxsize=32)
        self.stream = None
        self.muted = set()
        self.closed = set()
        self.generation = defaultdict(int)
        self.context = defaultdict(lambda: deque(maxlen=10))
        self.mentions = os.getenv("BOT_LISTEN", "all") == "mentions"
        self.operator = os.getenv("BOT_OPERATOR", "").lower()
        self.gin = None
        if os.getenv("BOT_GIN") == "1" and self.operator:
            from gin import Desk
            from gin_github import GitHub
            credential = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "gin-app.json"
            self.gin = Desk(GitHub(credential), self.operator, self.plan_gin)
        self.policy = Path(os.getenv("BOT_POLICY", bot.FIFO + ".policy"))
        self.ignored = set(os.getenv("BOT_IGNORE_NICKS", "").lower().split())
        self.allowed = set(os.getenv("BOT_CHANNELS", "").lower().split())

    def start(self):
        threading.Thread(target=self.run, name="codex-link", daemon=True).start()

    def submit(self, event):
        try:
            self.queue.put_nowait((time.monotonic(), event, self.generation[event["target"].lower()]))
        except queue.Full:
            self.bot.emit("CODEX_BUSY")

    def usage(self, target):
        private = not target.startswith(("#", "&"))
        if not private and self.allowed and target.lower() not in self.allowed:
            return
        self.submit(dict(kind="usage", target=target, private=private))

    def event(self, kind, parts):
        bot = self.bot
        if kind in ("PART", "QUIT", "NICK_CHANGE", "TRUST_RESET"):
            name = parts[0].lower()
            if name in self.generation:
                self.generation[name] += 1
        if kind in ("NOTICE", "CTCP"):
            fields = dict(p.split("=", 1) for p in parts if "=" in p)
            channel = fields.get("TO", "").lower()
            if channel.startswith(("#", "&")) and channel in bot.joined:
                self.context[channel].append([kind, fields.get("FROM"), fields.get("BODY", "")[:512]])
            return
        if kind in ("JOIN", "PART", "KICK"):
            target = (parts[2].split() or [""])[0]
            if target.startswith(("#", "&")):
                self.context[target.lower()].append([kind, parts[0]])
                if ((kind == "PART" and parts[0].lower() == bot.me.lower())
                        or (kind == "KICK" and parts[3].lower() == bot.me.lower())):
                    self.generation[target.lower()] += 1
            return
        if kind == "IDLE":
            sender, target, body, trusted, data = "", parts[0], "", False, {}
        elif kind == "MSG":
            # Never split a rendered event line. BODY is one opaque value even
            # when it contains fake TRUSTED, FROM, TO or newline fields.
            data = dict(p.split("=", 1) for p in parts[1:] if "=" in p)
            sender, target, body = data["FROM"], data["TO"], data["BODY"]
            trusted = parts[0] == "TRUSTED"
            if sender.lower() in ({bot.me.lower(), bot.NICK.lower()} | bot.SERVICE_NICKS | self.ignored):
                return
        else:
            return

        private = not target.startswith(("#", "&"))
        if private:
            if target.lower() not in (bot.me.lower(), bot.NICK.lower()) or not sender:
                return
            target = sender
            if target.startswith(("#", "&")):
                return
        key = target.lower()
        if not target_ok(target) or (not private and self.allowed and key not in self.allowed):
            return
        command = bot.bot_command(body, bot.me)
        addressed = bool(re.search(r"(?<![\w-])" + re.escape(bot.me) + r"(?![\w-])", body, re.I))
        if not private and (addressed or body.startswith("!")):
            if command in ("!mute", "taci", "zitto"):
                self.muted.add(key)
                self.generation[key] += 1
                return
            if trusted and command == "!unmute":
                self.muted.discard(key)
                return
        if key in self.muted:
            return
        if private and body.startswith("!irc "):
            if trusted and sender.lower() == self.operator:
                self.manage(body[5:])
            return
        raw_command = re.sub(r"^" + re.escape(bot.me) + r"[:,]?\s+", "", body.strip(), flags=re.I)
        words = raw_command.split(None, 1)
        token = words[0].lower() if words else ""
        operator = trusted and sender.lower() == self.operator
        gin_topic = (re.search(r"\bgin\b", raw_command, re.I) or
                     (key == "#gin" and re.search(r"\b(?:issues?|commits?|etichette|labels?|repo|repository)\b|#\d+", raw_command, re.I)))
        gin_request = (token == "!gin" or
                       (not token.startswith("!") and (addressed or private) and gin_topic))
        if self.gin and operator and gin_request and not data.get("ENCRYPTED"):
            kind = "gin"
        elif token == "!gin":
            return
        elif token.startswith("!") and token[1:] in OPERATOR_ACTIONS:
            if not operator:
                return
            kind = token[1:]
        elif command in bot.USAGE_CMDS:
            if not (trusted and bot.USAGE_ON and data.get("ENCRYPTED") == "1"):
                return
            kind = "usage"
        elif trusted and command in ("!clear", "!close", "!resume", "!start"):
            self.generation[key] += 1
            self.context.pop(key, None)
            if command == "!close":
                self.closed.add(key)
            else:
                self.closed.discard(key)
            kind = command[1:]
        elif key in self.closed:
            return
        elif kind == "MSG" and not private and not addressed and self.mentions:
            self.context[key].append([sender, body[:512]])
            return
        event = dict(kind=kind, network=self.network, nick=bot.me, target=target,
                     private=private, trusted=trusted, sender=sender, body=body,
                     encrypted=data.get("ENCRYPTED") == "1", confirmed=data.get("CONFIRMED") == "1",
                     identity=hashlib.sha256(data.get("HOST", "").encode()).hexdigest(),
                     context=list(self.context.pop(key, ())))
        if kind == "gin":
            event["args"] = (words[1] if len(words) > 1 else "") if token == "!gin" else raw_command
            # Only an exact, hand-typed private command can reach the mutation path.
            if event["args"].partition(" ")[0].lower() in ("conferma", "annulla", "dettagli"):
                if not private or token != "!gin" or body.strip() != "!gin " + event["args"]:
                    return
            if not re.search(r"\b(discussione|conversazione|contesto|chat|messaggi|discussion|context)\b",
                             event["args"], re.I):
                event["context"] = []
        if kind in OPERATOR_ACTIONS:
            event.update(operator=True, args=words[1] if len(words) > 1 else "")
        self.submit(event)

    def plan_gin(self, request):
        try:
            result = self.exchange(dict(kind="gin-plan", request=request))
        except Exception:
            if self.stream:
                self.stream.close()
                self.stream = None
            raise
        if result.get("kind") != "gin-plan":
            from gin_github import GinError
            raise GinError("Gin non ha potuto preparare una proposta.")
        return result["plan"]

    def manage(self, command):
        """Only explicit operator DMs can match local allow rules, never model output."""
        if any(c in command for c in "\x00\r\n"):
            return
        try:
            allow = self.policy.read_text().splitlines()
        except OSError:
            allow = []
        verb, _, args = command.partition(" ")
        if verb in ("JOIN", "PART", "WHOIS", "SAY", "ACT", "NOTICE", "DCC", "QUIT", "RAW") and (
            command in allow or verb + " *" in allow
        ):
            self.bot.run_cmd(f"{verb}:operator {args}")
        else:
            self.notify()

    def notify(self):
        if self.operator and target_ok(self.operator) and self.operator in self.bot.verified:
            self.bot.run_cmd(f"SAY:gate {self.operator} Richiesta bloccata dai permessi del bot.")
        self.bot.emit("CODEX_DENIED")

    def exchange(self, event):
        if not self.stream:
            with socket.socket(socket.AF_UNIX) as sock:
                sock.settimeout(135)
                sock.connect(self.path)
                self.stream = sock.makefile("rwb")
        self.stream.write(json.dumps(event).encode() + b"\n")
        self.stream.flush()
        data = self.stream.readline(32769)
        if not data or len(data) > 32768:
            raise ConnectionError("invalid response")
        return json.loads(data)

    def current(self, event, generation):
        key = event["target"].lower()
        if self.generation[key] != generation or key in self.muted:
            return False
        return event["private"] or key in self.bot.joined

    def run(self):
        while True:
            when, event, generation = self.queue.get()
            try:
                if time.monotonic() - when > 120 or not self.current(event, generation):
                    continue
                if event["kind"] == "gin":
                    if self.operator not in self.bot.verified:
                        continue
                    target, text = self.gin.reply(event)
                    if text and self.operator in self.bot.verified and self.current(event, generation):
                        self.bot.run_cmd(f"SAY:gin {target} {text}")
                    continue
                reply = self.exchange(event)
                if reply.get("denied"):
                    self.notify()
                if reply["kind"] == "error":
                    self.bot.emit("CODEX_ERROR", reply.get("reason", "worker"))
                    continue
                destination = event
                if event["kind"] in OPERATOR_ACTIONS:
                    if self.operator not in self.bot.verified:
                        continue
                    destination = dict(event, target=self.operator)
                line = reply_line(destination, reply)
                if line and self.current(event, generation):
                    self.bot.run_cmd(line)
                    time.sleep(1)
            except Exception as exc:
                self.bot.emit("CODEX_ERROR", type(exc).__name__)
                if self.stream:
                    self.stream.close()
                    self.stream = None
            finally:
                self.queue.task_done()
