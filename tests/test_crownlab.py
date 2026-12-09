"""Crownlab 8.0: startup stages, Unified Game State (screen vision / seat view / Game Observer), readiness, jobs.

Real code throughout; only CRForge's process is a boundary (the jobs test starts a tiny stand-in sim_session).
The CRForge battle with the observer runs in tests/test_crforge_battle.py style only where CRForge's Python exists.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import startup_status  # noqa: E402
from royale import game_state as G, jobs, readiness as R  # noqa: E402


class StartupStatusTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "status.json"
        startup_status._done = False

    def tearDown(self):
        startup_status._done = False
        self.dir.cleanup()

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_stages_then_ready(self):
        with mock.patch.dict(os.environ, {"CF_STARTUP_STATUS": str(self.path)}):
            for i, s in enumerate(startup_status.STAGES, 1):
                self.assertTrue(startup_status.stage(s))
                self.assertEqual((self.read()["stage"], self.read()["step"]), (s, i))
            self.assertTrue(startup_status.ready())
            self.assertTrue(self.read()["ready"])
            self.assertFalse(startup_status.failed("late"))          # after ready nothing is overwritten
            self.assertTrue(self.read()["ready"])

    def test_error_carries_log(self):
        with mock.patch.dict(os.environ, {"CF_STARTUP_STATUS": str(self.path)}):
            startup_status.failed("ImportError: x", "C:/log.txt")
            row = self.read()
            self.assertEqual((row["error"], row["log"]), ("ImportError: x", "C:/log.txt"))

    def test_without_variable_nothing_is_written(self):
        with mock.patch.dict(os.environ, {"CF_STARTUP_STATUS": ""}):
            self.assertFalse(startup_status.stage(startup_status.STAGES[0]))


def _frames():
    runs = G.recorded_vision_runs()
    for p in runs:
        if p.stat().st_size > 50_000:
            return p
    return None


class UnifiedStateTest(unittest.TestCase):
    def test_vision_rows_build_unified_states(self):
        """Real recorded screen-vision frames -> unified states, nothing hidden is invented."""
        path = _frames()
        if path is None:
            self.skipTest("no recorded frames.jsonl on this PC")
        states, summary = G.vision_states(path, limit=150)
        self.assertGreater(len(states), 10)
        for s in states:
            self.assertEqual((s["schema"], s["source"], s["truth"]), (G.SCHEMA, "screen_vision", False))
            self.assertIsNone(s["hand"]["enemy"])                     # the screen never shows the enemy hand
            self.assertEqual(s["hand"]["enemy_known"], "unknown")
            self.assertIn(s["elixir"]["enemy"]["kind"], ("estimated", "unknown"))
            for u in s["units"]:
                self.assertTrue(-1 <= u["x"] <= 19 and -1 <= u["y"] <= 33, u)
        self.assertEqual(summary["frames"], len(states))

    def test_fidelity_matches_units_and_elixir(self):
        def st(units, own, enemy):
            return {"elixir": {"own": {"value": own}, "enemy": {"value": enemy}}, "towers": {"own_left": 1.0},
                    "units": [{"card": c, "side": s, "x": x, "y": y} for c, s, x, y in units]}
        truth = st([("knight", "own", 5, 5), ("hog_rider", "enemy", 3, 20)], 4.0, 6.0)
        seat = st([("knight", "own", 5.5, 5), ("hog_rider", "enemy", 9, 20)], 4.0, 5.0)
        f = G.Fidelity()
        f.update(truth, seat)
        s = f.summary()
        self.assertEqual((s["own_elixir_abs"], s["enemy_elixir_abs"]), (0.0, 1.0))
        self.assertEqual((s["unit_recall"], s["unit_precision"]), (0.5, 0.5))   # the hog is 6 tiles off: not matched
        self.assertEqual(s["position_err_tiles"], 0.5)

    def test_hub_and_memory_reading_is_observation_not_ground_truth(self):
        hub = G.Hub()
        hub.publish({"source": "crforge_observer", "schema": G.SCHEMA}, {"frames": 1})
        snap = hub.snapshot()
        rows = {r["key"]: r for r in snap["sources"]}
        self.assertEqual(rows["crforge_observer"]["states"], 1)
        self.assertTrue(rows["memory_reading"]["supported"])
        self.assertFalse(rows["memory_reading"]["truth"])
        self.assertFalse(rows["memory_reading"]["policy_input"])
        self.assertFalse(rows["crforge_observer"]["policy_input"])   # truth is never a model input


class ReadinessTest(unittest.TestCase):
    def test_dumpsys_parse(self):
        row = R.parse_dumpsys("  versionCode=60201 minSdk=24\n  versionName=17.456.1\n  lastUpdateTime=2026-12-01 10:00:00")
        self.assertEqual(row, {"version": "17.456.1", "code": 60201, "updated": "2026-12-01 10:00:00"})
        self.assertEqual(R.parse_dumpsys("")["version"], None)

    def test_models_and_components(self):
        rows = R.models()
        self.assertTrue(rows)
        for m in rows:
            self.assertIn(m["ready"], ("Verified", "Available", "Unavailable", "Update required"))
            if m["family"] == "RoyaleFish":
                self.assertFalse(m["live"]["allowed"])                # licence: simulator only
        for c in R.components():
            self.assertIn(c["status"], R.STATUSES)
        names = {c["name"] for c in R.components()}
        self.assertTrue({"Crownlab", "Card data", "CRForge engine", "FirstLight V4"} <= names)


class JobsTest(unittest.TestCase):
    def test_argv_is_checked(self):
        argv = jobs.build_argv("watch", {"policy": "random", "opponent": "wait", "deck": "hog", "opponent_deck": "hog"})
        self.assertIn("--observe", argv)
        with self.assertRaises(jobs.JobError):
            jobs.build_argv("watch", {"policy": "rm -rf"})
        with self.assertRaises(jobs.JobError):
            jobs.build_argv("watch", {"battles": 999})
        with self.assertRaises(jobs.JobError):
            jobs.build_argv("train", {"run": "bad name!"})
        with self.assertRaises(jobs.JobError):
            jobs.build_argv("shell", {})

    def test_job_runs_and_stops_its_own_process(self):
        """A stand-in sim_session (same event protocol) run through the real Job: events, state to the hub, stop."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = Path(tmp.name) / "royale"
        fake.mkdir()
        (fake / "sim_session.py").write_text(
            "import json,sys,time\n"
            "print(json.dumps({'event':'battle','engine':'crforge'}),flush=True)\n"
            "st={'schema':'crownlab.state/1','source':'crforge_observer','units':[]}\n"
            "print(json.dumps({'event':'state','truth':st,'seat':{**st,'source':'crforge_seat'},'fidelity':{'frames':1}}),flush=True)\n"
            "print(json.dumps({'event':'frame','tick':1}),flush=True)\n"
            "for line in sys.stdin:\n"
            "    if 'stop' in line: break\n"
            "print(json.dumps({'event':'end','ok':True}),flush=True)\n", encoding="utf-8")
        with mock.patch.object(jobs, "SRC", Path(tmp.name)), mock.patch.object(jobs, "LOGS", Path(tmp.name) / "logs"):
            j = jobs.Job("t1", "watch", [], sys.executable)
            end = time.time() + 10
            while j.state is None and time.time() < end:
                time.sleep(0.05)
            v = j.view()
            self.assertEqual(v["frame"], {"event": "frame", "tick": 1})
            self.assertEqual(v["battle"]["engine"], "crforge")
            self.assertEqual(G.HUB.snapshot()["fidelity"], {"frames": 1})
            self.assertTrue(j.stop())
            end = time.time() + 5
            while j.status not in ("finished", "stopped") and time.time() < end:
                time.sleep(0.05)
            self.assertIn(j.status, ("finished", "stopped"))
            self.assertIsNotNone(j.proc.poll())


