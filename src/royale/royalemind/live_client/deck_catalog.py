"""The decks LarryZero trained on, with copy-deck IDs from game data 16.635.8. Slots: 1 evolution slot,
2 hero slot. Read by the observer and by the app.

DECK_CATALOG follows training by itself: at each start it reads the newest
``data/decks/top-ranked-*.txt`` in the training repository (found beside play mode's pool file),
names each card by this app's game tables, and uses it when every deck parses. Otherwise it keeps
the bundled list below (BUNDLED, the 2026-11-14 list) and says why in CATALOG_SOURCE."""
import functools
import json
import re
from pathlib import Path

DEFAULT_DECK_ID = "deck-16"

# Cards and forms follow the Play-mode catalog order.
BUNDLED = {
    "deck-01": ("Hog Earthquake · Cannon",
        ("Firecracker", "Mighty Miner", "Cannon", "Hog Rider", "Earthquake", "Skeletons", "Electro Spirit", "Barbarian Barrel"),
        (26000064, 26000065, 27000000, 26000021, 28000014, 26000010, 26000084, 28000015), (1, 0, 1, 0, 0, 0, 0, 0)),
    "deck-02": ("Minion Giant · Lightning",
        ("Cannon", "Ice Wizard", "Bats", "Minion Giant", "Knight", "Lightning", "Skeletons", "Barbarian Barrel"),
        (27000000, 26000023, 26000049, 26000107, 26000000, 28000007, 26000010, 28000015), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-03": ("Goblin Barrel · Knight",
        ("Goblin Barrel", "Knight", "Skeleton Army", "Princess", "Dart Goblin", "Ice Spirit", "The Log", "Inferno Tower"),
        (28000004, 26000000, 26000012, 26000026, 26000040, 26000030, 28000011, 27000003), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-04": ("Furnace Graveyard",
        ("Furnace", "Ice Wizard", "Knight", "Graveyard", "Poison", "Goblin Hut", "Skeletons", "Barbarian Barrel"),
        (27000010, 26000023, 26000000, 28000010, 28000009, 27000001, 26000010, 28000015), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-05": ("Giant Graveyard",
        ("Witch", "Bowler", "Giant Snowball", "Graveyard", "Giant", "Guards", "Zappies", "Arrows"),
        (26000007, 26000034, 28000017, 28000010, 26000003, 26000025, 26000052, 28000001), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-06": ("Giant Skeleton Ram",
        ("Battle Ram", "Electro Wizard", "Lumberjack", "Giant Skeleton", "Bandit", "Furnace", "Arrows", "Heal Spirit"),
        (26000036, 26000042, 26000035, 26000020, 26000046, 27000010, 28000001, 28000016), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-07": ("Royal Hogs Earthquake",
        ("Royal Hogs", "Archer Queen", "Cannon", "Earthquake", "Skeletons", "Ice Spirit", "Royal Delivery", "The Log"),
        (26000059, 26000072, 27000000, 28000014, 26000010, 26000030, 28000018, 28000011), (1, 0, 1, 0, 0, 0, 0, 0)),
    "deck-08": ("LavaLoon",
        ("Baby Dragon", "Mega Minion", "Zap", "Lava Hound", "Balloon", "Barbarians", "Fireball", "Tombstone"),
        (26000015, 26000039, 28000008, 26000029, 26000006, 26000008, 28000000, 27000009), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-09": ("P.E.K.K.A Ram",
        ("Battle Ram", "Electro Wizard", "Royal Ghost", "P.E.K.K.A", "Fireball", "Bandit", "Furnace", "Zap"),
        (26000036, 26000042, 26000050, 26000004, 28000000, 26000046, 27000010, 28000008), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-10": ("X-Bow Tesla",
        ("Archers", "Knight", "Tesla", "X-Bow", "Fireball", "Skeletons", "Electro Spirit", "The Log"),
        (26000001, 26000000, 27000006, 27000008, 28000000, 26000010, 26000084, 28000011), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-11": ("Hog 2.6",
        ("Cannon", "Musketeer", "Skeletons", "Hog Rider", "Fireball", "Ice Golem", "Ice Spirit", "The Log"),
        (27000000, 26000014, 26000010, 26000021, 28000000, 26000038, 26000030, 28000011), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-12": ("Goblin Barrel · Valkyrie",
        ("Goblin Barrel", "Valkyrie", "Skeleton Army", "Wall Breakers", "Princess", "Dart Goblin", "Ice Spirit", "Cannon"),
        (28000004, 26000011, 26000012, 26000058, 26000026, 26000040, 26000030, 27000000), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-13": ("Mortar Skeleton Barrel",
        ("Skeleton Barrel", "Ice Wizard", "Mortar", "Cannon Cart", "Fireball", "Goblin Gang", "Rascals", "Barbarian Barrel"),
        (26000056, 26000023, 27000002, 26000054, 28000000, 26000041, 26000053, 28000015), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-14": ("Golem Elite Barbarians",
        ("Elite Barbarians", "Mini P.E.K.K.A", "Zap", "Golem", "Phoenix", "Night Witch", "Bomber", "Arrows"),
        (26000043, 26000018, 28000008, 26000009, 26000087, 26000048, 26000013, 28000001), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-15": ("Hog Earthquake · Tesla",
        ("Firecracker", "Mighty Miner", "Tesla", "Hog Rider", "Earthquake", "Skeletons", "Electro Spirit", "Barbarian Barrel"),
        (26000064, 26000065, 27000006, 26000021, 28000014, 26000010, 26000084, 28000015), (1, 0, 1, 0, 0, 0, 0, 0)),
    "deck-16": ("Minion Giant · Fireball",
        ("Cannon", "Ice Wizard", "Bats", "Minion Giant", "Knight", "Fireball", "Skeletons", "Barbarian Barrel"),
        (27000000, 26000023, 26000049, 26000107, 26000000, 28000000, 26000010, 28000015), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-17": ("Giant Sparky",
        ("Giant", "Mini P.E.K.K.A", "Wizard", "Sparky", "Vines", "Tornado", "Zap", "Heal Spirit"),
        (26000003, 26000018, 26000017, 26000033, 28000026, 28000012, 28000008, 28000016), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-18": ("Royal Giant Ghost",
        ("Royal Giant", "Barbarian Barrel", "Royal Ghost", "Hunter", "Fisherman", "Fireball", "Skeletons", "Electro Spirit"),
        (26000024, 28000015, 26000050, 26000044, 26000061, 28000000, 26000010, 26000084), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-19": ("Goblin Drill Poison",
        ("Goblin Drill", "Knight", "Giant Snowball", "Goblin Demolisher", "Poison", "Fire Spirit", "Skeletons", "Tesla"),
        (27000013, 26000000, 28000017, 26000095, 28000009, 26000031, 26000010, 27000006), (1, 2, 1, 0, 0, 0, 0, 0)),
    "deck-20": ("Golem Electro Dragon",
        ("Electro Dragon", "Berserker", "Elite Barbarians", "Golem", "Skeleton Dragons", "Tornado", "Barbarian Barrel", "Elixir Collector"),
        (26000063, 26000102, 26000043, 26000009, 26000080, 28000012, 28000015, 27000007), (1, 2, 1, 0, 0, 0, 0, 0)),
}

