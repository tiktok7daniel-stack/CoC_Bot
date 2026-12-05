"""Training Camp never accepts a generic battle or confirmation prompt."""
import sys
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale import game


def text(label, x, y):
    return label, (label, x, y, x, y, 1.)


class TrainingNavigationTests(unittest.TestCase):
    def test_scoped_confirmation_skips_full_frame_ocr(self):
        frames = iter(("menu", "confirmation"))
        menu = [text("training camp", .63, .26)]
        click = Mock()
        with (patch.object(game, "words", side_effect=[menu]) as words,
              patch.object(game, "_training_ocr_frame", side_effect=lambda frame, width=480: frame),
              patch.object(game, "_training_camp_confirmation", side_effect=[None, (.68, .562)])):
            self.assertTrue(game.enter_training_camp(Mock(), capture=lambda: next(frames),
                                                     click=click, wait=lambda _: False))
        words.assert_called_once_with("menu")
        self.assertEqual([call.args for call in click.call_args_list], [(.63, .26), (.68, .562)])

    def test_enters_only_from_the_training_camp_prompt(self):
        frames = iter(([text("battle", .5, .82)],
                       [text("training camp", .63, .26)],
                       [text("do you want to start a training match", .5, .47), text("ok", .68, .56)]))
        click = Mock()
        with (patch.object(game, "words", side_effect=lambda frame: frame.labels),
              patch.object(game, "_training_ocr_frame", return_value=None),
              patch.object(game, "_training_label", return_value="")):
            self.assertTrue(game.enter_training_camp(Mock(), capture=lambda: SimpleNamespace(shape=(1280, 720, 3), labels=next(frames)),
                                                     click=click, wait=lambda _: False))
        self.assertEqual([call.args for call in click.call_args_list], [(.93, .10), (.63, .26), (.68, .56)])

    def test_unknown_confirmation_and_stop_are_safe(self):
        for stopped in (False, True):
            with self.subTest(stopped=stopped):
                click = Mock()
                menu = [text("training camp", .63, .26)]
                unknown = [text("ok", .68, .56)]
                capture = Mock(side_effect=[menu, *([unknown] * 8)])
                with (patch.object(game, "words", side_effect=lambda frame: frame),
                      patch.object(game, "_training_ocr_frame", return_value=None),
                      patch.object(game, "_training_label", return_value="")):
                    self.assertFalse(game.enter_training_camp(Mock(), capture=capture,
                                                              click=click, wait=lambda _: stopped))
                self.assertEqual([call.args for call in click.call_args_list], [] if stopped else [(.63, .26)])
