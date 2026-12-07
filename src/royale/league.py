"""Who a model in training plays against, chosen by itself.

The rivals are the models here and the older versions of the one that learns; each rival takes any of the decks here it
can play. One that still beats the model comes up more often (prioritised fictitious self-play, as in AlphaStar's league),
and none is ever left out. The held rival and the held decks never take part: what is measured on them was not learned.
"""
from royale import simulation as S

HELD_MODELS = ("il", "active-il")
# siege, air, beatdown, cycle, control: one of each kind
HELD_DECKS = ("x-bow 3.0", "lavaloon", "giant_double_dragon", "wall_breakers_cycle", "graveyard_control")
SHARE, EVERY, VERSIONS = 0.06, 5, 4           # the least weight; an older version every so many rounds; how many


def held_model(base):
    return next(m for m in HELD_MODELS if m != base)


def decks():
    """(the decks to train against, the held ones): every deck here that CRForge plays, each once."""
    from royale import bridge
    train, held, seen = {}, {}, set()
    for name, cards in bridge.decks().items():
        if name.startswith(("chosen:", "firstlight:")):   # the user's own: they come and go
            continue
        try:
            same = tuple(sorted(S.cards_of(cards)))
            S.CRForgeBattle.deck(cards)
        except (ValueError, KeyError):
            continue
        if (same, name in HELD_DECKS) not in seen:
            seen.add((same, name in HELD_DECKS))
            (held if name in HELD_DECKS else train)[name] = list(cards)
    return train, held


def rivals(base):
    """The models to train against, as royale.sim_session names them. The one that learns starts as `base`."""
    from royale import firstlight_sim
    held = held_model(base)
    return [f"{r['key']}|" for r in firstlight_sim.available() if not r["why"] and r["key"] != held]


class League:
    def __init__(self, members, opponents, record=None):
        self.members, self.decks = list(members), dict(opponents)
        record = record or {}
        self.record = {kind: {k: list(v) for k, v in (record.get(kind) or {}).items()} for kind in ("rivals", "decks")}
        self.fits = {}
        for m in self.members:
            self.check(m)

    def check(self, member):
        """The decks this rival can play."""
        out = []
        for name, cards in self.decks.items():
            try:
                if hasattr(member, "check_deck"):
                    member.check_deck(cards)
            except ValueError:
                continue
            out.append(name)
        self.fits[member.name] = out
        return out

    def add(self, member):
        if self.check(member) and all(m.name != member.name for m in self.members):
            self.members.append(member)

    @staticmethod
    def rate(row):
        won, lost, drawn = row or (0, 0, 0)
        return (won + drawn / 2 + 1) / (won + lost + drawn + 2)

    def weight(self, kind, name):
        return max(SHARE, (1 - self.rate(self.record[kind].get(name))) ** 2)

    def rival(self, rng, small=lambda m: True):
        """small: which of them take little memory; only those are asked for while there are any."""
        able = [m for m in self.members if self.fits[m.name]]
        able = [m for m in able if small(m)] or able
        return rng.choices(able, [self.weight("rivals", m.name) for m in able])[0]

    def deck(self, rng, member):
        names = self.fits[member.name]
        name = rng.choices(names, [self.weight("decks", n) for n in names])[0]
        return name, self.decks[name]

    def played(self, by):
        """by: {"rival|deck": {"wins", "losses", "draws"}}"""
        for key, won in by.items():
            for kind, name in zip(("rivals", "decks"), key.split("|", 1)):
                row = self.record[kind].setdefault(name, [0, 0, 0])
                for n, k in enumerate(("wins", "losses", "draws")):
                    row[n] += won[k]
