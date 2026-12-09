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
SEARCH = [w("Searching for opponent", 0.5, 0.4), w("Cancel", 0.5, 0.8)]
CARDS_TAB = [w("Deck 1", 0.3, 0.15), w("Shop", 0.1, 0.95), w("Cards", 0.3, 0.95)]
COPY = [w("Copy deck?", 0.5, 0.4), w("Copy", 0.5, 0.6)]
REPLACE = [w("Replace deck?", 0.5, 0.4), w("OK", 0.5, 0.6)]


class FakePhone:
    """Screens change on taps the way the game does; a battle lasts `battle_looks` looks."""

    def __init__(self, battle_looks=3, extra=None, search_looks=2):
        self.screen, self.taps, self.looks, self.battle_looks, self.extra = "lobby", [], 0, battle_looks, extra
        self.search_looks, self.links = search_looks, []
        self.rgb = SimpleNamespace(shape=(2400, 1080, 3))

    def frames(self):
        if self.screen == "search":
            self.looks += 1
            if self.looks > self.search_looks:
                self.screen, self.looks = "battle", 0
        if self.screen == "battle":
            self.looks += 1
            if self.looks > self.battle_looks:
                self.screen, self.looks = "result", 0
        return self.rgb, 0.0, None

    def words(self, _rgb):
        return {"lobby": LOBBY, "menu": MENU, "camp": CAMP, "result": RESULT, "battle": [], "search": SEARCH,
                "cards_tab": CARDS_TAB, "copy": COPY, "replace": REPLACE,
                "unknown": [w("???", 0.5, 0.5)], "offer": self.extra}[self.screen]

    def in_battle(self, _rgb):
        return self.screen == "battle"

    def open_link(self, url):
        self.links.append(url)
        self.screen = "copy"

    def tap(self, point):
        self.taps.append((self.screen, point))
        if self.screen == "copy":
            self.screen = "replace"
        elif self.screen == "replace":
            self.screen = "cards_tab"
        elif self.screen == "cards_tab" and point[1] > 0.9:
            self.screen = "lobby"
        elif self.screen == "lobby" and abs(point[1] - 0.78) < 0.02:
            self.screen = "search"
        elif self.screen == "lobby" and point[1] < 0.2:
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


def loop(phone, matches=2, dry=False, **kw):
    clock = Clock()
    player = SimpleNamespace(enabled=False)
    seen = []
    marks = []
    m = MatchLoop(phone.frames, phone.words, phone.tap, phone.in_battle, player, matches=matches,
                  dry=lambda: dry, report=seen.append, mark=lambda p, d: marks.append(d), clock=clock,
                  sleep=lambda s: (clock.sleep(s), seen.append(("enabled", player.enabled)) if phone.screen == "battle" else None),
                  open_link=phone.open_link, **kw)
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

    def test_no_battle_is_started_before_the_model_analyses(self):
        # 6.9.87: a battle started while CR-Bot was still loading began unseen and could not be played.
        phone = FakePhone()
        loaded = []
        m, *_ = loop(phone, matches=1, ready=lambda: len(loaded) > 0)
        m.sleep = lambda s: (m.clock.sleep(s), loaded.append(1) if m.clock.t >= 10 else None)
        m.run()
        self.assertEqual(m.done, 1)
        self.assertGreaterEqual(m.clock.t, 10)
        phone = FakePhone()
        m, *_ = loop(phone, matches=1, ready=lambda: False)
        m.run()
        self.assertEqual(phone.taps, [])
        self.assertIn("did not start", m.reason)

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

    def test_a_moment_without_the_battle_hud_is_not_the_end_of_the_battle(self):
        # 6.9.88: "Elixir bar is full!" hid the HUD for ~0.8 s in a recorded match; that is not a battle end.
        phone = FakePhone(battle_looks=6)
        real = phone.in_battle
        hidden = {"looks": 0}

        def blinking(rgb):
            if phone.screen == "battle" and phone.looks == 3 and hidden["looks"] < 2:
                hidden["looks"] += 1
                return False
            return real(rgb)

        phone.in_battle = blinking
        m, *_ = loop(phone, matches=1)
        m.run()
        self.assertEqual(hidden["looks"], 2)
        self.assertEqual(m.done, 1)
        self.assertEqual(phone.screen, "result")            # counted when the battle really ended, not at the blink
        self.assertEqual([s for s, _ in phone.taps], ["lobby", "menu", "camp"])   # nothing tapped mid-battle

    def test_battle_that_never_ends_stops(self):
        phone = FakePhone(battle_looks=10 ** 9)
        m, *_ = loop(phone)
        m.run()
        self.assertIn("did not end", m.reason)