# Player-facing names whose table row is named differently (from the training repository's
# modern/decks.py ROW_NAMES); the rest match after dropping spaces and punctuation, or a trailing "s".
ROW_NAMES = {
    "bandit": "Assassin", "barbarianbarrel": "BarbLog", "cannoncart": "MovingCannon", "dartgoblin": "BlowdartGoblin",
    "elitebarbarians": "AngryBarbarians", "firespirit": "FireSpirits", "furnace": "FirespiritHut",
    "giantsnowball": "Snowball", "guards": "SkeletonWarriors", "healspirit": "Heal", "icegolem": "IceGolemite",
    "icespirit": "IceSpirits", "lumberjack": "RageBarbarian", "nightwitch": "DarkWitch", "royalghost": "Ghost",
    "skeletonbarrel": "SkeletonBalloon", "sparky": "ZapMachine", "zappies": "MiniSparkys", "thelog": "Log",
    "xbow": "Xbow", "pekka": "Pekka", "minipekka": "MiniPekka", "wallbreakers": "Wallbreakers",
    "magicarcher": "EliteArcher", "runegiant": "GiantBuffer", "voidspell": "DarkMagic", "void": "DarkMagic",
    "executioner": "AxeMan", "flyingmachine": "DartBarrell", "motherwitch": "WitchMother",
    "spiritempress": "MergeMaiden", "elixircollector": "Elixir Collector",
}
WIN_CONDITIONS = ("HogRider", "Giant", "Graveyard", "Xbow", "GoblinBarrel", "LavaHound", "Balloon", "RoyalHogs",
                  "Golem", "Miner", "Mortar", "RamRider", "ElixirGolem", "GoblinGiant", "RoyalGiant", "ThreeMusketeers",
                  "MinionGiant", "GoblinDrill", "ElectroGiant", "SkeletonBalloon", "Wallbreakers", "BattleRam",
                  "GiantSkeleton", "Pekka", "MegaKnight", "ZapMachine", "Goblinstein", "MightyMiner")


