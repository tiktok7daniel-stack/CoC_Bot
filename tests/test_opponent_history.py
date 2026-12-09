"""6.9.76: a recorded opponent play is withdrawn once its troop is shown to be ours."""
import os
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
sys.path.insert(0, str(SRC))
from royale.perception.history import withdraw_plays

try:
    if not (CLASH_AI / "clashai/neural_telemetry.py").is_file():
        raise ImportError("no local Clash-AI runtime")
    sys.path.insert(0, str(CLASH_AI))
    from clashai.neural_telemetry import _load_upstream
    _load_upstream()
    from cr_bot.domain.game_state import Match
    from cr_bot.trackers.enemy_cards.tracker import EnemyCardTracker
    from cr_bot.vision.units import detection_from_dict
except ImportError:                      # pragma: no cover - the runtime exists only on the user's PC
    EnemyCardTracker = None


@unittest.skipIf(EnemyCardTracker is None, "local Clash-AI runtime not available")
class WithdrawPlaysTest(unittest.TestCase):
    def setUp(self):
        self.tracker = EnemyCardTracker(debug=False)
        self.tracker.start_match(150, 270, now_s=0)
        for i in range(6):
            self.see(7, i)
        self.assertEqual([p.card for p in self.tracker.detected_card_plays], ["electro-wizard"])
        self.elixir = self.tracker.elixir_enemy_est

    def see(self, track, i, team="enemy"):
        y = 800 + i * 20
        box = dict(class_name="electro-wizard", team=team, confidence=.9, x1=200, y1=y, x2=330, y2=y + 130,
                   center_x=265, center_y=y + 65, track_id=track)
        self.tracker.update(270 - i * .25, [Match(detection_from_dict(box), None)], now_s=i * .25)

    def test_withdrawn_play_leaves_history_seen_cards_and_refunds_elixir(self):
        removed = withdraw_plays(self.tracker, {7})
        self.assertEqual([p.track_id for p in removed], [7])
        self.assertEqual(self.tracker.detected_card_plays, [])
        self.assertEqual(self.tracker.confirmed_seen_cards, set())
        self.assertAlmostEqual(self.tracker.elixir_enemy_est, min(10, self.elixir + removed[0].cost))

    def test_other_tracks_and_repeated_calls_are_untouched(self):
        self.assertEqual(withdraw_plays(self.tracker, {8}), [])
        withdraw_plays(self.tracker, {7})
        self.assertEqual(withdraw_plays(self.tracker, {7}), [])

    def test_a_withdrawn_troop_is_not_recorded_again(self):
        withdraw_plays(self.tracker, {7})
        for i in range(6, 12):
            self.see(7, i)
        self.assertEqual(self.tracker.detected_card_plays, [])


if __name__ == "__main__":
    unittest.main()
