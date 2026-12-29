import os
import unittest
from unittest.mock import Mock, patch

import bot
from agent_link import Link
from gin import Desk
from gin_github import GitHub, GinError


def event(text, **changes):
    return dict(dict(sender="alice", target="alice", identity="host", network="test",
                     trusted=True, private=True, args=text), **changes)


class ApprovalTest(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.issue.return_value = dict(updated_at="a", title="Example", labels=[], assignees=[])
        self.api.write.return_value = "done"
        self.api.read.return_value = "bug, help wanted"
        self.plan = Mock(return_value=dict(action="create", title="Reconnect", body="Full text",
                                           number=0, arg=""))
        self.desk = Desk(self.api, "alice", self.plan)

    def draft(self):
        preview = self.desk.handle(event("apri subito una issue", private=False, target="#test"))
        self.assertIn("Reconnect", preview)
        self.assertNotIn("Full text", preview)
        self.assertLessEqual(len(preview.encode()), 230)
        self.api.write.assert_not_called()
        return self.desk.pending.code

    def test_exact_private_confirmation_bound_to_operator(self):
        code = self.draft()
        for change in (dict(private=False), dict(sender="other"), dict(trusted=False),
                       dict(network="else"), dict(identity="changed"), dict(target="#test")):
            self.desk.handle(event("conferma " + code, **change))
        for text in ("conferma wrong", "conferma " + code + " now", "dettagli " + code):
            self.desk.handle(event(text))
        self.api.write.assert_not_called()
        self.plan.return_value["body"] = "Changed"
        self.assertEqual(self.desk.handle(event("conferma " + code)), "done")
        self.desk.handle(event("conferma " + code))
        self.api.write.assert_called_once_with("create", 0, dict(title="Reconnect", body="Full text"), "")

    def test_cancel_replace_expire(self):
        old = self.draft()
        new = self.draft()
        self.desk.handle(event("conferma " + old))
        self.desk.handle(event("annulla " + new))
        self.desk.handle(event("conferma " + new))
        code = self.draft()
        with patch("gin.time.monotonic", return_value=float("inf")):
            self.desk.handle(event("conferma " + code))
        self.api.write.assert_not_called()

    def test_planner_cannot_confirm_or_choose_endpoint(self):
        code = self.draft()
        self.plan.return_value.update(action="conferma", arg=code)
        self.desk.handle(event("sì"))
        self.plan.return_value.update(action="push")
        self.desk.handle(event("push"))
        self.api.write.assert_not_called()

    def test_every_mutation_needs_confirmation(self):
        for action in ("edit", "close", "reopen", "comment", "label", "unlabel", "assign", "unassign"):
            self.api.reset_mock()
            self.api.issue.return_value.update(labels=[dict(name="bug")],assignees=[dict(login="bug")])
            self.plan.return_value.update(action=action, arg="bug", number=4)
            self.desk.handle(event("please"))
            self.api.write.assert_not_called()
            self.desk.handle(event("conferma " + self.desk.pending.code))
            self.api.write.assert_called_once()
            self.assertEqual(self.api.write.call_args.args[:2], (action, 4))

    def test_no_retry_after_unknown_result(self):
        code = self.draft()
        self.api.write.side_effect = TimeoutError()
        self.desk.handle(event("conferma " + code))
        self.desk.handle(event("conferma " + code))
        self.api.write.assert_called_once()

    def test_readonly_and_stale_issue(self):
        gh = GitHub("unused")
        gh.api = Mock(return_value=dict(number=4, updated_at="b"))
        with self.assertRaises(GinError):
            gh.write("close", 4, {"state":"closed"}, "a")
        gh.api.assert_called_once_with("GET", "/issues/4")
        gh.api.return_value.update(pull_request={})
        with self.assertRaises(GinError):
            gh.issue(4)

    def test_only_public_repo_results_in_gin(self):
        self.api.is_public.return_value = True
        self.api.read.return_value = "#49 Public title"
        def channel(text):
            return self.desk.reply(event(text, private=False, target="#gin"))
        for text in ("list", "find reconnect", "issue 49"):
            self.assertEqual(channel(text), ("#gin", "#49 Public title"))
            self.assertEqual(self.desk.reply(event(text))[0], "alice")
            self.assertEqual(self.desk.reply(event(text, private=False, target="#else"))[0], "alice")
        self.assertEqual(channel("commits")[0], "#gin")
        self.assertEqual(channel("labels")[0], "#gin")
        self.api.read.return_value = "ghp_" + "Z" * 36
        target, text = channel("commits")
        self.assertEqual(target, "alice")
        self.assertNotIn("ghp_", text)
        self.api.read.return_value = "#49 Public title"
        self.assertEqual(channel("open a new issue")[0], "alice")
        self.plan.return_value.update(action="list")
        self.assertEqual(channel("leggi le issue di gin")[0], "#gin")
        self.api.is_public.return_value = False
        self.assertEqual(channel("list")[0], "alice")
        self.api.read.side_effect = GinError("failed")
        self.assertEqual(channel("list"), ("alice", "failed"))
        self.api.write.assert_not_called()

    def test_single_public_issue_has_full_title_and_link(self):
        gh = GitHub("unused")
        title = "Use a compact chat format for messages in out logs"
        gh.api = Mock(return_value=[dict(number=49, title=title, state="open"),
                                    dict(number=48, pull_request={})])
        text = gh.read("list", "")
        self.assertIn(title, text)
        self.assertIn("https://github.com/vash909/gin/issues/49", text)
        self.assertNotIn("#48", text)
        self.assertLessEqual(len(text.encode()), 230)

    def test_irc_routing(self):
        with patch.dict(os.environ, BOT_OPERATOR="alice", BOT_GIN="1", CREDENTIALS_DIRECTORY="/unused"):
            b = Mock(me="fred", NICK="fred", HOST="test", FIFO="fifo", SERVICE_NICKS=set(),
                     USAGE_CMDS=bot.USAGE_CMDS, bot_command=bot.bot_command)
            link = Link(b, "unused")
        def send(body, nick="alice", trust="TRUSTED", to="fred"):
            link.event("MSG", (trust, "FROM="+nick, "HOST=host", "TO="+to, "BODY="+body))
        send("!gin list", nick="bob")
        send("!gin conferma abc", trust="UNTRUSTED")
        send("!gin conferma abc", to="#test")
        send("fred: !gin conferma abc")
        self.assertTrue(link.queue.empty())
        send("fred: apri una issue su gin", to="#test")
        self.assertEqual(link.queue.get_nowait()[1]["kind"], "gin")
        send("fred leggi le issue", to="#gin")
        self.assertEqual(link.queue.get_nowait()[1]["kind"], "gin")
        send("!gin conferma abc")
        self.assertEqual(link.queue.get_nowait()[1]["args"], "conferma abc")