def _key(name):
    return re.sub(r"[^a-z]", "", name.lower())


# The cards with a Hero form in the live game (the official API's card list, 2026-12-03: 18 cards). Game data
# 16.635.8 marks 112 cards "hero", most of them unreleased, so the live list decides.
HERO_CARDS = ("Knight", "Goblins", "Giant", "Balloon", "Valkyrie", "Musketeer", "Wizard", "Mini P.E.K.K.A", "Ice Wizard",
              "Dark Prince", "Bowler", "Ice Golem", "Mega Minion", "Electro Wizard", "Magic Archer", "Berserker",
              "Tombstone", "Barbarian Barrel")
_HERO_KEYS = frozenset(_key(n) for n in HERO_CARDS)


def has_hero(row):
    """Whether the game data card ``row`` (its internal name, e.g. "MiniPekka") has a Hero form in the live game."""
    return _key(player_name(row)) in _HERO_KEYS


@functools.lru_cache(maxsize=1)
def _cards():
    """The 16.635.8 card table plus the cards Season 90 added (Barbarian King, from the bundled 16.635.8-s90-bk
    overlay), and name -> id, read once (match_deck runs on every snapshot). Do not mutate.

    Only new ids are added: every 16.635.8 card keeps its row. The live reader still checks a deck against the
    active model's own tables (memory_policy.parse_snapshot), so a Season 90 card plays only with a model trained
    on them; the deck builder and the deck links know it either way."""
    from .data_files import data_path
    cards = json.loads(Path(data_path("cards-16.635.8.json")).read_text(encoding="utf-8"))["cards"]
    try:
        from .schema_tables import S90_BK_SCHEMA, overlay
        added = {k: v for k, v in (overlay(S90_BK_SCHEMA) or {}).get("cards", {}).items() if k not in cards}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        added = {}   # a missing or corrupt overlay leaves the 16.635.8 cards (the live reader fails closed on it anyway)
    cards = {**cards, **added}
    ids = {}
    for cid in sorted(cards, key=int):
        ids.setdefault(cards[cid]["name"], int(cid))
    return cards, ids


def form_key(ids, slots):
    """A deck as the game reader sees it: each card with its form (0 base, 1 Evo, 2 Hero). The reader reads each
    card's slot word, so two decks with the same eight cards but other Evo/Hero slots are told apart. A card in an
    Evo slot with no evolution plays as base."""
    cards, _ = _cards()
    return frozenset((int(i), 2 if s == 2 else int(s == 1 and cards.get(str(i), {}).get("evo_need", 0) > 0))
                     for i, s in zip(ids, slots))


def playability(ids, slots):
    """Why the live client cannot play these eight cards with these Evo/Hero slots, or None when it can.

    The game reader (memory_policy.parse_snapshot) allows up to two cards out of the card cycle while Champions or
    Hero-slot units live: up to two Heroes, or one Champion and one Hero.
    One rule for the sweep's decks, pasted decks, saved decks and the deck seen in a battle (J-105, Astra P1 b)."""
    cards, _ = _cards()
    known = [(cards[str(i)], s) for i, s in zip(ids, slots) if str(i) in cards]
    name = lambda c: player_name(c["name"])
    heroes = [name(c) for c, s in known if s == 2]
    champions = [name(c) for c, s in known if c["rarity"] == "Champion"]
    problems = []
    if sum(s in (1, 2) for s in slots) > 3:
        problems.append("more than three active Evo/Hero slots")
    if sum(1 for s in slots if s == 1) > 2:
        problems.append("more than two Evo slots")
    # The battle check stays with game data (lenient); the live HERO_CARDS list only shapes the deck builder.
    problems += [f"{name(c)} has no Hero form in game data 16.635.8" for c, s in known if s == 2 and not c.get("hero")]
    if len(heroes) > 2:
        problems.append(f"more than two Hero cards ({', '.join(heroes)})")
    if len(champions) > 1:
        problems.append(f"two Champions ({', '.join(champions)})")
    if len(heroes) + len(champions) > 2 and len(heroes) <= 2 and len(champions) <= 1:
        problems.append(f"a Champion ({', '.join(champions)}) and two Hero cards ({', '.join(heroes)}): at most two Hero/Champion cards can leave the cycle at once")
    return "; ".join(problems) or None