@unittest.skipUnless(sys.platform == "win32", "CRForge's window is made a child window with Win32")
class CRForgeEmbedTest(unittest.TestCase):
    """The host that makes CRForge's own window a part of Crownlab's: a real native window is made its child, placed
    by the page's rectangles (clipped to the scrolling page), and the commands and options are checked."""

    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])
        if cls.app.platformName() != "windows":
            raise unittest.SkipTest("needs real windows (QT_QPA_PLATFORM=windows), not " + cls.app.platformName())

    def setUp(self):
        import ctypes
        from PySide6.QtWidgets import QWidget
        from qt_ui.web.crforge_embed import CRForgeEmbed
        self.top = QWidget()
        self.top.resize(900, 700)
        self.top.view = QWidget(self.top)
        self.top.view.resize(900, 700)
        self.top.show()
        self.emb = CRForgeEmbed(self.top)
        self.other = QWidget()                     # stands in for CRForge's window: a real top-level native window
        self.other.resize(300, 200)
        self.other.show()
        self.app.processEvents()
        self.user32 = ctypes.windll.user32
        self.user32.GetParent.restype = ctypes.c_void_p
        self.user32.GetParent.argtypes = [ctypes.c_void_p]

    def tearDown(self):
        self.emb.dock.hwnd = 0
        for w in (self.other, self.top):
            w.close()
            w.deleteLater()
        self.app.processEvents()

    def test_window_becomes_a_child_and_follows_the_page(self):
        hwnd = int(self.other.winId())
        self.assertTrue(self.emb.dock.take(hwnd))
        self.assertEqual(self.user32.GetParent(hwnd), int(self.emb.dock.winId()))
        style = self.user32.GetWindowLongPtrW(hwnd, -16)
        self.assertTrue(style & 0x40000000)                       # WS_CHILD
        self.assertFalse(style & 0x00C00000)                      # no caption of its own
        r = {"x": 20, "y": -100, "w": 600, "h": 500, "clip": {"x": 20, "y": 60, "w": 600, "h": 340}}
        self.assertTrue(self.emb.place(r, True)["shown"])
        self.app.processEvents()
        g = self.emb.dock.geometry()
        self.assertEqual((g.x(), g.y(), g.width(), g.height()), (20, 60, 600, 340))
        self.assertEqual(self.emb.dock.inner, (0, -160, 600, 500))  # full size kept, its hidden part above the clip
        self.assertTrue(self.emb.dock.isVisible())
        self.assertFalse(self.emb.place(None, False)["shown"])      # another tab or page: hidden, not closed
        self.assertFalse(self.emb.dock.isVisible())
        self.assertTrue(self.user32.IsWindow(hwnd))

    def test_options_and_commands_are_checked(self):
        if self.emb.problem():
            self.skipTest(self.emb.problem())
        with self.assertRaises(ValueError):
            self.emb.open({"mode": "shell"})
        with self.assertRaises(ValueError):
            self.emb.open({"mode": "battle", "seat0": "rm -rf", "seat1": "human", "deck0": ["knight"], "deck1": ["knight"]})
        with self.assertRaises(ValueError):
            self.emb.open({"mode": "battle", "seat0": "human", "seat1": "human", "deck0": "knight", "deck1": ["knight"]})
        with self.assertRaises(FileNotFoundError):
            self.emb.open({"mode": "replay", "path": "C:/no/such/replay.json"})
        with self.assertRaises(ValueError):
            self.emb.command("rm -rf")
        with self.assertRaises(RuntimeError):                       # nothing open: nothing to steer
            self.emb.command("pause")
        self.assertEqual(self.emb.processes, [])


