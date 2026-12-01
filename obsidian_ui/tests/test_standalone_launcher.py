"""Tests for the optional standalone Obsidian launcher and mocked read-only services."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

OBS_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = OBS_ROOT.parent
APP_ROOT = OBS_ROOT / "obsidian_native_08"
if str(OBS_ROOT) not in sys.path:
    sys.path.insert(0, str(OBS_ROOT))

from standalone_launcher import (  # noqa: E402
    LiveAutomationDisabledError,
    MockBotService,
    MockCatalogService,
    MockResearchService,
    create_standalone_context,
    main as launcher_main,
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class StandaloneLauncherTests(unittest.TestCase):
    def test_mock_bot_service_blocks_live_automation(self):
        svc = MockBotService()
        st = svc.status()
        self.assertEqual(st["mode"], "OFFLINE_MOCK")
        self.assertFalse(st["connected"])
        self.assertFalse(st["live_automation"])
        with self.assertRaises(LiveAutomationDisabledError):
            svc.start_bot()
        with self.assertRaises(LiveAutomationDisabledError):
            svc.connect_adb()
        with self.assertRaises(LiveAutomationDisabledError):
            svc.send_input(100, 200)

    def test_read_only_data_hashes_unchanged(self):
        files = [
            APP_ROOT / "catalog.json",
            APP_ROOT / "evidence" / "comparisons.json",
            APP_ROOT / "evidence" / "restore.json",
        ]
        before = {p: _sha256(p) for p in files}
        ctx = create_standalone_context(ephemeral=True)
        try:
            ctx["state"].workspace("royale")
            ctx["presentation"].refresh()
            ctx["state"].navigate("Collection")
            ctx["state"].select("knight")
            ctx["state"].toggle_saved()
            ctx["state"].navigate("Research")
            ctx["state"].refresh_evidence()
            self.assertEqual(len(ctx["presentation"].cards), len(ctx["state"].cards))
            self.assertGreater(len(ctx["presentation"].cards), 0)
            self.assertTrue(ctx["state"].research["available"])
        finally:
            ctx["temp_dir"].cleanup()
        after = {p: _sha256(p) for p in files}
        self.assertEqual(before, after)

    def test_tampered_evidence_fails_closed(self):
        with tempfile.TemporaryDirectory() as td:
            copy_root = Path(td) / "app"
            import shutil
            shutil.copytree(APP_ROOT, copy_root)
            comp = copy_root / "evidence" / "comparisons.json"
            comp.write_bytes(comp.read_bytes() + b" ")
            ctx = create_standalone_context(ephemeral=True, app_root=copy_root)
            try:
                self.assertFalse(ctx["state"].research["available"])
                self.assertFalse(ctx["state"].export(Path(td) / "out.json"))
            finally:
                ctx["temp_dir"].cleanup()

    def test_smoke_launch_zero_warnings(self):
        with tempfile.TemporaryDirectory() as td:
            rep = Path(td) / "smoke.json"
            rc = launcher_main(["--ephemeral", "--smoke", "--report", str(rep)])
            self.assertEqual(rc, 0)
            data = json.loads(rep.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "PASS")
            self.assertEqual(data["warnings"], [])
            self.assertEqual(data["cards_loaded"], data["expected_cards"])
            self.assertGreater(data["cards_loaded"], 0)
            self.assertTrue(data["research_available"])
            self.assertEqual(data["service"]["mode"], "OFFLINE_MOCK")

    def test_production_src_untouched_relative_to_remote(self):
        proc = subprocess.run(
            ["git", "-C", str(REPO_ROOT), "diff", "--name-only", "origin/ccr-d344ab20-onpy71", "--", "src"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
