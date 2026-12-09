"""FirstLight's models in CRForge. The battles run in CRForge's own Python, where the models and the game tables are."""
import importlib.util
import json
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import firstlight_sim as F, simulation as S, sim_session as W, sim_train as T  # noqa: E402

READY = (importlib.util.find_spec("crforge_env") is not None and all(not m["why"] for m in F.available())
         and next(r for r in S.status() if r["key"] == "crforge")["battles"])


class ChoiceTest(unittest.TestCase):
    def test_a_specialist_plays_its_own_deck_only(self):
        decks = S.decks()
        model = F.FirstLight("hog-specialist-1", "python", ".", "x/y/z.pt", F.RELEASED["hog-specialist-1"])
        model.check_deck(decks["hog"])
        with self.assertRaisesRegex(ValueError, "Hog 2.6"):
            model.check_deck(decks["native"])

    def test_it_never_plays_on_another_engine(self):
        model = F.FirstLight("general", "python", ".", "x/y/z.pt", F.RELEASED["general"])
        with self.assertRaisesRegex(ValueError, "CRForge only"):
            model.begin(object(), 0)

    def test_a_checkpoint_of_another_model_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "manifest.json").write_text(json.dumps({"model": "board", "sha256": "0"}))
            with self.assertRaises(ValueError):
                F.policy("general", Path(folder) / "policy.pt")

    def test_changed_weights_are_refused_before_they_are_opened(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "policy.pt"
            path.write_bytes(b"not it")
            with self.assertRaisesRegex(ValueError, "not the one"):
                F.serve(path, F.RELEASED["general"], "cpu", [], lambda row: None)


@unittest.skipUnless(READY, "needs CRForge's Python, its game tables and FirstLight's models")
class BattleTest(unittest.TestCase):
    def test_what_a_model_is_told_does_not_depend_on_what_the_enemy_hides(self):
        decks = S.decks()
        told = [S.CRForgeBattle((decks["hog"], decks[d]), 5).seat_state(0) for d in ("hog", "native")]
        self.assertEqual(json.dumps(told[0]), json.dumps(told[1]))

    def test_a_watched_battle_is_replayed_the_same_and_nothing_is_left_running(self):
        with tempfile.TemporaryDirectory() as home:
            events, opened, real = [], [], F.FirstLight.ask

            def ask(model, row):
                out = real(model, row)
                if model.process is not None and model.process not in opened:
                    opened.append(model.process)
                return out
            args = ["watch", "--engine", "crforge", "--policy", "general", "--opponent", "everlight"]
            with unittest.mock.patch.object(F.FirstLight, "ask", ask):
                self.assertEqual(W.run(W.parse(args), W.Control(0), events.append, Path(home)), 0, events[-2:])
            self.assertEqual(len(opened), 2)
            self.assertTrue(all(p.poll() is not None for p in opened))
            result = next(e for e in events if e["event"] == "result")
            self.assertEqual(result["refused"], [0, 0])
            self.assertGreater(min(result["plays"]), 5)
            again = []
            W.run(W.parse(["replay", "--file", result["replay"]]), W.Control(0), again.append, Path(home))
            self.assertIs(next(e for e in again if e["event"] == "result")["same_as_recorded"], True)

    def test_it_learns_and_what_it_learned_plays(self):
        with tempfile.TemporaryDirectory() as home:
            hog, model = S.decks()["hog"], "everlight"
            trainer = T.FirstLightTrainer("t", "crforge", hog, {"hog": hog}, key=model, home=home, battles=1)
            try:
                stats = trainer.iterate()
                folder = trainer.checkpoint(stats)
            finally:
                trainer.policy.close()
                trainer.start.close()
            self.assertGreater(stats["updates"], 0)
            # Before anything was learned the network gives its plays the chances it gave them while it played.
            self.assertLess(abs(stats["first_kl"]), 0.01)
            saved, = T.checkpoints(home)
            self.assertEqual((saved["model"], saved["engine"]), (model, "crforge"))
            self.assertNotEqual(saved["sha256"], saved["started_from_sha256"])
            player = F.policy(model, folder / "policy.pt")
            try:
                fight = S.CRForgeBattle((hog, hog), 3)
                player.begin(fight, 0)
            finally:
                player.close()


if __name__ == "__main__":
    unittest.main()
