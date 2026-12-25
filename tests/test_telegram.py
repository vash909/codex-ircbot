import os
import unittest
from unittest.mock import Mock, patch

from telegram_transport import Transport


class TelegramTest(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.worker = Mock(return_value={"kind": "say", "text": "ok", "chat_id": 99})
        with patch.dict(os.environ, TG_LISTEN="mentions"):
            self.t = Transport(dict(id=8, username="ExampleBot"), dict(operator=1, group=-100),
                               self.worker, self.api)

    def send(self, text, uid=2, cid=-100, **kw):
        msg = {"chat": dict(id=cid, type="private" if cid > 0 else "supergroup"),
               "from": dict(id=uid, username="same_name"), "text": text, "message_id": 12}
        self.t.handle(dict(msg, **kw))

    def test_group_allowlist_and_separate_context(self):
        self.t = Transport(dict(id=8, username="ExampleBot"), dict(operator=1, groups=[-100, -102]),
                           self.worker, self.api)
        self.t.all_messages = False
        self.send("first room")
        self.send("@examplebot hi", cid=-102)
        self.assertEqual(self.worker.call_args.args[0]["context"], [])
        self.assertEqual(self.api.call.call_args.kwargs["chat_id"], -102)
        self.send("/mute", uid=1, cid=-102)
        self.send("@examplebot hi", cid=-102)
        self.send("@examplebot hi", uid=1, cid=-103)
        self.worker.assert_called_once()
        self.send("@examplebot hi")
        self.assertEqual(self.worker.call_args.args[0]["context"], [["same_name", "first room"]])
        self.assertEqual(self.api.call.call_args.kwargs["chat_id"], -100)

    def test_invalid_allowlist(self):
        for groups in ([], None, "-100", [-100, 1], [True]):
            with self.assertRaises(ValueError):
                Transport(dict(id=8, username="ExampleBot"), dict(operator=1, groups=groups),
                          self.worker, self.api)

    def test_isolation(self):
        self.send("@ExampleBot hello", cid=-101)
        self.send("hello", cid=2)
        self.send("/usage")
        self.send("/pair secret", uid=1, cid=1)
        self.send("/usage@another", uid=1)
        self.send("@ExampleBot hello", uid=1, sender_chat={"id": -4})
        self.send("@ExampleBot hi", uid=1, forward_origin={"type": "user"})
        self.send("@ExampleBot hi", **{"from": {"is_bot": True, "id": 9}})
        self.worker.assert_not_called()
        self.api.call.assert_not_called()

    def test_context_and_destination(self):
        self.send("hello")
        self.send("@examplebot2 hi")
        self.worker.assert_not_called()
        self.send("@EXAMPLEBOT hi")
        event = self.worker.call_args.args[0]
        self.assertEqual(len(event["context"]), 2)
        self.assertFalse(event["trusted"])
        self.assertEqual(event["network"], "telegram")
        self.api.call.assert_called_once_with("sendMessage", chat_id=-100, text="ok",
                                              reply_parameters={"message_id": 12})

    def test_topics_and_replies(self):
        self.send("hello", is_topic_message=True, message_thread_id=7)
        self.send("reply", reply_to_message={"from": {"id": 8}},
                  is_topic_message=True, message_thread_id=9)
        event = self.worker.call_args.args[0]
        self.assertEqual(event["context"], [])
        self.assertEqual(event["target"], "-100/9")
        self.assertEqual(self.api.call.call_args.kwargs["message_thread_id"], 9)

    def test_memory_only_for_operator_in_private_reply(self):
        for cmd in ("/search test", "/remember abc", "/memory", "/recall abc", "/forget xyz"):
            self.send(cmd)
            self.send(cmd, uid=1, cid=-999)
            self.send(cmd, uid=1, forward_origin={"type": "user"})
        self.worker.assert_not_called()
        self.send("/remember@ExampleBot Test ABC", uid=1)
        event = self.worker.call_args.args[0]
        self.assertTrue(event["operator"])
        self.assertEqual((event["target"], event["args"]), ("-100", "Test ABC"))
        self.assertEqual(self.api.call.call_args.kwargs["chat_id"], 1)
        self.assertNotIn("reply_parameters", self.api.call.call_args.kwargs)

    def test_private_search_reply(self):
        self.send("/search@ExampleBot Test ABC", uid=1)
        event = self.worker.call_args.args[0]
        self.assertEqual((event["kind"], event["args"]), ("search", "Test ABC"))
        self.assertEqual(self.api.call.call_args.kwargs["chat_id"], 1)

    def test_operator(self):
        self.send("/mute", uid=1)
        self.send("/unmute")
        self.send("@examplebot hi")
        self.worker.assert_not_called()
        self.send("/unmute@ExampleBot", uid=1)
        self.send("@examplebot hi", uid=1)
        self.assertTrue(self.worker.call_args.args[0]["trusted"])
        self.send("!usage", uid=1, cid=1)
        event = self.worker.call_args.args[0]
        self.assertEqual(event["kind"], "usage")
        self.assertTrue(event["private"])

    def test_silence(self):
        for result in ({"kind":"silent"}, {"kind":"say", "denied":True}, {"kind":"raw"}):
            self.worker.return_value = result
            self.send("@examplebot hi")
        self.api.call.assert_not_called()