class SessionResultsAndRecoveryTest(unittest.TestCase):
    """6.9.88: one result per battle, session statistics, bounded game restarts."""

    def test_result_words_of_a_real_loss_screen(self):
        # read_words on the LDPlayer Training Camp loss screen (2026-12-06 15:50:13): Winner over the trainer's banner.
        loss = [("WINNeR!", 0.32, 0.09, 0.42, 0.11, 0.9), ("Trainer", 0.24, 0.26, 0.34, 0.28, 0.9),
                ("DANIEL", 0.32, 0.56, 0.42, 0.58, 0.9)]
        self.assertEqual(autoplay.battle_result(loss), "loss")
        self.assertEqual(autoplay.battle_result([w("Winner!", 0.5, 0.52)]), "win")
        self.assertIsNone(autoplay.battle_result([w("OK", 0.5, 0.9)]))                    # no Winner: not a result
        self.assertIsNone(autoplay.battle_result([w("Winner!", 0.5, 0.1), w("Winner!", 0.5, 0.5)]))

    def test_every_battle_gets_its_result_and_the_session_counts_them(self):
        global RESULT
        saved = RESULT
        RESULT = [w("Winner!", 0.5, 0.1), w("OK", 0.5, 0.9)]
        try:
            phone = FakePhone()
            m, _player, seen, _marks = loop(phone, matches=2)
            m.run()
        finally:
            RESULT = saved
        self.assertEqual([r["result"] for r in m.results], ["loss", "loss"])     # the last one read before the end
        self.assertEqual(m.stats(), {"battles": 2, "wins": 0, "losses": 2, "unknown": 0, "restarts": 0})
        self.assertIn("W 0 / L 2", [s for s in seen if isinstance(s, str)][-1])           # the final status line

    def stuck_phone(self, recover_after):
        phone = FakePhone(battle_looks=2)
        phone.screen = "unknown"
        phone.restarts = 0

        def restart():
            phone.restarts += 1
            if phone.restarts >= recover_after:
                phone.screen = "lobby"

        return phone, restart

    def test_a_screen_it_cannot_leave_restarts_the_game_and_the_session_goes_on(self):
        phone, restart = self.stuck_phone(recover_after=1)
        m, *_ = loop(phone, matches=1, restart_game=restart)
        m.run()
        self.assertEqual(phone.restarts, 1)
        self.assertEqual(m.done, 1)
        self.assertEqual(m.stats()["restarts"], 0)          # counted in a row: a battle since resets it

    def test_restarts_are_bounded(self):
        phone, restart = self.stuck_phone(recover_after=99)
        m, *_ = loop(phone, matches=1, restart_game=restart)
        m.run()
        self.assertEqual(phone.restarts, autoplay.MAX_GAME_RESTARTS)
        self.assertEqual(m.done, 0)
        self.assertIn("unknown screen", m.reason)
        self.assertEqual([t for t in phone.taps], [])        # never a random tap on the unknown screen

    def test_no_restart_in_a_dry_run_or_without_a_device_that_can(self):
        phone, restart = self.stuck_phone(recover_after=1)
        m, *_ = loop(phone, matches=1, dry=True, restart_game=restart)
        m.run()
        self.assertEqual(phone.restarts, 0)
        phone, _ = self.stuck_phone(recover_after=1)
        m, *_ = loop(phone, matches=1)
        m.run()
        self.assertIn("unknown screen", m.reason)


