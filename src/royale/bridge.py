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


def decks():
    """Every deck the simulation offers: Clash Farmer's own, then what FirstLight chose and saved."""
    return {**S.decks(), **chosen_decks(), **saved_decks()}


def deck_title(name):
    kind, _, rest = name.partition(":")
    if kind == "chosen":
        return f"FirstLight · {rest}"
    return f"FirstLight · {rest}" if kind == "firstlight" else S.DECK_NAMES.get(name, name)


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
