"""The simulation process: it shows only what was simulated, and obeys pause and stop."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))
from royale import engine, simulation as S, sim_session as W  # noqa: E402

try:
    import torch as _torch_check; del _torch_check
    _have_torch = True
except ImportError:
    _have_torch = False


class ControlTest(unittest.TestCase):
    def test_pause_holds_and_stop_always_frees_it(self):
        control, out = W.Control(), []
        control.command({"cmd": "pause"})
        waiting = threading.Thread(target=lambda: out.append(control.stopped()), daemon=True)
        waiting.start()
        waiting.join(0.1)
        self.assertTrue(waiting.is_alive())
        control.command({"cmd": "stop"})
        waiting.join(2)
        self.assertEqual(out, [True])
        control.command({"cmd": "resume"})
        self.assertTrue(control.stopped())

    def test_bad_speeds_are_ignored(self):
        control = W.Control()
        for value in (-1, 1e9, "fast", None, True, float("nan")):
            control.command({"cmd": "speed", "value": value})
        self.assertEqual(control.speed, 1.0)
        control.command({"cmd": "speed", "value": 4})
        self.assertEqual(control.speed, 4.0)

    def test_the_app_closing_is_a_stop(self):
        control = W.Control()
        control.listen(iter(['{"cmd": "speed", "value": 2}\n', "not json\n", "[]\n"]))
        self.assertTrue(control.stopped())


class EngineChoiceTest(unittest.TestCase):
    def test_crforge_without_its_tables_says_so_and_nothing_else_plays(self):
        events = []
        with unittest.mock.patch.object(S, "crforge_tables", return_value=None), unittest.mock.patch.dict(S.CRForgeBattle._vectors, clear=True):
            args = W.parse(["watch", "--engine", "crforge", "--policy", "wait", "--opponent", "wait"])
            self.assertEqual(W.run(args, W.Control(0), events.append), 1)
        self.assertEqual([e["event"] for e in events], ["battle", "error", "end"])
        self.assertEqual(events[1]["kind"], "EngineUnavailable")


@unittest.skipIf(engine.module() is None, "no C++ engine for this Python")
class SessionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)

    def run_job(self, *argv, control=None):
        events = []
        code = W.run(W.parse(argv), control or W.Control(0), events.append, self.home)
        return code, events

    def watch(self, *more, **kw):
        return self.run_job("watch", "--engine", "cpp", "--policy", "random", "--opponent", "random", *more, **kw)

    def test_every_frame_is_the_engines_state(self):
        seen, real = [], S.spectate
        with unittest.mock.patch.object(S, "spectate", side_effect=lambda f: seen.append(real(f)) or seen[-1]):
            code, events = self.watch()
        frames = [{k: v for k, v in e.items() if k != "event"} for e in events if e["event"] == "frame"]
        self.assertEqual(code, 0)
        self.assertTrue(all(f in seen for f in frames[-20:]))
        ticks = [f["tick"] for f in frames]
        self.assertEqual(ticks, sorted(set(ticks)))
        self.assertTrue(frames[-1]["done"])
        self.assertEqual(frames[-1]["winner"], next(e for e in events if e["event"] == "result")["winner"])

    def test_a_decision_is_shown_where_the_card_lands(self):
        _, events = self.watch("--deck", "native", "--opponent-deck", "native")
        checked = 0
        for i, e in enumerate(events):
            if e["event"] != "decision" or e["card"] not in ("knight", "giant", "musketeer"):
                continue
            after = next(f for f in events[i:] if f["event"] == "frame")
            near = [u for u in after["units"] if u["card"] == e["card"] and u["side"] == e["seat"]
                    and abs(u["x"] - e["x"] - .5) <= 1 and abs(u["y"] - e["y"] - .5) <= 1]
            self.assertTrue(near, e)
            checked += 1
        self.assertGreater(checked, 3)

    def test_a_replay_is_the_same_battle(self):
        _, events = self.watch("--headless")
        path = next(e for e in events if e["event"] == "result")["replay"]
        code, again = self.run_job("replay", "--file", path)
        self.assertEqual(code, 0)
        self.assertIs(next(e for e in again if e["event"] == "result")["same_as_recorded"], True)
        row = json.loads(Path(path).read_text(encoding="utf-8"))
        row["actions"] = []
        Path(path).write_text(json.dumps(row), encoding="utf-8")
        _, changed = self.run_job("replay", "--file", path)
        self.assertIs(next(e for e in changed if e["event"] == "result")["same_as_recorded"], False)

    def test_stop_gives_no_result(self):
        control = W.Control(0)
        control.command({"cmd": "stop"})
        code, events = self.watch(control=control)
        self.assertEqual((code, [e["event"] for e in events]), (0, ["end"]))

    @unittest.skipUnless(_have_torch, "torch not installed")
    def test_training_shows_the_battles_it_learns_from(self):
        code, events = self.run_job("train", "--engine", "cpp", "--run", "t1", "--battles", "2", "--iterations", "1",
                                    "--evaluate-seeds", "1", "--home", str(self.home))
        self.assertEqual(code, 0, events[-2:])
        kinds = [e["event"] for e in events]
        self.assertIn("frame", kinds)
        step = next(e for e in events if e["event"] == "iteration")
        self.assertEqual((step["battles"], step["evaluation"]["games"]), (2, 2))
        self.assertTrue((Path(step["checkpoint"]) / "manifest.json").is_file())
        code, events = self.run_job("train", "--engine", "cpp", "--run", "t1", "--iterations", "1", "--home",
                                    str(self.home))
        self.assertEqual((code, events[0]["event"]), (1, "error"))      # a run is never continued over another's

    def test_the_process_plays_while_it_waits_for_commands_and_stops_when_told(self):
        env = {**os.environ, "CUDA_VISIBLE_DEVICES": "", "PYTHONDONTWRITEBYTECODE": "1",
               "USERPROFILE": str(self.home), "HOME": str(self.home)}
        p = subprocess.Popen([sys.executable, str(SRC / "royale/sim_session.py"), "watch", "--engine", "cpp",
                              "--policy", "random", "--opponent", "random"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env)
        self.addCleanup(p.kill)
        watchdog = threading.Timer(60, p.kill)            # the app's pipe stays open: loading must not wait for it
        watchdog.start()
        self.addCleanup(watchdog.cancel)
        self.assertEqual(json.loads(p.stdout.readline())["event"], "battle")
        self.assertEqual(json.loads(p.stdout.readline())["event"], "frame")
        started = time.monotonic()
        p.stdin.write('{"cmd": "stop"}\n')
        p.stdin.flush()
        rest = p.stdout.read().splitlines()
        self.assertEqual(p.wait(5), 0)
        self.assertLess(time.monotonic() - started, 3)
        self.assertEqual(json.loads(rest[-1]), {"event": "end", "ok": True})


if __name__ == "__main__":
    unittest.main()