def game_order(shown, ids, slots):
    """The eight cards in the game's deck layout, for a copy-deck link: positions 1 and 3 hold the Evo cards and
    position 2 the Hero. Position 3 is Wild and can instead hold a second Hero. A missing Evo or Hero takes a card without that form, so
    the link gives no card a form the deck does not have. Returns (shown, ids, slots), or None when no such card is
    left (then the slots have to be set by hand in the game)."""
    cards, _ = _cards()
    evo = [i for i in range(8) if slots[i] == 1]
    hero = [i for i in range(8) if slots[i] == 2]
    rest = [i for i in range(8) if slots[i] == 0]

    def filler(ok):
        pick = next((i for i in rest if ok(cards[str(ids[i])])), None)
        if pick is not None:
            rest.remove(pick)
        return pick
    first = evo[0] if evo else filler(lambda c: c["evo_need"] <= 0)
    second = hero[0] if hero else filler(lambda c: not c.get("hero"))
    third = hero[1] if len(hero) == 2 else evo[1] if len(evo) > 1 else filler(lambda c: c["evo_need"] <= 0)
    if None in (first, second, third) or len(evo) > 2 or len(hero) > 2 or len(hero) + len(evo) > 3:
        return None
    order = [first, second, third] + rest
    return tuple(shown[i] for i in order), tuple(ids[i] for i in order), tuple(slots[i] for i in order)


def parse(lines):
    """Training's deck lines (``Card*`` evolution slot, ``^Card`` hero slot) as catalog entries."""
    cards, ids = _cards()
    by_key = {_key(n): n for n in ids}
    bundled = {(tuple(c), tuple(sl)): name for name, c, _, sl in BUNDLED.values()}
    catalog = {}
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = [x.strip() for x in line.split(",") if x.strip()]
        if len(parts) != 8:
            raise ValueError(f"a deck has 8 cards, not {len(parts)}: {line!r}")
        shown, rows, slots = [], [], []
        for part in parts:
            slot = 1 if part.endswith("*") else 0
            part = part.rstrip("*").strip()
            if part.startswith("^"):
                slot = slot or 2
                part = part[1:].strip()
            key = _key(part)
            row = ROW_NAMES.get(key) or by_key.get(key) or by_key.get(key.rstrip("s"))
            if row not in ids:
                raise ValueError(f"{part!r} is not a card of game data 16.635.8")
            shown.append(part); rows.append(row); slots.append(slot)
        if len(set(rows)) != 8:
            raise ValueError(f"a deck lists 8 different cards: {line!r}")
        name = bundled.get((tuple(shown), tuple(slots)))
        if name is None:
            win = next((shown[i] for i, r in enumerate(rows) if r in WIN_CONDITIONS), shown[0])
            spell = next((shown[i] for i, r in enumerate(rows) if cards[str(ids[r])]["kind"] == "spell" and shown[i] != win), None)
            name = f"{win} · {spell}" if spell else f"{win} · {shown[1] if shown[0] == win else shown[0]}"
        catalog[f"deck-{len(catalog) + 1:02d}"] = (name, tuple(shown), tuple(ids[r] for r in rows), tuple(slots))
    if not catalog:
        raise ValueError("no decks in the list")
    return catalog


def training_file():
    """The newest top-ranked deck list in the training repository, or None."""
    from .model_source import pool_path
    pool = pool_path()
    for root in (pool.parent.parent.parent, Path.home() / "Projects/clash-royale-rl"):
        files = sorted((root / "data" / "decks").glob("top-ranked-*.txt"))
        if files:
            return files[-1]
    return None


