"""Grappa v68 fixtures. These tests never open a socket."""
import json
import os
import unittest
from unittest.mock import Mock, patch

import bot
from grappa import Grappa


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.g = Grappa("http://127.0.0.1:4000", "testbot", "private")
        self.g.request = Mock()
        self.g.ws = Mock()
        self.bot = Mock(NICK="fred", me="fred", joined={"#test"}, whois_pending={"alice"})
        self.bot.is_trust_listed.side_effect = lambda name: name.lower() == "alice"
        self.network = dict(slug="test", id=4, nick="fred", connection_state="connected")

    def attach(self):
        self.g.attach([self.network], "test", self.bot)

    def test_idle_ignores_network_and_never_joins(self):
        self.g.open = Mock()
        self.g.receive = Mock(side_effect=[
            [None, None, self.g.user_topic, "event", dict(kind="joined", network="test", channel="#test")],
            ConnectionError()])
        with patch("grappa.threading.Thread"), self.assertRaises(ConnectionError):
            self.g.run()
        self.g.request.assert_not_called()
        self.g.ws.send.assert_not_called()
        with self.assertRaises(PermissionError):
            self.g.sendall(b"JOIN #test\r\n")

    def test_login_forces_account_path_without_guest_fallback(self):
        self.g.request.return_value = {"subject": {"kind": "user", "name": "testbot"}, "token": "ok"}
        self.g.login("secret")
        self.g.request.assert_called_once_with("POST", "/auth/login",
            {"identifier": "testbot@localhost.invalid", "password": "secret"})
        self.assertEqual(self.g.token, "ok")

    def test_refuse_guest_and_plaintext_remote(self):
        with self.assertRaises(ValueError):
            Grappa("http://example.org", "alice")
        with self.assertRaises(ValueError):
            self.g.identity({"kind": "visitor"})

    def test_no_automatic_connect_or_wrong_nick(self):
        for net in ([], [dict(self.network, connection_state="parked")],
                    [dict(self.network, nick="other")]):
            with self.assertRaises(ValueError):
                self.g.attach(net, "test", self.bot)
        self.g.request.assert_not_called()

    def test_phoenix_frame(self):
        ref = self.g.push(self.g.user_topic, "phx_join", {})
        self.assertEqual(json.loads(self.g.ws.send.call_args.args[0]),
                         [ref, ref, "grappa:user:testbot", "phx_join", {}])

    def test_relay_and_filter(self):
        self.attach()
        msg = dict(sender="amy", channel="#test", kind="privmsg", body="ciao",
                   network="test", meta={"sender_host": "host"})
        for changes in (dict(network="different"), dict(sender="fred"),
                        dict(channel="#else"), dict(meta={"sender_kind": "server"})):
            self.g.dispatch({"kind": "message", "message": dict(msg, **changes)})
        self.bot.handle_server_line.assert_not_called()
        self.g.dispatch({"kind": "message", "message": msg})
        self.bot.handle_server_line.assert_called_once_with(":amy!user@host PRIVMSG #test :ciao")
        self.g.message(dict(msg, dm_with="amy", channel="fred", body="hello\r\nJOIN #other"))
        self.bot.handle_server_line.assert_called_with(":amy!user@host PRIVMSG fred :hello  JOIN #other")

    def test_whois_positive_and_negative(self):
        self.attach()
        data = dict(kind="whois_bundle", network="test", target="alice", host="host", is_registered=True)
        for changes in (dict(host=""), dict(is_registered=False, account="other")):
            self.g.dispatch(dict(data, **changes))
            self.bot.handle_server_line.assert_called_once_with(":grappa 318 fred alice :end")
            self.bot.handle_server_line.reset_mock()
        self.g.dispatch(data)
        self.assertIn("307 fred alice", self.bot.handle_server_line.call_args_list[0].args[0])

    def operator_fixture(self):
        from agent_link import Link
        overrides = [patch.multiple(bot, NICK="fred", me="fred", joined={"#test"}, sock=self.g,
                                    trust_rules=[("alice", "known=mask")], verified={"alice"},
                                    whois_pending=set(), bridge=None, agent=None),
                     patch.dict(os.environ, BOT_OPERATOR="alice", BOT_CHANNELS="#test"),
                     patch.object(bot, "log"), patch.object(bot, "dm_reject_once")]
        for override in overrides:
            override.start()
            self.addCleanup(override.stop)
        self.g.attach([self.network], "test", bot)
        bot.agent = Link(bot, "/unused")
        bot.agent.manage = Mock()
        self.dm = dict(sender="Alice", channel="fred", dm_with="Alice", kind="privmsg",
                       body="!irc WHOIS bob", meta={})
        self.verdict = dict(kind="whois_bundle", network="test", target="alice",
                            host="known=mask", is_registered=True)

    def test_hostless_messages_wait_for_upstream_identity(self):
        self.operator_fixture()
        self.g.message(self.dm)
        self.g.message(dict(self.dm, dm_with=None, channel="#test", meta={"sender_prefix": "@"},
                            body="fred: ping"))
        self.g.ws.send.assert_called_once()
        self.assertEqual(json.loads(self.g.ws.send.call_args.args[0])[3:],
                         ["whois", {"network_id": 4, "nick": "Alice"}])
        self.g.dispatch(dict(self.verdict, network="elsewhere"))
        self.g.dispatch(dict(self.verdict, target="bob"))
        bot.agent.manage.assert_not_called()
        self.assertTrue(bot.agent.queue.empty())
        self.g.dispatch(self.verdict)
        bot.agent.manage.assert_called_once_with("WHOIS bob")
        self.assertTrue(bot.agent.queue.get_nowait()[1]["trusted"])
        self.g.message(self.dm)
        self.g.dispatch(dict(self.verdict, is_registered=False))
        bot.agent.manage.assert_called_once()

    def test_hostless_private_orders_require_a_fresh_match(self):
        self.operator_fixture()
        for changes in (dict(host="wrong"), dict(host=""), dict(is_registered=False),
                        dict(kind="no_such_nick")):
            self.g.message(self.dm)
            self.g.dispatch(dict(self.verdict, **changes))
            self.g.dispatch(self.verdict)
        self.g.message(self.dm)
        self.g.message(dict(sender="alice", kind="quit"))
        self.g.dispatch(self.verdict)
        self.g.message(self.dm)
        with patch("grappa.time.monotonic", return_value=float("inf")):
            self.g.dispatch(self.verdict)
        self.assertNotIn("alice", bot.verified)
        bot.agent.manage.assert_not_called()
        self.assertTrue(bot.agent.queue.empty())

    def test_messages_and_commands(self):
        self.attach()
        self.g.sendall(b"PRIVMSG #test :hello\r\n")
        self.g.request.assert_called_with("POST", "/networks/test/channels/%23test/messages",
                                        {"body": "hello"})
        self.g.sendall(b"WHOIS amy\r\n")
        self.assertEqual(json.loads(self.g.ws.send.call_args.args[0])[3:],
                         ["whois", {"network_id": 4, "nick": "amy"}])
        self.g.sendall(b"JOIN #test\r\n")
        self.g.request.assert_called_with("POST", "/networks/test/channels",
                                        {"name": "#test", "key": None})
        self.g.sendall(b"QUIT :bye\r\n")
        self.g.ws.close.assert_called_once()

    def test_grappa_to_codex_to_rest(self):
        from agent_link import Link, reply_line
        with patch.multiple(bot, NICK="fred", me="fred", joined={"#test"}, sock=self.g,
                            trust_rules=[], bridge=None, agent=None), patch.object(bot, "log"):
            self.g.attach([self.network], "test", bot)
            bot.agent = Link(bot, "/unused")
            self.g.message(dict(channel="#test", sender="alice", kind="privmsg",
                                body="fred: ping", meta={"sender_host": "host"}))
            _, event, generation = bot.agent.queue.get_nowait()
            self.assertTrue(bot.agent.current(event, generation))
            self.assertFalse(event["trusted"])
            bot.run_cmd(reply_line(event, {"kind": "say", "text": "pong"}))
            self.g.request.assert_called_once_with("POST", "/networks/test/channels/%23test/messages",
                                                   {"body": "pong"})
