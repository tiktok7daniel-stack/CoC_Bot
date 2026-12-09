"""Self-play training learns only from what a seat sees, and never touches the weights it starts from."""
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import engine, simulation as S, sim_train as T  # noqa: E402

READY = engine.module() is not None and importlib.util.find_spec("torch") is not None


@unittest.skipUnless(READY, "needs torch and the C++ engine")
class SimTrainTest(unittest.TestCase):
    def setUp(self):
        self.deck = S.decks()["hog"]
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def trainer(self, **kw):
        return T.Trainer("run", "cpp", self.deck, {"native": S.decks()["native"]}, home=self.home, battles=3,
                         device="cpu", **kw)

    def test_the_batched_network_is_the_onnx_network(self):
        import numpy as np
        onnx, torch_ = S.Board(), T.TorchBoard(device="cpu")
        fight = S.CppBattle((self.deck, self.deck), 4)
        for _ in range(25):
            fight.step([S.RandomLegal()(fight.view(s), __import__("random").Random(fight.tick + s)) for s in (0, 1)])
        view = fight.view(0)
        inp = onnx.inputs(view)
        glob, tok, ids, hand = torch_.encode(view)
        self.assertEqual((glob, tok, ids, hand), (inp["glob"], inp["tok"], inp["tokid"], inp["hand"]))
        a = onnx.run(onnx.cx, inp)
        x = torch_.batch([torch_.encode(view)])
        b = [v.detach().numpy() for v in torch_.net(*x, torch_.torch.zeros(1, dtype=torch_.torch.int64))]
        for left, right in zip(a, b):
            np.testing.assert_allclose(left, right, atol=1e-3)

    def test_old_probabilities_match_before_any_learning(self):
        trainer = self.trainer(lr=0.0)
        data, _ = trainer.collect()
        stats = trainer.update(data, epochs=1)
        self.assertLess(abs(stats["kl"]), 1e-4)
        self.assertTrue(any(d["go"] for d in data) and any(not d["go"] for d in data))

    def test_a_round_learns_and_keeps_a_checkpoint(self):
        before = T.sha256(T.START)
        trainer = self.trainer()
        stats = trainer.iterate()
        self.assertEqual(stats["battles"], 3)
        self.assertGreater(stats["updates"], 0)
        folder = trainer.checkpoint(stats)
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest["engine"], manifest["view"]), ("cpp", S.SCHEMA))
        self.assertNotEqual(manifest["sha256"], before)
        self.assertEqual(T.sha256(T.START), before)
        row, = T.checkpoints(self.home)
        T.TorchBoard(row["path"], device="cpu")
        with self.assertRaises(FileExistsError):
            trainer.checkpoint(stats)                    # a checkpoint is never overwritten
        Path(row["path"]).write_bytes(b"damaged")
        self.assertEqual(T.checkpoints(self.home), [])

    def test_stop_ends_the_round_without_learning(self):
        trainer = self.trainer()
        self.assertIsNone(trainer.iterate(stop=lambda: True))
        self.assertEqual(trainer.iteration, 0)

    def test_the_network_against_itself_is_even(self):
        net = T.TorchBoard(device="cpu")
        r = T.score(net, net, [(self.deck, self.deck)], range(3), "cpp")
        self.assertEqual((r["wins"], r["games"]), (r["losses"], 6))

    def test_an_unknown_card_is_refused(self):
        with self.assertRaises(ValueError):
            T.TorchBoard(device="cpu").check_deck(["no_such_card"])


if __name__ == "__main__":
    unittest.main()
