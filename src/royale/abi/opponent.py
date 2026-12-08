"""The opponent as far as the screen shows it: what it played, its elixir and cycle as estimates, its likely cards.

Nothing here is certain unless it was seen. The elixir is the clock's income minus the costs of the plays seen
(an Elixir Collector, a Mirror or a play we missed make it wrong: it carries an uncertainty that grows with
time since the last play). The cycle uses the game's rule that a played card goes to the back of an 8-card queue,
so with four or more plays seen, a seen card that is not among the last four plays is in the hand. Unseen cards are
guessed from pro.json's deck statistics as probabilities.

7.0: `deck_hypotheses`, `predicted_cards` and `archetypes` read the decks the app knows (abi.deck_guess). Measured
leave-one-out on the 172 meta decks (scripts/opponent_eval.py): naming the hidden cards, precision 0.413 / 0.447 /
0.499 / 0.499 after 2 / 3 / 4 / 5 cards seen, against 0.379 / 0.380 / 0.364 / 0.349 for pro.json alone. They are
offered beside `unseen_guess`, which still feeds `in_hand` (its probabilities were calibrated in 6.13).
"""
from dataclasses import dataclass, field

from royale.abi import cards as cardinfo
from royale.spatial import tactics

START_ELIXIR = 5.0


@dataclass
class Play:
    card: str
    t: float
    tile: tuple = None
    tile_kind: str = "unknown"          # drop / drop_or_first_seen / first_seen_after_moving


@dataclass
class OpponentModel:
    deck_size: int = 8
    plays: list = field(default_factory=list)

    def saw(self, card, t, tile=None, tile_kind="unknown"):
        card = tactics.norm(card)
        if any(p.card == card and abs(p.t - t) < 1.0 for p in self.plays):
            return False
        self.plays.append(Play(card, t, tile, tile_kind))
        self.plays.sort(key=lambda p: p.t)
        return True

    @property
    def seen(self):
        return list(dict.fromkeys(p.card for p in self.plays))

    def copy(self):
        """A frozen-in-time copy for a state snapshot (later plays do not reach a snapshot already taken)."""
        return OpponentModel(self.deck_size, list(self.plays))

    def elixir(self, t, rate):
        """-> (estimate, uncertainty) at battle second t. rate(t) -> elixir per second at that moment."""
        value, last, spent_at = START_ELIXIR, 0.0, 0.0
        for p in self.plays:
            value = min(10.0, value + _income(last, p.t, rate))
            value = max(0.0, value - cardinfo.card(p.card).cost)
            last = spent_at = p.t
        value = min(10.0, value + _income(last, t, rate))
        return round(value, 2), round(min(3.0, 0.5 + 0.1 * (t - spent_at)), 2)

    def in_hand(self):
        """-> {card: probability it is in their hand now} for the cards seen (and guessed when fewer than 8 known)."""
        recent = [p.card for p in self.plays][-4:]
        seen = self.seen
        out = {}
        for c in seen:
            if c in recent:
                out[c] = 0.0
            elif len(self.plays) >= 4:
                out[c] = 1.0
            else:
                out[c] = 0.5                          # the first plays: hand order unknown
        # An unseen card is in the hand only if it is in the deck (pro.json's share p, a guess) AND it holds one of
        # the hand places the seen cards leave free: P = p * free / unseen places. (6.12.0 spread `free * p / total`
        # instead, which put the top guesses at ~1.0 even when they were not in the deck: ECE 0.12, Phase D.)
        free = 4 - sum(1 for v in out.values() if v == 1.0)
        unseen = self.deck_size - len(seen)
        guesses = self.unseen_guess()
        if free > 0 and unseen > 0 and guesses:
            for c, p in guesses:
                out[c] = round(min(1.0, p) * free / unseen, 3)
        return out

    def unseen_guess(self, k=None):
        """-> [(card, probability)] for cards not seen yet, from pro.json deck statistics (names: ours)."""
        from royale import pro
        seen = self.seen
        names = {pro.key(n): n for n in _all_cards()}
        guess = [(names[c], p) for c, p in pro.predict_deck(seen, k=24)
                 if c in names and names[c] not in seen and p < 1.0]
        return guess[: (k if k is not None else self.deck_size - len(seen))]

    def deck_hypotheses(self, k=5):
        """[{probability, cards, unseen, archetype, win_condition, name, off_by}] the known decks that fit best."""
        from royale.abi import deck_guess
        return deck_guess.hypotheses(self.seen, k) if self.seen else []

    def predicted_cards(self):
        """The hidden cards, most likely first: the known decks that fit, then pro.json for the rest."""
        from royale import pro
        from royale.abi import deck_guess
        seen = self.seen
        if not seen:
            return []
        hidden = self.deck_size - len(seen)
        names = list(deck_guess.card_odds(seen))
        names += [c for c, _ in pro.predict_deck(seen, k=24) if c not in names and c not in {pro.key(x) for x in seen}]
        return names[:hidden]

    def archetypes(self):
        from royale.abi import deck_guess
        return deck_guess.archetypes(self.seen) if self.seen else {}

    def threat_odds(self):
        """-> {role: probability one card of that role is in their hand now}, for the roles that matter to defence."""
        hand = self.in_hand()
        odds = {}
        for role in ("win", "tank", "air_defense", "big_spell", "small_spell", "swarm", "building"):
            miss = 1.0
            for c, p in hand.items():
                if role in cardinfo.card(c).roles:
                    miss *= (1.0 - p)
            odds[role] = round(1.0 - miss, 3)
        return odds

    def style(self):
        """How it plays, from the tiles and times of its plays (None until it played)."""
        if not self.plays:
            return None
        tiles = [p.tile for p in self.plays if p.tile]
        lanes = [tactics.lane(x) for x, _ in tiles]
        gaps = [b.t - a.t for a, b in zip(self.plays, self.plays[1:])]
        bridge = [y for _, y in tiles if 15 <= y <= 19]
        return {"plays": len(self.plays), "left_share": round(lanes.count("left") / len(lanes), 2) if lanes else None,
                "bridge_share": round(len(bridge) / len(tiles), 2) if tiles else None,
                "mean_gap_s": round(sum(gaps) / len(gaps), 2) if gaps else None,
                "repeated": [c for c in self.seen if sum(p.card == c for p in self.plays) >= 3]}


def _income(t0, t1, rate):
    total, t = 0.0, t0
    while t < t1:
        step = min(1.0, t1 - t)
        total += rate(t) * step
        t += step
    return total


def _all_cards():
    from royale.brain import cards_db
    return list(cards_db())
