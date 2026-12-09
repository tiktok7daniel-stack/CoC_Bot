"""In-app update (royale.updater + scripts/apply_update.py) on a throwaway git repo and package folder."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from royale import updater

ROOT = Path(__file__).resolve().parents[1]


def git(repo, *args):
    # These throwaway local repos need no inherited credential configuration.
    # Windows patch.dict restoration can discard empty GIT_CONFIG_VALUE entries.
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                            env={**os.environ, "GIT_CONFIG_COUNT": "0"})
    if result.returncode:
        raise RuntimeError(result.stderr)
    return result.stdout.strip()


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        environment = mock.patch.dict(os.environ, {"GIT_CONFIG_COUNT": "0"})
        environment.start()
        self.addCleanup(environment.stop)
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.src, self.pkg = base / "src", base / "Crownlab"
        self.src.mkdir()
        git(self.src, "init", "-q", "-b", "main")
        git(self.src, "config", "user.email", "t@t")
        git(self.src, "config", "user.name", "t")
        (self.src / "src").mkdir()
        (self.src / "src/version.py").write_text('VERSION = "1.0.0"\n')
        (self.src / "web/dist").mkdir(parents=True)
        (self.src / "web/dist/index.html").write_text("<html>1</html>")
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", "first")
        self.first = git(self.src, "rev-parse", "HEAD")
        (self.pkg / "app/src").mkdir(parents=True)
        (self.pkg / "app/ULTIMATE").write_text("x")
        (self.pkg / "app/src/version.py").write_text('VERSION = "1.0.0"\n')
        (self.pkg / "app/src/configs.py").write_text("LOCAL = 1\n")
        (self.pkg / "PACKAGE.json").write_text(json.dumps({"commit": self.first, "branch": "main",
                                                           "source": str(self.src), "version": "1.0.0"}))
        self.patch = mock.patch.multiple(updater, APP=self.pkg / "app", PACKAGE=self.pkg / "PACKAGE.json")
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def commit(self, name, text, message):
        path = self.src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        git(self.src, "add", "-A")
        git(self.src, "commit", "-q", "-m", message)
        return git(self.src, "rev-parse", "HEAD")

    def test_up_to_date_then_one_change(self):
        self.assertFalse(updater.status()["available"])
        self.commit("src/version.py", 'VERSION = "1.0.1"\n', "royale 1.0.1: new look")
        s = updater.status()
        self.assertTrue(s["available"])
        self.assertEqual((s["count"], s["changes"], s["new_version"]), (1, ["royale 1.0.1: new look"], "1.0.1"))

    def test_python_requirements_change_asks_for_a_rebuild(self):
        self.commit("requirements.txt", "numpy\n", "deps")
        s = updater.status()
        self.assertFalse(s["available"])
        self.assertTrue(s["rebuild"])

    def test_source_folder_runs_have_nothing_to_update(self):
        (self.pkg / "app/ULTIMATE").unlink()
        self.assertFalse(updater.status()["packaged"])

    def test_apply_swaps_the_app_and_keeps_local_config(self):
        new = self.commit("web/dist/index.html", "<html>2</html>", "royale 1.0.1: page")
        r = subprocess.run([sys.executable, str(ROOT / "scripts/apply_update.py"), "--package", str(self.pkg),
                            "--source", str(self.src), "--commit", new, "--no-start"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((self.pkg / "app/web/dist/index.html").read_text(), "<html>2</html>")
        self.assertEqual((self.pkg / "app/src/configs.py").read_text(), "LOCAL = 1\n")
        self.assertTrue((self.pkg / "app/ULTIMATE").is_file())
        self.assertTrue((self.pkg / "app.previous/src/configs.py").is_file())
        self.assertEqual(json.loads((self.pkg / "PACKAGE.json").read_text())["commit"], new)
        self.assertFalse(updater.status()["available"])


if __name__ == "__main__":
    unittest.main()
