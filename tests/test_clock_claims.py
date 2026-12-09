"""6.9.81: a troop already on the field never takes a new opponent deploy clock, and a play is withdrawn on team
evidence only while it is young."""
import os
import sys
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
CLASH_AI = Path(os.environ.get("CLASH_AI_ROOT", "C:/AI/clash-ai"))
sys.path.insert(0, str(SRC))
from royale.perception.clocks import guard_clock_claims
from royale.perception.history import PlayAges, withdraw_plays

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


def troop(track, name, x, y):
    return Match(detection_from_dict(dict(class_name=name, team="enemy", confidence=.9, x1=x - 60, y1=y - 60,
                                          x2=x + 60, y2=y + 60, center_x=x, center_y=y, track_id=track)), None)


def clock(x, y):
    return dict(class_name="clock", team="enemy", confidence=.9, x1=x - 40, y1=y - 40, x2=x + 40, y2=y + 40,
                center_x=x, center_y=y)


@unittest.skipIf(EnemyCardTracker is None, "local Clash-AI runtime not available")
class ClockClaimTest(unittest.TestCase):
    def setUp(self):
        self.tracker = EnemyCardTracker(debug=False)
        self.tracker.start_match(150, 270, now_s=0)
        guard_clock_claims(self.tracker)

    def step(self, i, troops, clocks=()):
        self.tracker.update(270 - i * .25, troops, list(clocks), now_s=i * .25)

    def cards(self):
        return [(play.card, play.track_id) for play in self.tracker.detected_card_plays]

    def test_a_troop_on_the_field_before_the_clock_does_not_take_it(self):
        for i in range(4):                       # the witch walks in for a second, no clock
            self.step(i, [troop(5, "witch", 300, 500 + i * 5)])
        for i in range(4, 10):                   # a clock appears under it
            self.step(i, [troop(5, "witch", 300, 520)], [clock(300, 600)])
        self.assertEqual(self.cards(), [])

    def test_a_troop_arriving_with_the_clock_takes_it(self):
        for i in range(6):
            self.step(i, [troop(9, "witch", 300, 520)], [clock(300, 600)])
        self.assertEqual(self.cards(), [("witch", 9)])

    def test_a_track_that_was_ours_does_not_take_a_remembered_clock(self):
        """Recorded match 2026-12-03 f8497-f8573: our Ice Golem's track (639), handed to the opponent's Mega Knight,
        reached the tracker as the opponent's only after the clock; the remembered-clock path let it claim."""
        born = {639: 0.0}
        guard_clock_claims(self.tracker, born.get)
        self.step(4, [], [clock(300, 600)])                 # the clock appears at 1.0 s, nobody on it
        for i in range(5, 10):                              # 639 first reaches the tracker as the opponent's
            self.step(i, [troop(639, "ice-golem", 300, 520)])
        self.assertEqual(self.cards(), [])

    def test_the_guard_is_installed_once(self):
        self.assertIs(guard_clock_claims(self.tracker), guard_clock_claims(self.tracker))


@unittest.skipIf(EnemyCardTracker is None, "local Clash-AI runtime not available")
class YoungWithdrawalTest(unittest.TestCase):
    def setUp(self):
        self.tracker = EnemyCardTracker(debug=False)
        self.tracker.start_match(150, 270, now_s=0)
        for i in range(6):
            self.tracker.update(270 - i * .25, [troop(7, "witch", 300, 520)], [clock(300, 600)], now_s=i * .25)
        self.ages = PlayAges()
        self.ages.update(self.tracker, 1.5)

    def test_a_play_shown_ours_soon_after_is_withdrawn(self):
        self.assertEqual(len(withdraw_plays(self.tracker, self.ages.fresh({7}, 3.0))), 1)

    def test_a_track_shown_ours_long_after_keeps_its_play(self):
        self.assertEqual(withdraw_plays(self.tracker, self.ages.fresh({7}, 30.0)), [])
        self.assertEqual([play.card for play in self.tracker.detected_card_plays], ["witch"])


if __name__ == "__main__":
    unittest.main()