@unittest.skipUnless(Path("C:/AI/crforge-venv/Scripts/python.exe").is_file() and os.environ.get("CF_CRFORGE_TESTS"),
                     "set CF_CRFORGE_TESTS=1 to run a CRForge battle with the Game Observer (about 1 minute)")
class ObserverBattleTest(unittest.TestCase):
    def test_observer_and_seat_view_agree_on_what_the_seat_sees(self):
        p = subprocess.Popen([r"C:/AI/crforge-venv/Scripts/python.exe", "-u", "royale/sim_session.py", "watch", "--engine",
                              "crforge", "--policy", "random", "--opponent", "random", "--battles", "1", "--speed", "0",
                              "--observe"], cwd=ROOT / "src", stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True,
                             env={k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")})
        states = []
        for line in p.stdout:
            e = json.loads(line)
            if e["event"] == "state":
                states.append(e)
            if e["event"] == "end":
                break
        p.stdin.close()
        p.wait(30)
        self.assertGreater(len(states), 50)
        f = states[-1]["fidelity"]
        self.assertLess(f["own_elixir_abs"], 0.01)
        self.assertEqual(f["unit_recall"], 1.0)
        self.assertIsNotNone(states[-1]["truth"]["hand"]["enemy"])
        self.assertIsNone(states[-1]["seat"]["hand"]["enemy"])


if __name__ == "__main__":
    unittest.main()
