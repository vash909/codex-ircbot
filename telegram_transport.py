"""Telegram Bot API long polling. One operator and an explicit group allowlist."""
from collections import defaultdict, deque
import http.client
from memory_commands import OPERATOR_ACTIONS
import json
import os
from pathlib import Path
import re
import socket
import time


class API:
    def __init__(self, token):
        self.token = token

    def call(self, method, **params):
        conn = http.client.HTTPSConnection("api.telegram.org", timeout=40)
        try:
            conn.request("POST", "/bot" + self.token + "/" + method, json.dumps(params),
                         {"Content-Type": "application/json"})
            result = json.load(conn.getresponse())
            if not result.get("ok"):
                raise RuntimeError("Telegram API error", result.get("error_code"))
            return result["result"]
        finally:
            conn.close()


class Worker:
    stream = None

    def __call__(self, event):
        try:
            if not self.stream:
                with socket.socket(socket.AF_UNIX) as sock:
                    sock.settimeout(130)
                    sock.connect("/run/codex-telegram.sock")
                    self.stream = sock.makefile("rwb")
            self.stream.write(json.dumps(event).encode() + b"\n")
            self.stream.flush()
            return json.loads(self.stream.readline(32769))
        except Exception:
            if self.stream:
                self.stream.close()
                self.stream = None
            raise


class Transport:
    def __init__(self, me, state, worker, api):
        self.me, self.state, self.worker, self.api = me, state, worker, api
        groups = state.get("groups", [state.get("group")])
        if (not isinstance(groups, list) or not groups or
                any(type(cid) is not int or cid >= 0 for cid in groups)):
            raise ValueError("Invalid Telegram group IDs")
        self.groups = frozenset(groups)
        self.mention = "@" + me["username"].lower()
        self.context = defaultdict(lambda: deque(maxlen=10))
        self.closed = set()
        self.muted = set()
        self.all_messages = os.getenv("TG_LISTEN", "mentions") == "all"

    def handle(self, msg):
        chat, sender = msg["chat"], msg.get("from", {})
        uid, cid = sender.get("id"), chat["id"]
        text = msg.get("text", "").strip()
        private = chat["type"] == "private"
        if (not uid or sender.get("is_bot") or msg.get("sender_chat") or not text
                or chat["type"] not in ("private", "group", "supergroup")
                or (private and uid != cid)):
            return
        state = self.state
        operator = uid == state.get("operator")
        first, *rest = text.split(None, 1)
        args = rest[0] if rest else ""
        cmd, at, name = first.lower().partition("@")
        if cmd.startswith("/") and at and "@" + name != self.mention:
            return
        if cmd == "/pair" or (private and not operator) or (not private and cid not in self.groups):
            return
        if msg.get("forward_origin") or msg.get("via_bot"):
            return
        topic = msg.get("message_thread_id") if msg.get("is_topic_message") else None
        target = str(cid) + ("/" + str(topic) if topic else "")
        kind = "MSG"
        if cmd.startswith("/") and cmd[1:] in OPERATOR_ACTIONS:
            if not operator:
                return
            kind = cmd[1:]
        elif cmd.startswith(("/", "!")):
            action = cmd[1:]
            if not operator or args or action not in (
                    "mute", "unmute", "close", "resume", "clear", "start", "usage", "token", "bolletta"):
                return
            if action in ("mute", "unmute"):
                (self.muted.add if action == "mute" else self.muted.discard)(target)
                self.context.pop(target, None)
                return
            if action == "close":
                self.closed.add(target)
            elif action in ("resume", "start", "clear"):
                self.closed.discard(target)
            self.context.pop(target, None)
            kind = "usage" if action in ("token", "bolletta") else action
        elif target in self.muted or target in self.closed:
            return
        label = sender.get("username") or sender.get("first_name") or str(uid)
        reply = msg.get("reply_to_message", {})
        addressed = (private or self.all_messages or reply.get("from", {}).get("id") == self.me["id"]
                     or re.search(r"(?<!\w)" + re.escape(self.mention) + r"(?!\w)", text.lower()))
        if kind == "MSG" and not addressed:
            self.context[target].append([label, text[:512]])
            return
        event = dict(kind=kind, network="telegram", target=target, nick=self.me["username"],
                     sender=label, identity=str(uid), body=text[:4096], trusted=operator,
                     private=private, encrypted=False, confirmed=False,
                     context=list(self.context.pop(target, ())))
        if kind in OPERATOR_ACTIONS:
            event.update(operator=True, args=args)
        answer = self.worker(event)
        if answer.get("kind") == "error":
            print("WORKER_ERROR", flush=True)
            return
        if answer.get("kind") not in ("say", "act", "notice") or answer.get("denied"):
            return
        body = answer["text"].strip()[:4000]
        if body and kind in OPERATOR_ACTIONS:
            self.api.call("sendMessage", chat_id=uid, text=body,
                          link_preview_options={"is_disabled": True})
        elif body:
            params = dict(chat_id=cid, text=body, reply_parameters={"message_id": msg["message_id"]})
            if topic:
                params["message_thread_id"] = topic
            self.api.call("sendMessage", **params)


def save(path, state):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(path)


def main():
    os.umask(0o077)
    api = API((Path(os.environ["CREDENTIALS_DIRECTORY"]) / "telegram.token").read_text().strip())
    state = json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"]) / "telegram.json").read_text())
    path = Path("cursor.json")
    cursor = json.loads(path.read_text()) if path.exists() else {}
    if type(state["operator"]) is not int or state["operator"] <= 0:
        raise ValueError("Invalid Telegram IDs")
    me = api.call("getMe")
    if api.call("getWebhookInfo")["url"] or me["id"] != state["bot"]:
        raise RuntimeError("Check webhook and bot identity")
    transport = Transport(me, state, Worker(), api)
    print("TELEGRAM_READY", me["username"], "groups", len(transport.groups), flush=True)
    while True:
        updates = api.call("getUpdates", offset=cursor.get("offset", 0), timeout=25,
                           allowed_updates=["message"])
        for update in updates:
            msg = update.get("message")
            # Save before sending a reply, so a restart never repeats it.
            cursor["offset"] = update["update_id"] + 1
            save(path, cursor)
            if msg and time.time() - msg["date"] < 120:
                try:
                    transport.handle(msg)
                except Exception as exc:
                    print("UPDATE_ERROR", type(exc).__name__, flush=True)


if __name__ == "__main__":
    main()
