"""Grappa v68 REST and Phoenix v2 client. No IRC connection management."""
import base64
import getpass
import http.client
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from urllib.parse import quote, urlsplit


def field(text):
    """One IRC parameter, never a prefix, target list or trailing parameter."""
    if not isinstance(text, str) or not re.fullmatch(r"[^\s,:\x00-\x1f]+", text):
        raise ValueError("invalid IRC field")
    return text


def single(text):
    if not isinstance(text, str) or any(c in text for c in "\r\n\x00"):
        raise ValueError("invalid IRC line")
    return text


class Grappa:
    def __init__(self, base, user, token=None):
        url = urlsplit(base)
        local = url.hostname in ("127.0.0.1", "::1", "localhost")
        if (url.scheme != "https" and not (local and url.scheme == "http")) or (
            not url.hostname or url.username or url.password or url.path.strip("/")
            or url.query or url.fragment
        ):
            raise ValueError("use an HTTPS origin or loopback HTTP")
        self.url = url
        self.user = field(user)
        self.token = token
        self.lock = threading.Lock()
        self.ref = 0
        self.topics = {}
        self.user_topic = "grappa:user:" + user
        self.network = None
        self.awaiting_host = {}

    def request(self, method, path, data=None):
        cls = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        conn = cls(self.url.hostname, self.url.port, timeout=10)
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        try:
            conn.request(method, path, None if data is None else json.dumps(data), headers)
            reply = conn.getresponse()
            if not 200 <= reply.status < 300:
                raise RuntimeError(f"Grappa {method} {path.split('/')[1]} HTTP {reply.status}")
            body = reply.read()
            return json.loads(body) if body else None
        finally:
            conn.close()

    def login(self, password):
        # Account-only route. A bare unknown nick can provision a guest and
        # auto-connect it to visitor networks. Never take that route.
        data = self.request("POST", "/auth/login", {
            "identifier": self.user + "@localhost.invalid", "password": password})
        self.identity(data["subject"])
        self.token = data["token"]

    def identity(self, subject):
        if subject.get("kind") != "user" or subject.get("name") != self.user:
            raise ValueError("unexpected Grappa identity")

    def check(self):
        config = self.request("GET", "/api/config")
        if not config["min_protocol_version"] <= 68 <= config["protocol_version"]:
            raise RuntimeError("Grappa protocol mismatch (need v68)")
        me = self.request("GET", "/me")
        self.identity(me.get("subject", me))
        networks = self.request("GET", "/networks")
        if not isinstance(networks, list):
            raise ValueError("unexpected networks response")
        print("GRAPPA_ACCOUNT_OK", self.user, "protocol=68", "networks=", len(networks), flush=True)
        return networks


    def push(self, topic, event, data):
        with self.lock:
            self.ref += 1
            ref = str(self.ref)
            if event == "phx_join":
                self.topics[topic] = ref
            frame = [self.topics.get(topic), ref, topic, event, data]
            self.ws.send(json.dumps(frame))
            return ref

    def subscribe(self, target):
        topic = self.user_topic + "/network:" + self.slug + "/channel:" + field(target)
        if topic not in self.topics:
            self.push(topic, "phx_join", {})

    def open(self):
        import websocket
        scheme = "wss" if self.url.scheme == "https" else "ws"
        url = f"{scheme}://{self.url.netloc}/socket/websocket?vsn=2.0.0&client_proto=68"
        token = base64.urlsafe_b64encode(self.token.encode()).decode().rstrip("=")
        self.ws = websocket.create_connection(
            url, header=["Sec-WebSocket-Protocol: base64url.bearer.phx." + token],
            suppress_origin=True, redirect_limit=0, timeout=10,
            http_no_proxy=[self.url.hostname])
        ref = self.push(self.user_topic, "phx_join", {})
        while True:
            _, seen, topic, event, data = self.receive()
            if seen == ref and topic == self.user_topic and event == "phx_reply":
                if data.get("status") != "ok":
                    raise RuntimeError("Grappa subscription rejected")
                break
        self.ws.settimeout(55)
        print("GRAPPA_WS_OK", "account only" if not self.network else self.slug, flush=True)

    def receive(self):
        raw = self.ws.recv()
        if not raw:
            raise ConnectionError("Grappa disconnected")
        frame = json.loads(raw)
        if len(frame) != 5 or frame[3] in ("phx_error", "phx_close"):
            raise ConnectionError("Grappa topic closed")
        return frame

    def heartbeat(self):
        while True:
            time.sleep(20)
            try:
                self.push("phoenix", "heartbeat", {})
            except Exception:
                self.ws.close()
                return

    def attach(self, networks, slug, bot):
        network = next((net for net in networks if net["slug"] == slug), None)
        if not network or network.get("connection_state") != "connected":
            raise ValueError("Grappa network missing or not connected. Manage it in Grappa.")
        if network["nick"].lower() != bot.NICK.lower():
            raise ValueError("IRC_NICK does not match the live Grappa nick")
        self.network = network["id"]
        self.slug = field(slug)
        self.path = "/networks/" + quote(slug, safe="") + "/channels"
        self.bot = bot

    def run(self):
        self.open()
        threading.Thread(target=self.heartbeat, daemon=True).start()
        if self.network:
            bot = self.bot
            bot.sock = self
            self.subscribe(bot.NICK)
            for channel in self.request("GET", self.path):
                if channel["joined"]:
                    name = field(channel["name"])
                    self.subscribe(name)
                    bot.joined.add(name.lower())
            bot.start_threads()
            bot.handle_server_line(f":grappa 001 {bot.NICK} :Attached")
        while True:
            _, _, topic, event, data = self.receive()
            if event == "phx_reply" and data.get("status") != "ok":
                raise ConnectionError("Grappa request rejected")
            if self.network and event == "event" and topic in self.topics:
                self.dispatch(data)

    def sendall(self, packet):
        """Socket-compatible writer. No network provisioning or state PATCH."""
        if not self.network:
            raise PermissionError("Grappa account-only mode")
        line = single(packet.decode().removesuffix("\r\n"))
        cmd, _, rest = line.partition(" ")
        target, _, body = rest.partition(" :")
        cmd = cmd.upper()
        if cmd == "WHOIS" and " " not in target:
            self.push(self.user_topic, "whois", {"network_id": self.network, "nick": field(target)})
        elif cmd == "PRIVMSG" and " :" in rest and not body.startswith("\x01"):
            self.request("POST", self.path + "/" + quote(field(target), safe="") + "/messages",
                         {"body": body})
        elif cmd == "JOIN":
            channel, _, key = rest.partition(" ")
            self.subscribe(field(channel))
            self.request("POST", self.path, {"name": channel, "key": key or None})
        elif cmd == "PART":
            self.request("DELETE", self.path + "/" + quote(field(target), safe=""),
                         {"reason": body})
        elif cmd == "QUIT":
            self.ws.close()  # detach this client, never kill the bouncer's IRC session
        else:
            self.push(self.user_topic, "raw", {"network_id": self.network, "line": line})

    def dispatch(self, event):
        bot = self.bot
        kind = event.get("kind")
        if kind == "message":
            msg = event["message"]
            if msg.get("network") == self.slug:
                self.message(msg)
            return
        if kind in ("connection_state_changed", "network_detached", "own_nick_changed"):
            if event.get("network_id") == self.network:
                if kind == "own_nick_changed":
                    nick = field(event["nick"])
                    self.subscribe(nick)
                    bot.handle_server_line(f":{bot.me} NICK :{nick}")
                else:
                    raise ConnectionError("Grappa network changed, recheck state")
            return
        if event.get("network") != self.slug:
            return
        if kind == "joined":
            channel = field(event["channel"])
            self.subscribe(channel)
            bot.handle_server_line(f":{bot.me} JOIN :{channel}")
        elif kind == "kicked":
            channel = field(event["channel"])
            bot.handle_server_line(f":{field(event['by'])} KICK {channel} {bot.me} :kicked")
        elif kind == "window_invited":
            bot.handle_server_line(f":{field(event['inviter'])} INVITE {bot.me} :{field(event['channel'])}")
        elif kind == "whois_bundle":
            nick = field(event["target"])
            held = self.awaiting_host.pop(nick.lower(), None)
            # Grappa provides the upstream verdict and host. Never manufacture
            # identity from a cached nick list or from message text.
            if nick.lower() not in bot.whois_pending:
                return
            if held and time.monotonic() > held[0]:
                bot.handle_server_line(f":grappa 318 {bot.me} {nick} :end")
                return
            host = event.get("host")
            if host and bot.host_matches(nick, field(host)):
                if event.get("is_registered") is True:
                    bot.handle_server_line(f":grappa 307 {bot.me} {nick} :identified")
                elif event.get("account") and event["account"].lower() == nick.lower():
                    bot.handle_server_line(f":grappa 330 {bot.me} {nick} {nick} :identified")
            bot.handle_server_line(f":grappa 318 {bot.me} {nick} :end")
            if held:
                # With no positive services verdict, keep the host empty.
                # The normal IRC gates then reject private orders.
                resolved = host if nick.lower() in bot.verified else ""
                for sender, line in held[1]:
                    bot.handle_server_line(f":{sender}!user@{resolved} {line}")
        elif kind == "no_such_nick":
            nick = field(event.get("nick") or event["target"])
            self.awaiting_host.pop(nick.lower(), None)
            bot.handle_server_line(f":grappa 318 {bot.me} {nick} :end")

    def message(self, msg):
        bot = self.bot
        meta = msg.get("meta") or {}
        nick = msg.get("sender")
        kind = msg.get("kind")
        if not nick or kind not in {"privmsg", "notice", "action", "join", "part", "quit", "nick_change"}:
            return
        if meta.get("sender_kind") == "server" or (nick.lower() == bot.me.lower() and kind != "part"):
            return
        if any(c in nick for c in "!@") or not re.fullmatch(r"[^\s,:\x00-\x1f]+", nick):
            return
        host = meta.get("sender_host") or ""
        if host:
            field(host)
        channel = msg.get("channel", "")
        body = (msg.get("body") or "").replace("\r", " ").replace("\n", " ").replace("\0", "")
        if kind in ("privmsg", "notice", "action"):
            if msg.get("dm_with"):
                if msg["dm_with"].lower() != nick.lower():
                    return
                target = bot.me
            elif channel.startswith(("#", "&")) and channel.lower() in bot.joined:
                target = field(channel)
            else:
                return
            verb = "NOTICE" if kind == "notice" else "PRIVMSG"
            if kind == "action":
                body = "\x01ACTION " + body + "\x01"
            line = f"{verb} {target} :{body}"
        elif kind == "nick_change":
            line = "NICK :" + field(meta["new_nick"])
        elif kind == "quit":
            line = "QUIT :" + body
        else:
            if not channel.startswith(("#", "&")):
                return
            line = kind.upper() + " " + field(channel)
        key = nick.lower()
        if kind in ("part", "quit", "nick_change", "join"):
            self.awaiting_host.pop(key, None)
        if kind == "privmsg" and not host and bot.is_trust_listed(nick):
            # Grappa v68 often supplies only a channel rank in sender_prefix.
            # Coalesce a short burst behind one fresh upstream identity check.
            now = time.monotonic()
            held = self.awaiting_host.get(key)
            if not held or now > held[0]:
                held = self.awaiting_host[key] = (now + 10, [])
                bot.verified.discard(key)
                bot.whois_pending.add(key)
                bot.send_raw(f"WHOIS {nick}")
            if len(held[1]) < 8:
                held[1].append((nick, line))
            return
        bot.handle_server_line(f":{nick}!user@{host} {line}")


def main():
    directory = Path(os.environ.get("CREDENTIALS_DIRECTORY", "."))
    token_path = Path(os.environ.get("GRAPPA_TOKEN_FILE", directory / "grappa.token"))
    client = Grappa(os.environ["GRAPPA_URL"], os.environ["GRAPPA_USER"],
                    token_path.read_text().strip())
    networks = client.check()
    if os.environ.get("GRAPPA_NETWORK"):
        import bot
        if bot.NICKSERV_PASS or bot.SASL or bot.E2E_KEY:
            sys.exit("Grappa manages upstream authentication and intercepts Olm. Use direct TLS for BOT_E2E_KEY.")
        client.attach(networks, os.environ["GRAPPA_NETWORK"], bot)
        bot.prepare()
    client.run()


def login():
    _, _, url, user, filename = sys.argv
    path = Path(filename)
    if path.exists():
        raise FileExistsError("choose a new token file")
    client = Grappa(url, user)
    client.login(getpass.getpass("Grappa password: "))
    client.check()
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as out:
        out.write(client.token + "\n")
    print("Grappa account token stored privately.")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "login":
        login()
    elif len(sys.argv) == 1:
        main()
    else:
        sys.exit("Usage: grappa.py login URL USER NEW_TOKEN_FILE")
