"""One-button auto play (royale.autoplay.MatchLoop): real loop, a scripted fake phone (OCR words + battle flag)."""
import sys, unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale import autoplay
from royale.autoplay import MatchLoop, menu_button


def w(text, x, y):
    return (text, x - 0.05, y - 0.01, x + 0.05, y + 0.01, 0.9)


LOBBY = [w("Battle", 0.5, 0.78), w("Shop", 0.1, 0.95), w("Cards", 0.3, 0.95), w("Pass Royale", 0.5, 0.2)]
MENU = [w("Battle Log", 0.7, 0.2), w("Leaderboards", 0.7, 0.26), w("Training Camp", 0.7, 0.32), w("Settings", 0.7, 0.38)]
CAMP = [w("Training Camp", 0.5, 0.15), w("Battle", 0.5, 0.7)]
RESULT = [w("Winner", 0.5, 0.3), w("OK", 0.5, 0.9)]


class FakePhone:
    """Screens change on taps the way the game does; a battle lasts `battle_looks` looks."""

    def __init__(self, battle_looks=3, extra=None):
        self.screen, self.taps, self.looks, self.battle_looks, self.extra = "lobby", [], 0, battle_looks, extra
        self.rgb = SimpleNamespace(shape=(2400, 1080, 3))

    def frames(self):
        if self.screen == "battle":
            self.looks += 1
            if self.looks > self.battle_looks:
                self.screen, self.looks = "result", 0
        return self.rgb, 0.0, None

    def words(self, _rgb):
        return {"lobby": LOBBY, "menu": MENU, "camp": CAMP, "result": RESULT, "battle": [],
                "unknown": [w("???", 0.5, 0.5)], "offer": self.extra}[self.screen]

    def in_battle(self, _rgb):
        return self.screen == "battle"

    def tap(self, point):
        self.taps.append((self.screen, point))
        if self.screen == "lobby" and point[1] < 0.2:
            self.screen = "menu"
        elif self.screen == "menu" and abs(point[1] - 0.32) < 0.02:
            self.screen = "camp"
        elif self.screen == "camp":
            self.screen = "battle"
        elif self.screen == "result":
            self.screen = "lobby"


class Clock:
    t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def loop(phone, matches=2, dry=False):
    clock = Clock()
    player = SimpleNamespace(enabled=False)
    seen = []
    marks = []
    m = MatchLoop(phone.frames, phone.words, phone.tap, phone.in_battle, player, matches=matches,
                  dry=lambda: dry, report=seen.append, mark=lambda p, d: marks.append(d), clock=clock,
                  sleep=lambda s: (clock.sleep(s), seen.append(("enabled", player.enabled)) if phone.screen == "battle" else None))
    return m, player, seen, marks


class MatchLoopTest(unittest.TestCase):
    def test_full_cycle_two_battles(self):
        phone = FakePhone()
        m, player, seen, _ = loop(phone, matches=2)
        m.run()
        order = [s for s, _ in phone.taps]
        self.assertEqual(order, ["lobby", "menu", "camp", "result", "lobby", "menu", "camp"])
        self.assertEqual(m.done, 2)
        self.assertIn("done · 2 battles", m.reason)
        self.assertIn(("enabled", True), seen)            # the model played only during the battle
        self.assertFalse(player.enabled)

    def test_lobby_shop_tab_and_pass_banner_do_not_stop_it(self):
        phone = FakePhone()
        m, *_ = loop(phone, matches=1)
        m.run()
        self.assertEqual(m.done, 1)

    def test_purchase_popup_is_never_tapped(self):
        phone = FakePhone(extra=[w("Buy for 500 gems?", 0.5, 0.5), w("OK", 0.5, 0.8)])
        phone.screen = "offer"
        m, *_ = loop(phone)
        m.run()
        self.assertEqual(phone.taps, [])
        self.assertIn("gems", m.reason)

    def test_unknown_screen_gives_up_without_tapping(self):
        phone = FakePhone()
        phone.screen = "unknown"
        m, *_ = loop(phone)
        m.run()
        self.assertEqual(phone.taps, [])
        self.assertIn("unknown screen", m.reason)

    def test_dry_run_marks_but_never_taps(self):
        phone = FakePhone()
        m, _, seen, marks = loop(phone, dry=True)
        clock_limit = []
        original = m.sleep
        def sleep(s):
            original(s)
            clock_limit.append(s)
            if len(clock_limit) > 5:
                m.stop("test over")
        m.sleep = sleep
        m.run()
        self.assertEqual(phone.taps, [])
        self.assertTrue(marks and all(marks))
        self.assertTrue(any(isinstance(s, str) and s.startswith("DRY · would tap the menu") for s in seen))

    def test_stop_switches_the_player_off(self):
        player = SimpleNamespace(enabled=True)
        m = MatchLoop(lambda: None, lambda r: [], lambda p: None, lambda r: False, player)
        m.stop()
        self.assertFalse(player.enabled)

    def test_battle_that_never_ends_stops(self):
        phone = FakePhone(battle_looks=10 ** 9)
        m, *_ = loop(phone)
        m.run()
        self.assertIn("did not end", m.reason)


class MenuButtonTest(unittest.TestCase):
    def test_original_position_on_9_16(self):
        x, y = menu_button(720, 1280)
        self.assertAlmostEqual(x, 0.93)
        self.assertAlmostEqual(y, 0.10)

    def test_top_anchored_on_20_9(self):
        x, y = menu_button(1080, 2400)
        self.assertAlmostEqual(x, 0.93)
        self.assertAlmostEqual(y, 0.10 * 1280 / 720 * 1080 / 2400, places=4)   # same distance from the top in width units
        _, y2 = menu_button(1080, 2520, viewport=(0, 60, 1080, 2460))
        self.assertAlmostEqual(y2, (60 + 0.08 * 2400) / 2520, places=3)


class ManagerAutoplayTest(unittest.TestCase):
    """The real RoyaleModelManager button: starts Live with input, then the loop with the device's tap."""

    def test_button_starts_loop_on_the_live_device(self):
        import os, time
        from unittest.mock import patch
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from PySide6.QtWidgets import QApplication
        from tracked_configs import tracked_configs
        QApplication.instance() or QApplication([])
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            from royale.model_manager import HOG, Model
            neural = Model("cr-bot", "CR-Bot v0.5 PPO + GRU", "RecurrentHybridPolicy",
                           cards=HOG, deck_name="Hog 2.6 (base cards)", mode="replay")
            with patch.object(ui, "models", return_value=[neural]), patch.object(
                    ui, "page", return_value={"total": 0, "items": []}):
                manager = ui.RoyaleModelManager()
            taps = []
            device = SimpleNamespace(tap=taps.append)

            def fake_run():                                   # what run() does for a CR-Bot Live phone session
                self.assertTrue(manager._auto_pending)        # -> it builds the device input although Play is off
                manager.phone_feed = True
                manager.player.dispatch = device
            with patch.object(manager, "run", fake_run), patch("royale.autoplay.read_words", return_value=LOBBY):
                manager.start_autoplay()
                self.assertTrue(manager.autoplay.running)
                self.assertFalse(manager.player.enabled)      # the model plays only once a battle is seen
                manager.stop_analysis()
                manager.autoplay._thread.join(3)
            self.assertFalse(manager.autoplay.running)


if __name__ == "__main__":
    unittest.main()
