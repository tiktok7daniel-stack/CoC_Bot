"""Clash Farmer Ultimate 7.0: replay center, evidence list, meta decks in the library."""
import json
import tempfile
import unittest
from pathlib import Path

from royale import deck_library, evidence, replay_center


def session(root, name, outcomes, model="CR-Bot", deck="Hog 2.6"):
    d = Path(root) / name
    d.mkdir(parents=True)
    (d / "session.json").write_text(json.dumps({"model": model, "deck": deck, "started": 1}), encoding="utf-8")
    (d / "events.jsonl").write_text("".join(json.dumps({"outcome": o, "frame": i}) + "\n"
                                            for i, o in enumerate(outcomes)), encoding="utf-8")
    return d


class ReplayCenter(unittest.TestCase):
    def test_a_problem_in_two_sessions_is_a_pattern_and_becomes_a_case(self):
        from royale import match_history
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "sessions"
            session(root, "a", ["stale_frame", "proposal", "stale_frame"])
            session(root, "b", ["stale_frame", "worker_error"])
            rows = match_history.history(root)
            pats = replay_center.patterns(rows)
            self.assertEqual([p["kind"] for p in pats], ["stale_frame"])     # worker_error: one session, 1 event
            self.assertEqual(sorted(pats[0]["sessions"]), ["a", "b"])
            path = replay_center.make_case(pats[0], root=root, folder=Path(tmp) / "cases")
            case = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(case["kind"], "stale_frame")
            self.assertEqual(len(case["samples"]["a"]), 2)
            self.assertEqual(case["status"], "open")
            self.assertEqual(len(replay_center.cases(Path(tmp) / "cases")), 1)


class Evidence(unittest.TestCase):
    def test_every_item_has_a_known_label(self):
        items = evidence.items()
        self.assertTrue(items)
        for e in items:
            self.assertIn(e["label"], evidence.LABELS, e)
        self.assertTrue(any(e["label"] == "NOT RUN" and "Real matches" in e["what"] for e in items))
        self.assertTrue(any("Projectile" in e["what"] and e["label"] == "VERIFIED" for e in items))


class MetaInLibrary(unittest.TestCase):
    def test_meta_decks_carry_support_and_version(self):
        decks, notes = deck_library.all_decks(source="meta")
        self.assertEqual(len(decks), 184)
        for d in decks:
            self.assertIn(d["support"]["level"], ("Fully Supported", "Experimentally Supported", "Requires Training",
                                                  "Unsupported"))
            self.assertEqual(d["game_version"], "16.635.1")
        # Rune Giant / Spirit Empress / Void had id 0 before 7.0: their 9 decks were unsupported; now trainable
        self.assertFalse([d for d in decks if d["support"]["level"] == "Unsupported"])
        self.assertFalse([d for d in decks if d["support"]["evidence"] == "not tested"])   # all ran in CRForge


if __name__ == "__main__":
    unittest.main()
