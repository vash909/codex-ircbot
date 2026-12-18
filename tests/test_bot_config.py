"""bot.py's optional knobs: BOT_TZ and the usage command's reply."""
import os
import sys
import tempfile
import unittest
from codex_worker import usage_line

TMP = tempfile.mkdtemp()
for var, name in (("BOT_LOG", "bot.log"), ("BOT_FIFO", "bot.send"), ("BOT_TRUST", "bot.trust"),
                  ("BOT_ENV", "missing.env"), ("BOT_STARTUP", "bot.startup"),
                  ("BOT_RESERVED", "bot.reserved"), ("BOT_RESERVED_STORE", "reserved.tsv")):
    os.environ[var] = os.path.join(TMP, name)
# No defaults for these in bot.py; the same values as the other bot tests,
# whichever of them imports bot first.
os.environ["IRC_HOST"] = "irc.example.net"
os.environ["IRC_NICK"] = "claude-bot"
os.environ.pop("BOT_E2E_KEY", None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import bot  # noqa: E402


class TimeZoneTest(unittest.TestCase):
    def setUp(self):
        self._saved = (bot.TZ_NAME, bot._TZ)

    def tearDown(self):
        bot.TZ_NAME, bot._TZ = self._saved

    def test_unset_is_the_hosts_local_time(self):
        bot.TZ_NAME, bot._TZ = "", None
        bot.check_config()
        self.assertIsNone(bot._TZ)

    def test_a_zone_name_is_used(self):
        bot.TZ_NAME = "Europe/Rome"
        bot.check_config()
        self.assertEqual(str(bot._TZ), "Europe/Rome")

    def test_an_unknown_zone_stops_the_bot(self):
        for name in ("Mars/Olympus_Mons", "../etc"):
            with self.subTest(name=name):
                bot.TZ_NAME = name
                with self.assertRaises(SystemExit) as cm:
                    bot.check_config()
                self.assertIn("BOT_TZ", str(cm.exception.code))


class UsageLineTest(unittest.TestCase):
    def test_usage_windows(self):
        line = usage_line({"rateLimits": {
            "primary": {"windowDurationMins": 300, "usedPercent": 12},
            "secondary": {"windowDurationMins": 10080, "usedPercent": 40}}})
        self.assertEqual(line, "usage: 5h 12% (reset ?) · week 40% (reset ?)")

    def test_limits_without_account(self):
        self.assertEqual(usage_line({}), "usage: no readable limits")

    def test_resets_are_rendered(self):
        self.assertNotIn("reset ?", usage_line({"rateLimits": {
            "primary": {"usedPercent": 12, "resetsAt": 1796061600}}}))


if __name__ == "__main__":
    unittest.main()