def load():
    try:
        path = training_file()
        if path is None:
            return dict(BUNDLED), "bundled decks (training's deck list not found on this PC)"
        catalog = parse(path.read_text(encoding="utf-8").splitlines())
        return catalog, f"training's {path.name}"
    except Exception as error:
        return dict(BUNDLED), f"bundled decks (training's list could not be used: {error})"


# Names the game shows that differ from the data's row names (the reverse of ROW_NAMES, spelled as players spell them).
PLAYER_NAMES = {
    "Archer": "Archers",
    "Assassin": "Bandit", "AxeMan": "Executioner", "BarbLog": "Barbarian Barrel", "BlowdartGoblin": "Dart Goblin",
    "DartBarrell": "Flying Machine", "AngryBarbarians": "Elite Barbarians", "DarkMagic": "Void", "DarkWitch": "Night Witch",
    "EliteArcher": "Magic Archer", "FireSpirits": "Fire Spirit", "FirespiritHut": "Furnace", "Ghost": "Royal Ghost",
    "GiantBuffer": "Rune Giant", "Heal": "Heal Spirit", "IceGolemite": "Ice Golem", "IceSpirits": "Ice Spirit", "Log": "The Log",
    "MergeMaiden": "Spirit Empress", "MiniSparkys": "Zappies", "MovingCannon": "Cannon Cart", "Pekka": "P.E.K.K.A",
    "MiniPekka": "Mini P.E.K.K.A", "RageBarbarian": "Lumberjack", "SkeletonBalloon": "Skeleton Barrel",
    "SkeletonWarriors": "Guards", "Snowball": "Giant Snowball", "WitchMother": "Mother Witch", "Xbow": "X-Bow",
    "ZapMachine": "Sparky", "Wallbreakers": "Wall Breakers", "ThreeMusketeers": "Three Musketeers",
}
NOT_A_DECK_CARD = ("WarmSpell", "PrinceBuff", "GoblinCurse", "GoblinPartyRocket")
# In the 16.635.8 game data but never released: no card in the game's live card list, so no picture and no copy-deck
# link can hold one. The deck builder leaves them out (test_custom_deck checks every listed card has a picture).
NOT_RELEASED = ("BarbarianLauncher", "GoblinPartyHut", "GoblinRocketSilo", "TriWizards")


def card_choices():
    """Every card a deck can hold, as the game names it: [{id, name, cost, kind, evo, hero, champion}], sorted by name."""
    cards, _ = _cards()
    seen, choices = set(), []
    for cid in sorted(cards, key=int):
        card = cards[cid]
        row = card["name"]
        if "_" in row or row.startswith(("Super", "Global")) or row in NOT_A_DECK_CARD or row in NOT_RELEASED:
            continue
        name = PLAYER_NAMES.get(row) or re.sub(r"([a-z])([A-Z])", lambda m: m.group(1) + " " + m.group(2), row)
        if name in seen:
            continue
        seen.add(name)
        choices.append(dict(id=int(cid), name=name, cost=card["cost"], kind=card["kind"], evo=card["evo_need"] > 0, hero=has_hero(row),
                            champion=card.get("rarity") == "Champion"))
    return sorted(choices, key=lambda c: c["name"].lower())


# -- the owner's own decks ------------------------------------------------------------------------
# Any eight cards of the game data. The network knows every card, so it plays a deck it was never trained on, only
# less well than the decks above. They live in runtime/custom-decks.json so the session process sees them too.
MAX_CUSTOM = 10


def _custom_path():
    from .install_config import ROOT
    return ROOT / "runtime" / "custom-decks.json"


def parse_custom(text):
    """One deck from a pasted Clash Royale copy-deck link (eight card ids), or from card names in training's
    format (``Card*`` evolution slot, ``^Card`` hero slot). Returns a catalog entry; raises ValueError."""
    if not (text or "").strip():
        raise ValueError("Paste a deck link or type eight cards, a deck has 8 cards.")
    cards, ids = _cards()
    numbers = [int(n) for n in re.findall(r"\d{8}", text or "")]
    if len(numbers) >= 8:
        numbers = numbers[:8]
        unknown = [n for n in numbers if str(n) not in cards]
        if unknown:
            raise ValueError(f"card id {unknown[0]} is not a card of game data 16.635.8")
        if len(set(numbers)) != 8:
            raise ValueError("a deck has eight different cards")
        line = ", ".join(cards[str(n)]["name"] for n in numbers)
    else:
        line = ",".join(part for part in (text or "").replace(chr(10), ",").replace(chr(13), ",").split(",") if part.strip())
    entry = parse([line])["deck-01"]
    problem = playability(entry[2], entry[3])
    if problem:
        raise ValueError(f"LarryZero cannot play this deck: {problem}.")
    return ("My deck · " + entry[0],) + entry[1:]


