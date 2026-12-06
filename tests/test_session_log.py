"""6.9.87: every Live model session keeps what the model saw and what was played, after Stop."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.session_log import SessionLog  # noqa: E402


class SessionLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        self.addCleanup(self.dir.cleanup)

    def test_events_and_plays_are_kept_after_close(self):
        log = SessionLog("CR-Bot v0.5", "Hog 2.6", "ldplayer", root=self.root, clock=lambda: 1796567000.0)
        log.event(b'{"frame": 12, "outcome": "proposal", "decision": {"card": "hog-rider"}}')
        log.event(b'not json')
        log.play({"frame": 12, "outcome": "proposal"}, "PLAYED \xb7 hog-rider → (0.30, 0.45) \xb7 #1")
        log.close()
        folder, = self.root.iterdir()
        meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["model"], meta["deck"], meta["device"]), ("CR-Bot v0.5", "Hog 2.6", "ldplayer"))
        self.assertIn("ended", meta)
        events = (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(line)["frame"] for line in events], [12])
        play, = [json.loads(line) for line in (folder / "plays.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual((play["frame"], play["result"]), (12, "PLAYED"))
        self.assertIn("hog-rider", play["text"])

    def test_each_finished_battle_is_kept_with_its_result(self):
        log = SessionLog("CR-Bot v0.5", "Hog 2.6", "ldplayer", root=self.root, clock=lambda: 1796567000.0)
        log.result({"battle": 1, "seconds": 181.5, "result": "loss", "stats": {"battles": 1, "losses": 1}})
        log.result({"battle": 2, "seconds": 95.0, "result": None, "stats": {"battles": 2, "losses": 1}})
        folder, = self.root.iterdir()
        rows = [json.loads(line) for line in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(r["battle"], r["result"]) for r in rows], [(1, "loss"), (2, None)])

    def test_only_the_latest_sessions_are_kept(self):
        for second in range(5):
            SessionLog("m", "d", "x", root=self.root, keep=3, clock=lambda s=second: 1796567000.0 + s).close()
        self.assertEqual(len(list(self.root.iterdir())), 3)

    def test_a_full_disk_never_stops_the_session(self):
        log = SessionLog("m", "d", "x", root=self.root / "missing" / "\0bad", clock=lambda: 1.0)
        log.event(b'{"frame": 1}')
        log.play({"frame": 1}, "SKIP \xb7 too soon")
        log.close()


if __name__ == "__main__":
    unittest.main()
