"""Regression tests for tests/tracked_configs.py (Mission 003).

The first version of the fixture removed every module first imported under it, which unloaded numpy/cv2; numpy
then failed with "cannot load module more than once per process". These checks run the clean-checkout path
(no private configs.py) on any machine by forcing _has_private_config() to False.
"""
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tracked_configs as tc  # noqa: E402


def _clean_path():
    return patch.object(tc, "_has_private_config", return_value=False)


class TrackedConfigsTests(unittest.TestCase):
    def setUp(self):
        self._saved = {n: sys.modules[n] for n in ("configs", "settings") if n in sys.modules}
        for n in self._saved:
            del sys.modules[n]

    def tearDown(self):
        for n in ("configs", "settings"):
            sys.modules.pop(n, None)
        sys.modules.update(self._saved)

    def test_template_stands_in_and_is_removed(self):
        with _clean_path(), tc.tracked_configs():
            import configs
            self.assertTrue(configs.__file__.endswith("configs.template.py"))
            import settings  # a project module that needs configs
            self.assertIn("settings", sys.modules)
        self.assertNotIn("configs", sys.modules)
        self.assertNotIn("settings", sys.modules)

    def test_third_party_native_modules_stay_loaded(self):
        with _clean_path(), tc.tracked_configs():
            import numpy
            import wave  # a stdlib module, likely first imported here
        self.assertIn("numpy", sys.modules)
        self.assertIs(sys.modules["numpy"], numpy)
        self.assertIn("wave", sys.modules)
        import numpy as again  # a second import must work (the original failure)
        self.assertIs(again, numpy)

    def test_repeated_use_gives_fresh_project_modules(self):
        with _clean_path(), tc.tracked_configs():
            import settings as first
        with _clean_path(), tc.tracked_configs():
            import settings as second
        self.assertIsNot(first, second)          # no stale module object reused across uses
        self.assertNotIn("settings", sys.modules)

    def test_nested_use_is_harmless(self):
        with _clean_path(), tc.tracked_configs():
            import configs as outer
            with tc.tracked_configs():          # a config is now importable: the inner one does nothing
                import configs as inner
                self.assertIs(inner, outer)
            self.assertIs(sys.modules["configs"], outer)
        self.assertNotIn("configs", sys.modules)

    def test_real_config_is_left_alone(self):
        with patch.object(tc, "_has_private_config", return_value=True):
            before = set(sys.modules)
            with tc.tracked_configs():
                pass
            self.assertEqual(set(sys.modules), before)


if __name__ == "__main__":
    unittest.main()
