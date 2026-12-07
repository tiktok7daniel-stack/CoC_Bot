"""What FirstLight's interface chose -> what CRForge plays: decks, card forms, tower troops and models.

FirstLight's interface names cards by the game's ids and models by the files of their weights. Nothing here guesses: a
card or a file that is not known is an error that says so.
"""
import functools
import hashlib
import json
import os
from pathlib import Path

from royale import simulation as S

HOME = Path.home() / ".CoC_Bot/royale_ai"
CHOSEN = HOME / "firstlight_decks.json"               # the two decks FirstLight's interface last handed over
BUILTIN = HOME / "firstlight_builtin.json"            # the decks FirstLight comes with, as its interface said them
INTERFACE = Path(os.environ.get("CLASH_FARMER_FIRSTLIGHT_UI", "C:/AI/ClashMaster-main"))
ENGLISH = Path(os.environ.get("CLASH_FARMER_FIRSTLIGHT_ENGLISH", "C:/AI/FirstLight-CR-Next/ui/visual-english"))
PYTHON = Path(os.environ.get("CLASH_FARMER_FIRSTLIGHT_PYTHON", "C:/FirstLight_CR-main/.venv/Scripts/python.exe"))
TOWERS = {159_000_000: "princess", 159_000_001: "cannon", 159_000_002: "duchess", 159_000_004: "chef"}


def interface_problem():
    """Why FirstLight's interface cannot be opened here, or ""."""
    for path in (INTERFACE / "native_runner/user_interface.py", ENGLISH / "bootstrap/launch_visual.py", PYTHON):
        if not path.is_file():
            return f"missing: {path}"
    return ""


def environment():
    """What FirstLight's interface is started with."""
    return ("FIRSTLIGHT_VISUAL_ORIGINAL", INTERFACE), ("FIRSTLIGHT_VISUAL_STAGE", ENGLISH)


def saved_decks_file():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "FirstLight_CR/custom_decks.json"


@functools.lru_cache(maxsize=1)
def _cards():
    from royale.brain import cards_db
    from royale.deck_catalog import EXTRA_CARD_IDS
    return {int(n): c for c, v in cards_db().items()
            if (n := v.get("id") or EXTRA_CARD_IDS.get(S._card_key(c)))}


def deck(ids, forms, tower=159_000_000):
    """FirstLight's deck -> ours (royale.simulation.deck_parts)."""
    unknown = [n for n in ids if int(n) not in _cards()]
    if unknown:
        raise ValueError(f"Clash Farmer does not know these cards: {unknown}")
    if int(tower) not in TOWERS:
        raise ValueError(f"Unknown tower troop: {tower}")
    out = [_cards()[int(n)] + {0: "", 1: ":evo", 2: ":hero"}[int(f)] for n, f in zip(ids, forms, strict=True)]
    return out + ([f"tower:{TOWERS[int(tower)]}"] if TOWERS[int(tower)] != "princess" else [])


def saved_decks():
    """{name: deck} the decks saved in FirstLight's interface that can be read here."""
    out = {}
    try:
        rows = json.loads(saved_decks_file().read_text(encoding="utf-8"))["decks"]
    except (OSError, ValueError, KeyError, TypeError):
        return out
    for row in rows:
        try:
            out[f"firstlight:{row['name']}"] = deck(row["deck"], row["forms"], row.get("tower_troop_id", 159_000_000))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def chosen_decks():
    try:
        rows = json.loads(CHOSEN.read_text(encoding="utf-8"))
        return {f"chosen:{n}": list(d) for n, d in zip(("blue", "red"), rows) if S.deck_parts(d)}
    except (OSError, ValueError, TypeError):
        return {}


def choose_decks(blue, red):
    """Keeps the two decks, so the simulation can be told to play them by name."""
    for cards in (blue, red):
        S.deck_parts(cards)
    CHOSEN.parent.mkdir(parents=True, exist_ok=True)
    temporary = CHOSEN.with_suffix(".tmp")
    temporary.write_text(json.dumps([list(blue), list(red)]), encoding="utf-8")
    os.replace(temporary, CHOSEN)
    return "chosen:blue", "chosen:red"


def keep_builtin(rows):
    HOME.mkdir(parents=True, exist_ok=True)
    temporary = BUILTIN.with_suffix(".tmp")
    temporary.write_text(json.dumps(rows), encoding="utf-8")
    os.replace(temporary, BUILTIN)


