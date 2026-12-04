"""Regressions for deck admission, observation evidence, and read-only routing."""
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from royale.execution_preview import automation_available
from royale.firstlight_decks import HOG_IDS, reviewed_deck, validate_delayed_observation
from royale.game import _training_camp_confirmation, _training_camp_menu_point, tap
from royale.model_manager import Model, analysis_command
from royale.observation_contract import proposal_target, screen_evidence


class ModelContractsTests(unittest.TestCase):
    def record(self):
        hog = sorted(HOG_IDS)
        return {
            "source": "annotated_offline_replay",
            "observations": [{"owner": 0}],
            "episode": {
                "deck0": hog, "deck1": hog,
                "tags": {"deck0_form_availability": [0] * 8, "deck1_form_availability": [0] * 8},
            },
        }

    def test_specialist_requires_exact_base_forms(self):
        record = self.record()
        self.assertEqual(set(reviewed_deck(record, "hog-specialist-1")[1]), HOG_IDS)
        record["episode"]["tags"]["deck0_form_availability"][0] = 1
        with self.assertRaisesRegex(ValueError, "base-card Hog"):
            reviewed_deck(record, "hog-specialist-1")
        self.assertEqual(reviewed_deck(record, "general")[2][0], 1)

    def test_unreviewed_or_incomplete_deck_is_rejected(self):
        record = self.record()
        del record["episode"]["tags"]["deck1_form_availability"]
        with self.assertRaisesRegex(ValueError, "explicit"):
            reviewed_deck(record, "general")
        record["source"] = "raw_screen"
        with self.assertRaisesRegex(ValueError, "reviewed"):
            reviewed_deck(record, "general")

    def test_everlight_rejects_the_no_delay_record(self):
        record = self.record()
        with self.assertRaisesRegex(ValueError, "20-tick"):
            reviewed_deck(record, "everlight")
        record["command_execution_delay_ticks"] = 20
        self.assertEqual(set(reviewed_deck(record, "everlight")[1]), HOG_IDS)

    def test_everlight_requires_observed_actor_pending_state(self):
        raw = {"owner": 0, "action_mask": {"reasons": {"effective_elixir": 7, "reserved_elixir": 3}}}
        with self.assertRaisesRegex(ValueError, "explicit actor-only"):
            validate_delayed_observation(raw)
        raw["pending_actions"] = [{"action": {"owner": 1}}]
        with self.assertRaisesRegex(ValueError, "opponent"):
            validate_delayed_observation(raw)
        raw["pending_actions"] = [{"action": {"owner": 0}}]
        validate_delayed_observation(raw)
        del raw["action_mask"]["reasons"]["reserved_elixir"]
        with self.assertRaisesRegex(ValueError, "reserved_elixir"):
            validate_delayed_observation(raw)

    def test_missing_screen_data_stays_missing(self):
        evidence = screen_evidence({"frame": 4, "public_tower_hp": [None, 0],
                                    "slots": [{"card": None, "ready": False}]}, "screen")
        self.assertIsNone(evidence.clock_s)
        self.assertIsNone(evidence.elixir)
        self.assertEqual(evidence.hand, ((None, False),))
        self.assertEqual(evidence.towers, (None, 0))

    def test_foreign_coordinate_spaces_do_not_enter_farmer_preview(self):
        self.assertEqual(proposal_target((5, 15), "farmer_tile"), (5, 15))
        self.assertIsNone(proposal_target((5, 15), "firstlight_v4"))
        self.assertIsNone(proposal_target((.5, .5), "farmer_tile"))
        self.assertIsNone(proposal_target((float("nan"), .5), "screen_fraction"))

    def test_imported_models_cannot_dispatch_legacy_game_input(self):
        self.assertTrue(automation_available({}))
        self.assertTrue(automation_available({"royale_model_selection": {"model": "original"}}))
        for selection in ({"model": "cr-bot"}, {"model": "everlight"}, {"model": "royale_policy_clash"}, [], None):
            self.assertFalse(automation_available({"royale_model_selection": selection}))

    def test_selected_farmer_policy_is_passed_to_the_replay_without_fallback(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            checkpoint = root / "royale_policy_clash.onnx"
            model = Model(checkpoint.stem, "Farmer policy", "ONNX", checkpoint, mode="policy")
            source = root / "battle.json"
            source.touch()
            with self.assertRaisesRegex(ValueError, "checkpoint missing"):
                analysis_command(model, (), "cpu", source, None, root)
            checkpoint.touch()
            _, args = analysis_command(model, (), "cpu", source, None, root)
            self.assertEqual(args[1:], ["--checkpoint", str(checkpoint), "--record", str(source)])
            with self.assertRaisesRegex(ValueError, "self-play JSON"):
                analysis_command(model, (), "cpu", source, None, root, live=True)

    def test_training_camp_ocr_fallback_requires_the_full_button_label(self):
        import numpy as np

        frame = np.full((1280, 720, 3), 255, dtype=np.uint8)
        with patch("royale.game._u") as utils:
            reader = utils.return_value.Tesseract.read
            reader.return_value = " Training  Camp "
            self.assertEqual(_training_camp_menu_point(frame, []), (.64, .325))
            crop, = reader.call_args.args
            self.assertEqual(crop.shape, (64, 216))
            reader.return_value = "Battle Log"
            self.assertIsNone(_training_camp_menu_point(frame, []))
            reader.reset_mock()
            self.assertIsNone(_training_camp_menu_point(frame.transpose(1, 0, 2), []))
            reader.assert_not_called()

    def test_mumu_game_tap_uses_logical_portrait_pixels_of_selected_device(self):
        with patch("royale.game._u") as utils:
            app = utils.return_value
            app.current_emulator.return_value = "mumu"
            device = app.ADB_Manager.adbutils_device
            device.window_size.return_value = (720, 1280)
            tap(.5, .5)
            device.click.assert_called_once_with(360, 640)
            app.Input_Handler.click.assert_not_called()
            device.click.reset_mock()
            device.window_size.return_value = (1280, 720)
            with self.assertRaisesRegex(RuntimeError, "portrait"):
                tap(.5, .5)
            device.click.assert_not_called()
            app.current_emulator.return_value = "ldplayer"
            tap(.5, .5)
            app.Input_Handler.click.assert_called_once_with(.5, .5)

    def test_training_camp_confirmation_checks_the_prompt_before_returning_ok(self):
        import numpy as np

        frame = np.full((1280, 720, 3), 255, dtype=np.uint8)
        with patch("royale.game._u") as utils:
            reader = utils.return_value.Tesseract.read
            reader.return_value = "Do you want to start a training match?"
            self.assertEqual(_training_camp_confirmation(frame), (.68, .577))
            reader.return_value = "Battle"
            self.assertIsNone(_training_camp_confirmation(frame))
