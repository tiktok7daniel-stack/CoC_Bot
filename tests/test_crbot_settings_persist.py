"""The CR-Bot Dry run and play choices survive a save and a restart (settings keep only keys with a default)."""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import settings  # noqa: E402


class CrBotSettingsPersistTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / "app_settings.json"
        patcher = mock.patch.object(settings, "GLOBAL_PATH", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.dir.cleanup)

    def test_dry_run_is_on_and_plays_off_on_a_fresh_install(self):
        app = settings.load_app()
        self.assertIs(app["royale_crbot_dry_run"], True)
        self.assertIs(app["royale_crbot_plays"], False)

    def test_the_choices_survive_a_save_and_a_reload(self):
        app = settings.load_app()
        app.update(royale_crbot_dry_run=False, royale_crbot_plays=True)
        settings.save_app(app)
        stored = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertIs(stored["royale_crbot_dry_run"], False)
        again = settings.load_app()
        self.assertIs(again["royale_crbot_dry_run"], False)
        self.assertIs(again["royale_crbot_plays"], True)


if __name__ == "__main__":
    unittest.main()
