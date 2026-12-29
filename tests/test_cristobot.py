import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import cristobot
from codex_worker import answer, vocabulary


class VocabularyTest(unittest.TestCase):
    def test_filter_and_dedup(self):
        rows = [None, {}, {"txt": None}, {"txt": 5}, {"txt": "Una"},
                {"txt": "Uno due tre quattro"}, {"txt": "  DUE  Parole "},
                {"txt": "due parole"}, {"txt": "Tre parole così", "author": "private"},
                {"txt": "http://example.org link"}, {"txt": "x " + "y" * 50},
                {"txt": "<tag> injection"}, {"txt": "test\u200b nome"}]
        self.assertEqual(cristobot.phrases(rows), ["due parole", "tre parole così"])

    @patch("cristobot.http.client.HTTPSConnection")
    def test_get_fixed_origin_and_refuse_redirect(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.status = 302
        with self.assertRaises(ValueError):
            cristobot.fetch("dio", "test")
        connect.assert_called_once_with("diostronzo.org", timeout=1.5)
        conn.request.assert_called_once_with("GET", "/dio.json",
                                             headers={"Authorization": "Basic test"})
        conn.close.assert_called_once()
        with self.assertRaises(ValueError):
            cristobot.fetch("../other", "test")
        response.status = 200
        response.read.return_value = b'[{"txt":"due parole", "who":"private"}]'
        self.assertEqual(cristobot.fetch("dio", "test"), ["due parole"])

    # Keep the empty fixture on a different category from the only cached pool.
    @patch("cristobot.random.shuffle", new=lambda items: None)
    def test_one_get_per_draw_with_cache_and_rotation(self):
        pool = ["test " + chr(97+i) + chr(97+j) for i in range(12) for j in range(15)]
        load = Mock(side_effect=[pool, OSError(), []] + [pool] * 8)
        sampler = cristobot.Sampler(load)
        seen = set()
        for i in range(11):
            result = sampler.sample()
            self.assertTrue(5 <= len(result) <= 10)
            self.assertEqual(len(result), len(set(result)))
            self.assertFalse(seen.intersection(result))
            seen.update(result)
            self.assertEqual(load.call_count, i+1)
        self.assertEqual({c.args[0] for c in load.call_args_list[1:]}, set(cristobot.TARGETS))

    @patch.dict(os.environ, BOT_VOCAB_SOCKET="/nonexistent/vocab.sock")
    def test_unavailable_socket(self):
        self.assertEqual(vocabulary(), [])

    @patch.dict(os.environ, BOT_VOCAB_SOCKET="/example")
    @patch("codex_worker.vocabulary", side_effect=[["one two"], ["three four"]])
    def test_every_chat_turn_not_commands(self, vocab):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "AGENTS.md").write_text("persona")
            server = Mock(cwd=base)
            server.thread.return_value = "thread"
            server.turn.return_value = dict(kind="silent", text="")
            event = dict(network="test", target="#test", private=False, trusted=False)
            for value in ("one two", "three four"):
                answer(server, dict(event, kind="MSG"), base)
                self.assertEqual(server.turn.call_args.args[1]["cristobot"], [value])
            answer(server, dict(event, kind="memory", operator=True, trusted=True, args="help"), base)
            answer(server, dict(event, kind="clear"), base)
            self.assertEqual(vocab.call_count, 2)