def load_custom():
    try:
        records = json.loads(_custom_path().read_text(encoding="utf-8"))
        # Keep saved positions and names even when a later catalog adds the same setup
        # or changes a rule. A legacy preset remains editable; Play validates it at launch.
        return {f"custom-{i + 1}": (r["name"], tuple(r["cards"]), tuple(r["ids"]), tuple(r["slots"]))
                for i, r in enumerate(records[:MAX_CUSTOM])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def add_custom(text):
    """Save one more deck of the owner's and return its catalog key. A deck already in the list (the same eight
    cards and Evo/Hero slots, form_key) is not added twice: its key comes back. A copy-deck link carries no slots, so
    an ID-only link whose eight cards are already in the list returns that deck (its slots kept). The same cards
    pasted by name with other Evo/Hero slots update the owner's deck in place when exactly one of the owner's decks
    holds them; otherwise (none, only a trained deck, or several of the owner's) they are a deck of their own."""
    entry = parse_custom(text)
    id_only = len(re.findall(r"\d{8}", text or "")) >= 8
    mine = form_key(entry[2], entry[3])
    for key, row in DECK_CATALOG.items():
        if form_key(row[2], row[3]) == mine:
            return key
    same = [key for key, row in DECK_CATALOG.items() if set(row[2]) == set(entry[2])]
    if id_only and same:
        return same[0]
    own_same = [key for key in same if key.startswith("custom-")]
    if len(own_same) == 1:
        key = own_same[0]
    else:
        custom = [key for key in DECK_CATALOG if key.startswith("custom-")]
        if len(custom) >= MAX_CUSTOM:
            raise ValueError(f"You already have {MAX_CUSTOM} decks of your own, the most you can keep. Delete one under My presets on the Decks page, then try again.")
        key = f"custom-{len(custom) + 1}"
    updated = {**DECK_CATALOG, key: entry}
    records = [dict(name=updated[k][0], cards=list(updated[k][1]), ids=list(updated[k][2]), slots=list(updated[k][3]))
               for k in updated if k.startswith("custom-")]
    path = _custom_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(records, indent=1), encoding="utf-8")
        temporary.replace(path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    DECK_CATALOG[key] = entry
    return key


MAX_CUSTOM_NAME = 40


def save_custom(text, name=None, key=None):
    """The deck builder's save: a new deck of the owner's (``key`` None), or one of them edited or renamed in place
    (``key`` = its custom key, which stays the same). ``name`` is the preset's name; empty keeps the old one (or
    the generated one for a new deck). Returns the key; raises ValueError with a message for the owner."""
    entry = parse_custom(text)
    if key is not None and (key not in DECK_CATALOG or not key.startswith("custom-")):
        raise ValueError("That is not one of your own decks.")
    clean = re.sub(r"\s+", " ", name or "").strip()[:MAX_CUSTOM_NAME]
    if clean:
        entry = (clean,) + entry[1:]
    elif key is not None:
        entry = (DECK_CATALOG[key][0],) + entry[1:]
    # The game reader tells decks apart by their eight cards and which of them sit in the Evo/Hero slots, so the same
    # cards with other Evo/Hero slots are a deck of their own; the same cards and slots are in the list once.
    mine = form_key(entry[2], entry[3])
    for other, row in DECK_CATALOG.items():
        if other != key and form_key(row[2], row[3]) == mine:
            if other.startswith("custom-"):
                raise ValueError(f"You already saved these 8 cards and Evo/Hero slots as “{row[0]}”.")
            raise ValueError(f"These are the same 8 cards and Evo/Hero slots as LarryZero's deck “{row[0]}”. Pick "
                             "that deck, or change a card or a slot to make your own.")
    if key is None:
        custom = [k for k in DECK_CATALOG if k.startswith("custom-")]
        if len(custom) >= MAX_CUSTOM:
            raise ValueError(f"You already have {MAX_CUSTOM} decks of your own, the most you can keep. Delete one under My presets on the Decks page, then try again.")
        key = f"custom-{len(custom) + 1}"
    updated = {**DECK_CATALOG, key: entry}
    _write_custom([updated[k] for k in updated if k.startswith("custom-")])
    DECK_CATALOG[key] = entry
    return key


def _write_custom(rows):
    records = [dict(name=r[0], cards=list(r[1]), ids=list(r[2]), slots=list(r[3])) for r in rows]
    path = _custom_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    try:
        temporary.write_text(json.dumps(records, indent=1), encoding="utf-8")
        temporary.replace(path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def remove_custom(key):
    if key not in DECK_CATALOG or not key.startswith("custom-"):
        raise ValueError("That is not one of your own decks.")
    kept = [DECK_CATALOG[k] for k in DECK_CATALOG if k.startswith("custom-") and k != key]
    for k in [k for k in DECK_CATALOG if k.startswith("custom-")]:
        del DECK_CATALOG[k]
    for index, row in enumerate(kept, 1):
        DECK_CATALOG[f"custom-{index}"] = row
    records = [dict(name=r[0], cards=list(r[1]), ids=list(r[2]), slots=list(r[3])) for r in kept]
    _custom_path().write_text(json.dumps(records, indent=1), encoding="utf-8")


# Simulator rankings use exact card/form combinations so two Evo/Hero builds can rank separately.


def player_name(row):
    return PLAYER_NAMES.get(row) or re.sub(r"([a-z])([A-Z])", lambda m: m.group(1) + " " + m.group(2), row)


def _ability_note(rows, slots, ids):
    from .abilities import CHAMPIONS   # imports game_build only; memory_policy would read a half-built catalog
    cards, _ = _cards()
    specials = []
    uncalibrated = []
    for row, slot, cid in zip(rows, slots, ids):
        if slot == 2:
            entity, form = HERO_ENTITY.get(row, row + "Hero"), "Hero " + player_name(row)
        elif cards[str(cid)]["rarity"] == "Champion":
            entity, form = HERO_ENTITY.get(row, row), player_name(row)
        else:
            continue
        specials.append(form)
        if entity not in CHAMPIONS:
            uncalibrated.append(form)
    parts = []
    if uncalibrated:
        joined = " or ".join(uncalibrated) if len(uncalibrated) <= 2 else ", ".join(uncalibrated)
        parts.append(f"The live client does not read the {joined} ability, so LarryZero never activates it in this deck.")
    if len(specials) > 1:
        parts.append("With two Hero/Champion cards on the field, LarryZero reads both abilities and activates only the primary ability button (slot 1).")
    return " ".join(parts) or None


HERO_ENTITY = {
    "Goblinstein": "goblinstein_doctor",
    "Goblins": "GoblinHero_Flag_Building",
    "Tombstone": "TombstoneHero_Monster_Passive",
    "BarbLog": "BarbLogBarbarianHero",
}


def merge_showcase(catalog):
    """Adds the playable showcase decks to catalog and returns all entries in rank order:
    [{rank, key (None when not playable), name, cards, ids, slots, trained_slots, archetype, sweep, stage1, playable,
    reason, notes}]. cards/ids/slots are the deck as the sweep played it (the setup its score belongs to), in the
    game's layout: the setup the showcase requires in the battle. trained_slots is set when the catalog entry for the
    same eight cards (a trained deck) uses other Evo/Hero slots, in the entry's own order."""
    from .data_files import data_path
    try:
        rows = json.loads(Path(data_path("showcase-decks.json")).read_text(encoding="utf-8"))["decks"]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    cards, _ = _cards()
    by_form = {form_key(v[2], v[3]): k for k, v in catalog.items()}
    names = {v[0] for v in catalog.values()}
    names.update(d["catalogName"] for d in rows if d.get("catalogName"))
    entries = []
    for d in rows:
        ids, slots = tuple(int(i) for i in d["ids"]), tuple(int(s) for s in d["slots"])
        shown = tuple(player_name(r) for r in d["rows"])
        reason = d.get("reason")
        if d.get("playable") and (len(ids) != 8 or len(set(ids)) != 8 or any(str(i) not in cards for i in ids)):
            reason = "the cards do not match this app's game data"
        elif d.get("playable") and playability(ids, slots):
            reason = playability(ids, slots)
        key = None
        if d.get("playable") and reason is None:
            key = by_form.get(form_key(ids,slots))
            if key is None:
                win = player_name(d["winCondition"])
                spells = [(cards[str(cid)]["cost"], -i) for i, cid in enumerate(ids) if cards[str(cid)]["kind"] == "spell" and shown[i] != win]
                spell = shown[-max(spells)[1]] if spells else None   # the dearest spell names the deck best
                name = f"{win} · {spell or next(c for c in shown if c != win)}"
                hero = next((shown[i] for i, s in enumerate(slots) if s == 2), None)
                if name in names and hero:
                    name += f" · Hero {hero}"
                if name in names:
                    name += f" #{d['rank']}"
                key = d["catalogKey"]
                name = d.get("catalogName") or name
                # Preserve the stored order used for saved-deck fingerprints. The copy link
                # and Showcase layout are computed separately from this catalog identity.
                layout = game_order(shown, ids, slots) if slots.count(2) < 2 else None
                catalog[key] = (name,) + (layout or (shown, ids, slots))
                by_form[form_key(ids,slots)] = key
                names.add(name)
        entry = catalog.get(key)
        notes = list(d.get("notes") or [])
        variant, trained = (shown, ids, slots), None
        if entry and dict(zip(entry[2], entry[3])) == dict(zip(ids, slots)):
            variant = (game_order(*entry[1:]) or entry[1:]) if slots.count(2) == 2 else entry[1:]
        elif entry:
            spelled = dict(zip(entry[2], entry[1]))
            named = tuple(spelled[i] for i in ids)
            variant = game_order(named, ids, slots) or (named, ids, slots)
            trained = list(entry[3])
            form = lambda s: "Evo" if s == 1 else "Hero" if s == 2 else "normal"
            swept = dict(zip(ids, slots))
            changed = [(c, s) for c, s in zip(entry[2], entry[3]) if swept[c] != s]
            theirs = ", ".join(f"{spelled[c]} {form(swept[c])}" for c, _ in changed)
            mine = ", ".join(f"{spelled[c]} {form(s)}" for c, s in changed)
            notes.append(f"The sweep score is for the setup shown here ({theirs}). LarryZero's trained version of these "
                         f"cards ({mine}) was not in the sweep. The showcase counts a battle only with the sweep's setup; "
                         "One deck plays either.")
        if key and game_order(*variant) is None:
            notes.append("The deck link cannot place this deck's Evo and Hero slots: set them by hand in the game.")
        entries.append(dict(
            rank=int(d["rank"]), key=key, name=entry[0] if entry else f"{player_name(d['winCondition'])} deck #{d['rank']}",
            cards=list(variant[0]), ids=list(variant[1]), slots=list(variant[2]), trained_slots=trained,
            identity=",".join(sorted(f"{i}:{k}" for i, k in zip(ids, slots))),   # the deck as the sweep played it: stable when ranks or keys change
            archetype=d.get("archetype"), sweep=d.get("sweep"), stage1=d.get("stage1"), playable=key is not None,
            reason=None if key else reason, notes=notes,
            ability_note=_ability_note([cards[str(c)]["name"] for c in variant[1]], variant[2], variant[1]) if key else None))
    return entries


DECK_CATALOG, CATALOG_SOURCE = load()
SHOWCASE = merge_showcase(DECK_CATALOG)
DECK_CATALOG.update(load_custom())


def masked_cards(ids):
    """Player names of the cards here the live policy never plays: memory_policy keeps their slot closed (the Mirror
    repeats the own last play and the Spirit Empress is picked by elixir; the live port tracks neither)."""
    from . import crforge_mask   # lazily: it reads the crforge tables
    from .schema_tables import S90_BK_SCHEMA
    cards, _ = _cards()
    out = []
    for cid in ids:
        row = cards.get(str(cid), {}).get("name")
        try:
            entry = crforge_mask.card_entry(row) if row else {}
        except KeyError:   # a Season 90 card (Barbarian King) is only in the s90-bk tables
            entry = crforge_mask.card_entry(row, schema=S90_BK_SCHEMA)
        if entry.get("mirror") or entry.get("variant"):
            out.append(player_name(row))
    return out
if DEFAULT_DECK_ID not in DECK_CATALOG:
    DEFAULT_DECK_ID = next(iter(DECK_CATALOG))
