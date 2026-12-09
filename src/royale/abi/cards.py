"""What each card is for, and what a deck is for: built from cards.json (royale.brain) and pro.json (royale.pro).

Roles come from the card's numbers, not from a deck: the same code describes Hog 2.6, the Native deck or any other.
Counters and synergies are pro.json shares (how often players answered / followed with a card), which is frequency
evidence only: pro.json's source (IL_Replay, 252,238 games) declares no licence and no game version, so these shares
are hints for ordering candidates, never a reason to override a decision on their own.
"""
from dataclasses import dataclass

from royale.spatial import tactics

CONTROL = {"zap", "the_log", "giant_snowball", "ice_spirit", "electro_spirit", "electro_wizard", "freeze", "tornado",
           "barbarian_barrel", "fisherman", "ice_wizard", "zappies", "lightning", "royal_delivery"}
BRIDGE = {"battle_ram", "bandit", "royal_ghost", "ram_rider", "royal_hogs", "elite_barbarians", "prince", "dark_prince"}
SIEGE = {"x_bow", "mortar"}


def _db():
    from royale.brain import cards_db
    return cards_db()


def name_of(card_id):
    """CRForge / game card id -> our card name, or None."""
    if not hasattr(name_of, "ids"):
        name_of.ids = {v.get("id"): k for k, v in _db().items() if v.get("id")}
    return name_of.ids.get(card_id)


@dataclass(frozen=True)
class Card:
    name: str
    cost: int
    kind: str
    roles: frozenset
    hits_air: bool
    hits_ground: bool
    air: bool
    buildings_only: bool
    hp: float
    dps: float
    range: float
    splash: float

    def can_hit(self, target):
        """Can this card damage a unit of card `target`? (spells: what they hit; buildings-only troops: buildings)"""
        t = tactics.facts(target)
        if not t.known:
            return False
        if self.buildings_only:
            return t.kind == "building"
        return self.hits_air if t.air else self.hits_ground

    @property
    def counter_attack(self):
        """How much of a push this card leaves after defending: its life per elixir (0 for spells and buildings)."""
        return 0.0 if self.kind != "troop" else round(self.hp / max(1, self.cost), 1)


def card(name):
    from royale.brain import card as raw, dps, roles
    key = tactics.norm(name)
    c = raw(key) or {}
    count = max(1, c.get("count") or 1)
    r = set(roles(key)) if c else set()
    if c.get("hits_air") and c.get("kind") != "spell":
        r.add("air_defense")
    if c.get("hits_ground") and c.get("damage") and c.get("kind") != "spell" and not c.get("buildings_only"):
        r.add("ground_defense")
    if key in CONTROL:
        r.add("control")
    if c.get("damage") and not (c.get("splash") or 0):
        r.add("single_target")
    if c.get("kind") == "troop" and "win" not in r and (c.get("range") or 0) >= 4:
        r.add("support")
    return Card(key, int(c.get("cost") or 0), c.get("kind") or "unknown", frozenset(r), bool(c.get("hits_air")),
                bool(c.get("hits_ground")), bool(c.get("air")), bool(c.get("buildings_only")),
                float(c.get("hp") or 0) * count, dps(c) if c else 0.0, float(c.get("range") or 0),
                float(c.get("splash") or 0))


@dataclass(frozen=True)
class DeckProfile:
    cards: tuple
    average_cost: float
    win_conditions: tuple
    archetype: str
    reserve: float           # elixir it keeps for defence when nothing threatens (beatdown less, cycle more)
    attack_at: float         # elixir at which it starts an attack of its own

    def has(self, role):
        return [c for c in self.cards if role in card(c).roles]


def profile(deck):
    names = tuple(tactics.norm(c) for c in deck)
    infos = [card(c) for c in names]
    avg = sum(c.cost for c in infos) / max(1, len(infos))
    wins = tuple(c.name for c in infos if "win" in c.roles and c.kind != "spell") or \
        tuple(c.name for c in infos if "win" in c.roles)
    if set(names) & SIEGE:
        kind = "siege"
    elif any("tank" in c.roles and "win" in c.roles for c in infos) and avg >= 3.8:
        kind = "beatdown"
    elif avg <= 3.1:
        kind = "cycle"
    elif len(set(names) & BRIDGE) >= 2:
        kind = "bridge_spam"
    else:
        kind = "control"
    reserve = {"beatdown": 2.0, "cycle": 3.0, "siege": 4.0, "bridge_spam": 2.5, "control": 3.5}[kind]
    attack = {"beatdown": 9.0, "cycle": 6.0, "siege": 7.0, "bridge_spam": 6.5, "control": 7.5}[kind]
    return DeckProfile(names, round(avg, 2), wins, kind, reserve, attack)


def answers(threat, hand, y=10):
    """Cards of the hand that can hit `threat`, best first: players' share answering it (pro.json), then reach."""
    from royale import pro
    shares = pro.answer(threat, y, "left", list(hand))
    able = [c for c in hand if card(c).can_hit(threat)]
    return sorted(able, key=lambda c: (-shares.get(c, 0.0), -card(c).dps))


def synergy(first, deck):
    """Cards of the deck players follow `first` with on the same lane (pro.json shares)."""
    from royale import pro
    return pro.follows(first, list(deck))