class ModesAndDeckTest(unittest.TestCase):
    def test_ladder_presses_battle_and_waits_matchmaking(self):
        phone = FakePhone()
        m, player, seen, _ = loop(phone, matches=1, mode="ladder")
        m.run()
        self.assertEqual([s for s, _ in phone.taps], ["lobby"])     # Battle only; Cancel is never pressed
        self.assertEqual(m.done, 1)
        self.assertTrue(any("looking for an opponent" in x for x in seen if isinstance(x, str)))

    def test_deck_copied_then_training(self):
        from royale.autoplay import model_deck_link
        from royale.model_manager import HOG
        link = model_deck_link(HOG)
        # Hog Rider, Fireball, The Log first: none has an Evolution / Hero form, so Cannon / Musketeer / Skeletons /
        # Ice Spirit / Ice Golem cannot land in the Evolution / Hero slots (6.9.70)
        self.assertTrue(link.startswith("clashroyale://copyDeck?deck=26000021;28000000;28000011;"), link)
        phone = FakePhone()
        m, *_ = loop(phone, matches=1, deck_link=link)
        m.run()
        self.assertEqual(phone.links, [link])
        order = [s for s, _ in phone.taps]
        self.assertEqual(order[:3], ["copy", "replace", "cards_tab"])  # Copy, its OK, back to the Battle tab
        self.assertEqual(order[3:], ["lobby", "menu", "camp", "result"][:len(order) - 3])
        self.assertEqual(m.done, 1)

    def test_deck_window_missing_stops(self):
        phone = FakePhone()
        phone.open_link = lambda url: None                            # the link did nothing
        m, *_ = loop(phone, deck_link="clashroyale://copyDeck?deck=1")
        m.open_link = phone.open_link
        m.run()
        self.assertIn("copy-deck window did not open", m.reason)
        self.assertEqual(phone.taps, [])

    def test_hog_deck_copies_base_forms_into_the_special_slots(self):
        from royale.autoplay import base_form_order, cards_with_special_forms
        from royale.crbot_play import card_key
        from royale.model_manager import HOG
        special = cards_with_special_forms()
        self.assertTrue({"cannon", "musketeer", "skeletons", "icespirit", "icegolem"} <= special)
        order = base_form_order(HOG)
        self.assertEqual(sorted(order), sorted(HOG))                       # same 8 cards, only the order changes
        self.assertEqual([card_key(c) for c in order[:3]], ["hogrider", "fireball", "thelog"])

    def test_unknown_deck_card_gives_no_link(self):
        from royale.autoplay import model_deck_link
        self.assertIsNone(model_deck_link(["hog-rider", "not-a-card"] * 4))

    def test_mode_validated(self):
        with self.assertRaises(ValueError):
            MatchLoop(None, None, None, None, SimpleNamespace(enabled=False), mode="2v2")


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
            with patch.object(ui, "roster", return_value=[neural]), patch.object(
                    ui, "page", return_value={"total": 0, "items": []}):
                manager = ui.RoyaleModelManager()
            taps = []
            device = SimpleNamespace(tap=taps.append, open_link=lambda url: None)

            def fake_run():                                   # what run() does for a CR-Bot Live phone session
                self.assertTrue(manager._auto_pending)        # -> it builds the device input although Play is off
                manager.phone_feed = True
                manager.player.dispatch = device
            with patch.object(manager, "run", fake_run), patch("royale.autoplay.read_words", return_value=LOBBY):
                manager.start_autoplay()                      # no MuMu configured here: the device is ready at once
                manager._autoplay_tick()
                self.assertTrue(manager.autoplay.running)
                self.assertEqual(manager.autoplay.mode, "training")
                self.assertIn("copyDeck", manager.autoplay.deck_link)
                self.assertFalse(manager.player.enabled)      # the model plays only once a battle is seen
                manager.stop_analysis()
                manager.autoplay._thread.join(3)
            self.assertFalse(manager.autoplay.running)


    def test_mumu_prepared_before_the_loop(self):
        """MuMu copy launched, its ADB address awaited, Clash Royale started - all before Live and the loop."""
        import os
        from unittest.mock import patch
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from PySide6.QtWidgets import QApplication
        from tracked_configs import tracked_configs
        QApplication.instance() or QApplication([])
        calls = []
        runtime = SimpleNamespace(adb="adb.exe", wait_address=lambda index, timeout: calls.append(("wait", index)) or "127.0.0.1:16384")
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            with patch.object(ui, "page", return_value={"total": 0, "items": []}):
                manager = ui.RoyaleModelManager()
            boot = patch("royale.crbot_play.AdbTaps._call", lambda self, *words, timeout=4: "1\n")
            with patch("gui_server.emu_setup.account_copy",
                       return_value=({"emulator": "mumu"}, "MuMuManager.exe", {"index": "2"})), \
                    patch("gui_server.emu_setup.launch", side_effect=lambda app, acc, royale=None: calls.append("launch") or "ok"), \
                    patch("royale.crbot_play.AdbTaps.display_size", lambda self: (720, 1280)), \
                    patch("royale.android_phone.emulator_info", return_value={"size": (720, 1280)}), \
                    patch("mumu_runtime.MuMuRuntime", return_value=runtime), boot, \
                    patch.object(manager, "configured_transport", return_value="mumu"), \
                    patch("royale.crbot_play.AdbTaps.start_game", lambda self: calls.append(("game", self.serial))):
                manager._prepare_emulator({}, "main")
            self.assertIs(manager._prepared, True)
            self.assertEqual(calls, ["launch", ("wait", "2"), ("game", "127.0.0.1:16384")])
            with patch("gui_server.emu_setup.account_copy", return_value=({}, None, None)), \
                    patch.object(manager, "configured_transport", return_value="mumu"):
                manager._prepare_emulator({}, "main")
            self.assertIsInstance(manager._prepared, str)          # not linked: a message, no loop

    def test_prepare_never_starts_another_copy_than_the_picked_one(self):
        import os
        from unittest.mock import patch
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from PySide6.QtWidgets import QApplication
        from tracked_configs import tracked_configs
        QApplication.instance() or QApplication([])
        launched = []
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            with patch.object(ui, "page", return_value={"total": 0, "items": []}):
                manager = ui.RoyaleModelManager()
            manager._chosen = {"emulator": "mumu", "index": "1", "name": "MuMu Player"}
            with patch("gui_server.emu_setup.account_copy", return_value=({"emulator": "ldplayer"}, "ld", {"index": 0})), \
                    patch("gui_server.emu_setup.launch", side_effect=lambda *a, **k: launched.append(a) or "ok"), \
                    patch.object(manager, "configured_transport", return_value="mumu"):
                manager._prepare_emulator({}, "main")
            self.assertEqual(launched, [])                       # nothing started
            self.assertIsInstance(manager._prepared, str)        # a clear message instead

    def test_account_copy_for_royale_ignores_the_accounts_clash_of_clans_emulator(self):
        from unittest.mock import patch
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from tracked_configs import tracked_configs
        with tracked_configs():
            from gui_server import emu_setup
            app = {"emulator": "ldplayer", "royale_emulator": "bluestacks", "emulator_links": {"main": 3},
                   "royale_emulator_links": {"bluestacks": {"main": "1"}}}
            seen = []

            def fake_copies(profile):
                seen.append(profile["emulator"])
                return None, [{"index": "0", "title": "BS", "running": True}, {"index": "1", "title": "BS-1", "running": True}]
            with patch.object(emu_setup, "copies", fake_copies), patch.object(emu_setup, "is_royale", return_value=False):
                profile, _console, copy = emu_setup.account_copy(app, "main", royale=True)
            self.assertEqual((profile["emulator"], copy["index"]), ("bluestacks", "1"))
            self.assertEqual(seen, ["bluestacks"])

    def test_ldplayer_prepared_before_the_loop(self):
        """LDPlayer: same path - copy launched, its ADB (adb.exe next to ldconsole) answers 'device', Android booted,
        the game started on 127.0.0.1:5555+2*index."""
        import os
        from unittest.mock import patch
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from PySide6.QtWidgets import QApplication
        from tracked_configs import tracked_configs
        QApplication.instance() or QApplication([])
        calls, states = [], iter(["offline", "device"])
        profile = {"emulator": "ldplayer"}
        with tracked_configs():
            from qt_ui.components import royale_model_manager as ui
            with patch.object(ui, "page", return_value={"total": 0, "items": []}):
                manager = ui.RoyaleModelManager()
            with patch("gui_server.emu_setup.account_copy", return_value=(profile, "C:/LDPlayer9/ldconsole.exe", {"index": 1})), \
                    patch("gui_server.emu_setup.launch", side_effect=lambda app, acc, royale=None: calls.append("launch") or "ok"), \
                    patch("royale.crbot_play.AdbTaps.display_size", lambda self: (720, 1280)), \
                    patch("royale.android_phone.emulator_info", return_value={"size": (720, 1280)}), \
                    patch("gui_server.emu_setup.adb_exe", return_value="C:/LDPlayer9/adb.exe"), \
                    patch("gui_server.emu_setup.address", return_value="127.0.0.1:5557"), \
                    patch("gui_server.emu_setup.adb_state", side_effect=lambda adb, addr: next(states)), \
                    patch("time.sleep"), \
                    patch("royale.crbot_play.AdbTaps._call", lambda self, *words, timeout=4: "1"), \
                    patch.object(manager, "configured_transport", return_value="ldplayer"), \
                    patch("royale.crbot_play.AdbTaps.start_game", lambda self: calls.append(("game", self.adb, self.serial))):
                manager._prepare_emulator({}, "main")
            self.assertIs(manager._prepared, True)
            self.assertEqual(calls, ["launch", ("game", "C:/LDPlayer9/adb.exe", "127.0.0.1:5557")])

    def test_emulator_device_and_input_for_ldplayer_and_bluestacks(self):
        from unittest.mock import patch
        from royale.crbot_play import AdbTaps, device_input, emulator_device
        for emulator, address in (("ldplayer", "127.0.0.1:5559"), ("bluestacks", "127.0.0.1:5565")):
            with patch("gui_server.emu_setup.account_copy", return_value=({"emulator": emulator}, "console", {"index": 2})), \
                    patch("gui_server.emu_setup.adb_exe", return_value="adb"), \
                    patch("gui_server.emu_setup.address", return_value=address):
                self.assertEqual(emulator_device({}, "main"), ("adb", address, (emulator, "console", "2")))
                taps = device_input(emulator, app={}, account="main")
                self.assertIsInstance(taps, AdbTaps)
                self.assertEqual(taps.serial, address)
        with patch("gui_server.emu_setup.account_copy", return_value=({"emulator": "ldplayer"}, "console", None)):
            with self.assertRaises(RuntimeError):
                emulator_device({}, "main")                 # not linked: a clear error, no guessed device
        with patch("gui_server.emu_setup.account_copy", return_value=({"emulator": "ldplayer"}, "c", {"index": 0})), \
                patch("gui_server.emu_setup.adb_exe", return_value=None), \
                patch("gui_server.emu_setup.address", return_value="127.0.0.1:5555"):
            with self.assertRaises(RuntimeError):
                emulator_device({}, "main")

if __name__ == "__main__":
    unittest.main()