def builtin_decks():
    """{name: deck} the decks FirstLight comes with."""
    out = {}
    try:
        rows = json.loads(BUILTIN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return out
    for row in rows:
        try:
            out[f"builtin:{row['name']}"] = deck(row["deck"], row["forms"], row["tower"])
        except (ValueError, KeyError, TypeError):
            continue
    return out


def decks():
    """Every deck there is to play: Clash Farmer's own, FirstLight's, and those saved and last chosen in FirstLight."""
    return {**S.decks(), **builtin_decks(), **saved_decks(), **chosen_decks()}


def deck_title(name):
    kind, _, rest = name.partition(":")
    if kind in ("chosen", "firstlight", "builtin"):
        return f"FirstLight · {rest}"
    return S.DECK_NAMES.get(name, name)


def name_of(cards):
    """The name of a deck, by its cards, or ""."""
    same = [n for n, d in decks().items() if list(d) == list(cards)] or \
        [n for n, d in decks().items() if sorted(S.cards_of(d)) == sorted(S.cards_of(cards))]
    same = [n for n in same if not n.startswith("chosen:")]
    return deck_title(same[0]) if same else ""


def replays(limit=200):
    """The battles recorded here that CRForge can show, newest first."""
    from royale.sim_session import REPLAYS
    out = []
    for path in sorted(REPLAYS.glob("*.json"), reverse=True)[:limit]:
        own = REPLAYS / "crforge" / path.name
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            if own.is_file() and row["engine"] == "crforge":
                won, names = row["outcome"]["winner"], row["policies"]
                out.append({"path": str(own), "seed": row["seed"], "ticks": row["outcome"]["tick"],
                            "result": f"{names[0]} - {names[1]}: " + ("draw" if won is None else names[won]),
                            "created": row["created"]})
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            continue
    return out


def model_title(key, checkpoint=""):
    """What a side of a battle is called: the model's real name, its version and the file of its weights."""
    from royale import firstlight_sim, sim_train
    if key in ("human", "board", "random", "wait") and not checkpoint:
        return key
    row = next((r for r in firstlight_sim.available() if r["key"] == key), None)
    name = row["name"] if row else key
    if not checkpoint:
        return f"{name} · {Path(row['checkpoint']).name}" if row else name
    made = next((c for c in sim_train.checkpoints() if Path(c["path"]) == Path(checkpoint)), None)
    if made:
        return f"{made.get('title') or made['run']} · {made['name']} · {name}"
    return f"{name} · {Path(checkpoint).name}"


@functools.lru_cache(maxsize=64)
def _sha(path, _stamp):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def model(path):
    """The weights' file FirstLight's interface names -> (model, checkpoint or None for the released one)."""
    from royale import firstlight_sim
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"This model's file is not there: {path}")
    manifest = path.with_name("manifest.json")
    if manifest.is_file():
        row = json.loads(manifest.read_text(encoding="utf-8"))
        if row.get("schema") == "sim-checkpoint/1" and row.get("model") in firstlight_sim.RELEASED:
            return row["model"], str(path)
    sha = _sha(str(path), path.stat().st_mtime_ns)
    key = next((k for k, v in firstlight_sim.RELEASED.items() if v == sha), None)
    if key is None:
        raise ValueError(f"Clash Farmer does not know this model: {path.name}")
    return key, None


def checkpoints():
    """The weights FirstLight's interface lists: every model that plays in CRForge, and what was trained from them."""
    from royale import firstlight_sim, sim_train
    released = [str(r["checkpoint"]) for r in firstlight_sim.available() if not r["why"]]
    return released + [c["path"] for c in sim_train.checkpoints() if c["model"] in firstlight_sim.RELEASED]


def request(row):
    """A match asked for in FirstLight's interface -> {seat0, seat1, checkpoint0/1, deck0, deck1}.

    Its first side is the one at the top of its arena; the bottom one is CRForge's blue.
    """
    top, bottom = (deck(s["deck"], s["forms"], s["tower"]) for s in row["sides"])
    out = {"deck0": bottom, "deck1": top}
    for seat, path in ((0, row["models"][1]), (1, row["models"][0])):
        key, checkpoint = ("human", None) if path is None else model(path)
        out[f"seat{seat}"], out[f"checkpoint{seat}"] = key, checkpoint
    return out
