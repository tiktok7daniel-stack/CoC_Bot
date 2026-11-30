"""Mission 019: regression tests for run_offline_eval.sh. Runs the real runner in a temp tree whose experiment
scripts are stubs (pass / fail), so the runner's own status recording and exit code are what is tested."""
import json, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "run_offline_eval.sh"
SCRIPTS = ["mission006_experiments.py", "mission011_sim.py", "mission013.py", "mission014.py", "mission015.py",
           "mission016.py", "mission018.py", "mission019_native.py", "mission013_yogurt_eval.py", "mission020_state.py", "mission021_diag.py"]
TESTS = ["test_sim_numerics.py", "test_sim_a2.py", "test_runner.py", "test_research_view.py"]


@unittest.skipIf(shutil.which("bash") is None, "bash not available")
class RunnerTest(unittest.TestCase):
    def tree(self, failing=(), engine=False):
        d = Path(tempfile.mkdtemp()); self.addCleanup(shutil.rmtree, d, True)
        s = d / "research/mission-012/scripts"; t = d / "research/mission-012/tests"; s.mkdir(parents=True); t.mkdir(parents=True)
        for n in SCRIPTS: (s / n).write_text("import sys; sys.exit(%d)\n" % (3 if n in failing else 0))
        for n in TESTS: (t / n).write_text("import unittest\nclass T(unittest.TestCase):\n def test(self): self.assertTrue(%s)\n" % (n not in failing))
        if engine: (d / "assets/royale/engine").mkdir(parents=True); (d / "assets/royale/engine/clash_royale_env.so").write_bytes(b"")
        return d

    def run_runner(self, d, *args):
        env = dict(os.environ, PYTHON=sys.executable, HOME=str(d))
        p = subprocess.run(["bash", str(RUNNER), "out", *args], cwd=d, capture_output=True, text=True, env=env, timeout=120)
        return p.returncode, json.loads((d / "out/summary.json").read_text())

    def test_all_pass_exit_zero_and_missing_deps_skipped(self):
        rc, s = self.run_runner(self.tree())
        self.assertEqual(rc, 0); self.assertEqual(s["aggregate"], "PASS")
        skipped = {x["step"]: x["detail"] for x in s["steps"] if x["status"] == "SKIPPED"}
        self.assertIn("native engine validation (M019)", skipped); self.assertIn("clash_royale_env", skipped["native engine validation (M019)"])
        self.assertIn("YOGURT_DIR", skipped["detector on Yogurt test (M013)"])

    def test_failure_nonzero_and_continues(self):
        rc, s = self.run_runner(self.tree(failing={"mission011_sim.py", "test_sim_a2.py"}, engine=True))
        self.assertEqual(rc, 1); self.assertEqual(s["aggregate"], "FAIL"); self.assertEqual(s["counts"]["FAIL"], 2)
        st = {x["step"]: x["status"] for x in s["steps"]}
        self.assertEqual(st["sim mechanics (M011)"], "FAIL")
        self.assertEqual(st["A2 + replay membership (M018)"], "PASS")          # later steps still ran
        self.assertEqual(st["native engine validation (M019)"], "PASS")

    def test_missing_detector_and_missing_dataset_dir(self):
        d = self.tree()
        _, s = self.run_runner(d, str(d / "nope"))
        self.assertIn("nope", [x for x in s["steps"] if x["step"].startswith("detector")][0]["detail"])
        (d / "yog").mkdir()
        _, s = self.run_runner(d, str(d / "yog"))
        self.assertIn("cr_detector_v8.onnx", [x for x in s["steps"] if x["step"].startswith("detector")][0]["detail"])


if __name__ == "__main__":
    unittest.main()
