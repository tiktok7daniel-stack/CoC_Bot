"""Start -> deck copied -> its eight cards verified -> the user's choice of match -> battles. Real MatchLoop and dialog."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from test_autoplay import FakePhone, LOBBY, loop, w
from tracked_configs import tracked_configs

DECKS = [w("Decks", 0.25, 0.08), w("Collection", 0.7, 0.08), w("Battle Deck", 0.5, 0.13), w("Collection", 0.27, 0.97)]
CARDS = tuple("abcdefgh")


class Phone(FakePhone):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.cards_open = 0

    def words(self, rgb):
        return DECKS if self.screen == "decks" else super().words(rgb)

    def tap(self, point):
        if self.screen == "lobby" and point[1] > 0.9 and point[0] < 0.4:
            self.taps.append(("lobby", point))
            self.screen = "decks"
        elif self.screen == "decks":
            self.taps.append(("decks", point))
            self.screen = "lobby" if point[1] > 0.9 else "decks"
        else:
            super().tap(point)
            if self.screen == "cards_tab":                  # the copied deck: the game shows it
                self.screen = "decks"

    def open_link(self, url):
        super().open_link(url)


TRAINING = {"mode": "training", "matches": 1}
LINK = "clashroyale://copyDeck?deck=1"


class StartFlowTest(unittest.TestCase):
    def run_loop(self, phone, verify=lambda rgb: CARDS, choose=lambda: TRAINING, **kw):
        m, player, seen, _ = loop(phone, deck_link=LINK, verify_deck=verify, choose=choose, **kw)
        m.run()
        return m, seen

    def test_deck_verified_then_chosen_then_played(self):
        phone, asked = Phone(), []
        m, _ = self.run_loop(phone, choose=lambda: asked.append(phone.screen) or TRAINING)
        self.assertEqual(m.verified, CARDS)
        self.assertEqual((m.done, m.matches, m.mode), (1, 1, "training"))
        self.assertEqual(asked, ["lobby"])                  # asked once, after the deck, before any battle
        self.assertEqual([s for s, _ in phone.taps][:4], ["copy", "replace", "decks", "lobby"])

    def test_a_deck_left_in_the_lobby_is_opened_to_be_checked(self):
        phone = Phone()
        m, player, seen, _ = loop(phone, verify_deck=lambda rgb: CARDS, choose=lambda: TRAINING)
        m.run()
        self.assertEqual(m.done, 1)
        self.assertEqual(phone.taps[0][0], "lobby")
        self.assertLess(phone.taps[0][1][0], 0.4)

    def test_no_battle_and_no_question_without_the_deck(self):
        def wrong(rgb):
            raise ValueError("missing in the game's deck: cannon")
        phone, asked = Phone(), []
        m, _ = self.run_loop(phone, verify=wrong, choose=lambda: asked.append(1))
        self.assertEqual((m.done, asked), (0, []))
        self.assertIn("cannon", m.reason)
        self.assertNotIn("camp", [s for s, _ in phone.taps])

    def test_a_deck_page_that_never_opens_is_a_refusal(self):
        phone = Phone()
        phone.screen = "unknown"
        m, player, seen, _ = loop(phone, verify_deck=lambda rgb: CARDS, choose=lambda: TRAINING)
        m.run()
        self.assertEqual((m.done, phone.taps), (0, []))
        self.assertIn("not verified", m.reason)

    def test_cancel_starts_nothing(self):
        phone = Phone()
        m, _ = self.run_loop(phone, choose=lambda: False)
        self.assertEqual((m.done, m.reason), (0, "cancelled"))
        self.assertNotIn("menu", [s for s, _ in phone.taps])

    def test_nothing_is_tapped_while_the_user_decides(self):
        phone, n = Phone(), []

        def choose():
            n.append(len(phone.taps))
            return TRAINING if len(n) > 50 else None
        m, _ = self.run_loop(phone, choose=choose)
        self.assertEqual(len(set(n)), 1)
        self.assertEqual(m.done, 1)

    def test_stop_while_the_user_decides(self):
        phone, n = Phone(), []
        m, *_ = loop(phone, deck_link=LINK, verify_deck=lambda rgb: CARDS, choose=lambda: n.append(1) and None)
        m.choose = lambda: n.append(1) or (m.stop("stopped") if len(n) > 3 else None)
        m.run()
        self.assertEqual((m.done, len(n)), (0, 4))

    def test_the_chosen_kind_and_count_are_played(self):
        phone = Phone()
        m, seen = self.run_loop(phone, choose=lambda: {"mode": "ladder", "matches": 2}, matches=9)
        self.assertEqual((m.mode, m.done), ("ladder", 2))

    def test_a_dry_session_taps_nothing_and_never_turns_real(self):
        phone, dry = Phone(), [True]
        m, player, seen, _ = loop(phone, deck_link=LINK, verify_deck=lambda rgb: CARDS, choose=lambda: TRAINING)
        m.dry = lambda: dry[0]
        rest = m.sleep
        m.sleep = lambda s: (rest(s), dry.__setitem__(0, m.clock.t < 12))
        m.run()
        self.assertEqual((phone.taps, phone.links, m.done), ([], [], 0))
        self.assertIn("not verified", m.reason)


class DialogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, **kw):
        with tracked_configs():
            from qt_ui.components.match_dialog import MatchDialog
            return MatchDialog("CR-Bot", "Hog 2.6", matches=3, **kw)

    def test_nothing_is_chosen_for_the_user(self):
        d = self.dialog()
        self.assertFalse(d.go.isEnabled())
        self.assertIsNone(d.choice)
        d.go.click()
        self.assertIsNone(d.choice)

    def test_training(self):
        d = self.dialog()
        d.training.setChecked(True)
        self.assertTrue(d.go.isEnabled())
        d.matches.setValue(5)
        d.go.click()
        self.assertEqual(d.choice, {"mode": "training", "matches": 5})

    def test_battle_needs_the_risk_acknowledged_every_time(self):
        d = self.dialog()
        d.battle.setChecked(True)
        self.assertFalse(d.risk.isHidden())
        self.assertFalse(d.go.isEnabled())
        d.risk.setChecked(True)
        self.assertTrue(d.go.isEnabled())
        d.training.setChecked(True)
        d.battle.setChecked(True)
        self.assertFalse(d.risk.isChecked())
        d.risk.setChecked(True)
        d.go.click()
        self.assertEqual(d.choice, {"mode": "ladder", "matches": 3})

    def test_cancel(self):
        d = self.dialog()
        d.training.setChecked(True)
        d.reject()
        self.assertIs(d.choice, False)


class ManagerTest(unittest.TestCase):
    """The real model manager: the dialog opens when the loop asks, and its answer reaches the loop."""

    def setUp(self):
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication([])

    def manager(self):
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from royale.model_manager import HOG, Model
            neural = Model("cr-bot", "CR-Bot", "x", cards=HOG, deck_name="Hog 2.6 (base cards)", mode="replay")
            with patch.object(ui, "models", return_value=[neural]), patch.object(
                    ui, "page", return_value={"total": 0, "items": []}):
                return ui.RoyaleModelManager()

    def start(self, manager):
        device = SimpleNamespace(tap=lambda p: None, open_link=lambda url: None)

        def fake_run():
            manager.phone_feed, manager.player.dispatch = True, device
        with patch.object(manager, "run", fake_run), patch("royale.autoplay.read_words", return_value=LOBBY), \
                patch("royale.autoplay.MatchLoop.start"):
            manager.start_autoplay()
            manager._autoplay_tick()
        return manager.autoplay

    def test_the_deck_check_and_the_question_are_always_in_the_loop(self):
        manager = self.manager()
        made = self.start(manager)
        self.assertIsNotNone(made.verify_deck)
        self.assertIsNotNone(made.choose)

    def test_the_answer_reaches_the_loop(self):
        for answer in ("start", "cancel"):
            manager = self.manager()
            made = self.start(manager)
            made._thread = SimpleNamespace(is_alive=lambda: True)
            manager._autoplay_tick()
            self.assertIsNone(manager._match_dialog)
            made.state = "choose"
            manager._autoplay_tick()
            dialog = manager._match_dialog
            self.assertIsNotNone(dialog)
            manager._autoplay_tick()
            self.assertIs(manager._match_dialog, dialog)            # one dialog
            self.assertIsNone(made.choose())
            dialog.training.setChecked(True)
            (dialog.go.click if answer == "start" else dialog.reject)()
            self.assertEqual(made.choose(), {"mode": "training", "matches": 3} if answer == "start" else False)

    def test_stop_and_the_emergency_stop_close_the_question(self):
        for stop in ("stop_analysis", "emergency_stop"):
            manager = self.manager()
            made = self.start(manager)
            made._thread = SimpleNamespace(is_alive=lambda: True)
            made.state = "choose"
            manager._autoplay_tick()
            dialog = manager._match_dialog
            getattr(manager, stop)()
            self.assertFalse(dialog.isVisible())
            self.assertFalse(made.choose())
            self.assertTrue(made.stop_event.is_set())

    def test_missing_cards_are_said_and_nothing_starts(self):
        manager = self.manager()
        with patch.object(manager, "_launch_loop") as launch:
            manager._auto_pending, manager._prepared = True, None
            manager._play_cards = ("hog-rider",)
            with patch("royale.deck_check.missing_cards", return_value=["hog-rider"]):
                manager._prepare_deck("main")
            manager._autoplay_tick()
            launch.assert_not_called()
        self.assertIn("hog-rider", manager.auto_status.text())


if __name__ == "__main__":
    unittest.main()
