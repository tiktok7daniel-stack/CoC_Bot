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
    if made is None and (beside := Path(checkpoint).with_name("manifest.json")).is_file():
        made = {"run": Path(checkpoint).stem, "name": Path(checkpoint).name,
                **json.loads(beside.read_text(encoding="utf-8"))}
    if made:
        return f"{made.get('title') or made['run']} · {Path(made['name']).name} · {name}"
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


def trained():
    """[(run, checkpoint row, file)] the models trained here, newest first: the file with the model's own name."""
    from royale import sim_train
    out, seen = [], set()
    for c in sim_train.checkpoints():
        if c["run"] not in seen:
            seen.add(c["run"])
            out.append((c["run"], c, str(sim_train.published(c["run"]) or c["path"])))
    return out


def checkpoints():
    """The weights FirstLight's interface lists: every model that plays in CRForge, and what was trained from them."""
    from royale import firstlight_sim
    released = [str(r["checkpoint"]) for r in firstlight_sim.available() if not r["why"]]
    return released + [file for _, c, file in trained() if c["model"] in firstlight_sim.RELEASED]


def training_state(status="", select=None):
    """What FirstLight's Training page offers."""
    from royale import firstlight_sim, resources
    released = [(r["name"], str(r["checkpoint"])) for r in firstlight_sim.available() if not r["why"]]
    mine = [(c.get("title") or run, file) for run, c, file in trained() if c["model"] in firstlight_sim.RELEASED]
    runs = [(f"{c.get('title') or run} - round {c['iteration']}", run) for run, c, _ in trained() if c.get("goes_on")]
    return {"models": mine + released, "runs": runs, "battles": resources.battles(), "status": status, "select": select,
            "checkpoints": checkpoints()}


def training(row, setup):
    """A training asked for on FirstLight's Training page -> royale.sim_session's arguments. The decks go into `setup`."""
    from royale import resources, sim_train
    args = ["train", "--engine", "crforge", "--headless", "--mirror", "--speed", "0", "--evaluate-seeds", "5",
            "--battles", str(row.get("parallel") or resources.battles())]
    if row.get("minutes"):
        args += ["--minutes", str(row["minutes"])]
    else:
        args += ["--iterations", str(row["rounds"])]
    if row.get("resume"):
        return args + ["--run", row["resume"], "--resume"]
    run = sim_train.run_name(row["name"])
    if not run:
        raise ValueError("Give the new model a name in English letters and digits.")
    if (sim_train.HOME / run).exists() or (sim_train.MODELS / run).exists():
        raise ValueError(f"There is a model named {run} already. Choose another name, or continue its training.")
    mine, other = (deck(s["deck"], s["forms"], s["tower"]) for s in row["sides"])
    if row["learn"] == "right":
        mine, theirs = other, [mine]
    else:
        theirs = [deck(s["deck"], s["forms"], s["tower"]) for s in row["rival_decks"]] or [other]
    opponents = {}
    for n, cards in enumerate(theirs, 1):
        name = name_of(cards) or f"deck {n}"
        opponents[name if name not in opponents else f"{name} {n}"] = cards
    key, checkpoint = model(row["model"])
    args += ["--run", run, "--title", run, "--mode", "self" if row["learn"] == "both" else "frozen", "--policy", key]
    if checkpoint:
        args += ["--policy-checkpoint", checkpoint]
    rivals = [f"{k}|{c or ''}" for k, c in map(model, row["rivals"])]
    if rivals and row["learn"] != "both":
        args += ["--rivals", *rivals]
    setup.parent.mkdir(parents=True, exist_ok=True)
    setup.write_text(json.dumps({"deck": mine, "opponents": opponents}), encoding="utf-8")
    return args + ["--setup", str(setup)]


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
