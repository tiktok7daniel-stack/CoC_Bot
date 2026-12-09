"""Every model this PC holds: its weights, its deck, and what it can really do (play the game, play and train in CRForge).

"live" and "sim" are reason keys: "" means yes. A model whose weights merely load is not called ready.
"""
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Entry:
    key: str
    name: str
    version: str
    weights: Path | None
    cards: tuple = ()                   # () = any deck it knows
    best: tuple = ()                    # (name, cards, battles, score): what it did best with in CRForge
    measured: str = ""                  # whose battles chose them ("" = its own)
    speciality: str = "lib_spec_any"
    live: str = ""                      # why it cannot play the game from this app ("" = it can)
    live_note: str = ""                 # what its playing is proven on
    sim: str = ""                       # why it cannot play in CRForge
    trained: tuple = field(default=())  # checkpoints trained here, newest first
    project: str = ""                   # whose it is, and under which licence

    @property
    def about(self):
        """The text that tells what it is and how it differs from its neighbours."""
        return f"lib_about_{self.key}"

    @property
    def has_weights(self):
        return self.weights is not None and self.weights.is_file()


FIRSTLIGHT, ROYALEFISH = "FirstLight CR · Apache-2.0", "RoyaleFish · Apache-2.0"
PROJECTS = {"board": "Clash Farmer", "cr-bot": "CR-Bot · CC BY-NC", "native": "clash-ai", "everlight": "Everlight",
            "zero": "FirstLight Zero · Apache-2.0", "fish-furnace": ROYALEFISH, "fish-minion-giant": ROYALEFISH,
            "royalefish-hog": ROYALEFISH, "royalefish-general": ROYALEFISH}


def measured(key):
    """(whose battles chose the decks, the decks): its own, or General's for a model that was not measured itself."""
    from royale.simulation import best_decks
    own = tuple(best_decks(key))
    if key == "board":
        return "board.onnx", own            # the network alone was measured, without the rules around it
    return ("", own) if own else ("FirstLight V4 General", tuple(best_decks("general")))


def entries(checkpoints=()):
    from royale import firstlight_sim, model_manager as M
    from royale.simulation import SPECIALIST_DECKS
    trained = lambda key: tuple(c for c in checkpoints if c["model"] == key)
    known = {m.key: m for m in M.models()}
    out = []
    for key, sim, note in (("original", "", "lib_note_original"), ("cr-bot", "lib_sim_none", "lib_note_crbot"),
                           ("native", "lib_sim_none", "lib_note_native")):
        m = known[key]
        by, best = measured("board") if key == "original" else ("", ())
        out.append(Entry("board" if key == "original" else key, m.name, m.architecture, m.checkpoint, m.cards,
                         project=PROJECTS["board" if key == "original" else key],
                         live="" if m.status == "ready" else "lib_missing", live_note=note, sim=sim,
                         best=best, measured=by, trained=trained("board") if key == "original" else (),
                         speciality={"original": "lib_spec_rules", "native": "lib_spec_native"}.get(key, "lib_spec_hog")))
    for row in firstlight_sim.available():
        fish = row["key"] in firstlight_sim.ROYALEFISH_MODELS
        by, best = ("", ()) if row["hog_only"] else measured(row["key"])
        version = "FirstLight V4 / 16.635" if fish else known[row["key"]].architecture
        out.append(Entry(row["key"], row["name"], version, row["checkpoint"], M.HOG if row["hog_only"] else (),
                         project=PROJECTS.get(row["key"], FIRSTLIGHT),
                         live="lib_live_fish" if fish else "lib_live_unseen", sim="lib_missing" if row["why"] else "",
                         trained=trained(row["key"]), best=best, measured=by,
                         speciality="lib_spec_hog" if row["hog_only"] else "lib_spec_any"))
    survey = firstlight_sim.ROYALEFISH.parent
    for key, name, path, deck in (
            ("zero", "FirstLight-Zero v1450", next(iter(sorted((survey / "FirstLight-Zero").rglob("*1450*.pt"))), None),
             "x-bow 3.0"),
            ("fish-furnace", "RoyaleFish Furnace Graveyard v862",
             firstlight_sim.ROYALEFISH / "models/C-furnace-graveyard-v862.pt", "furnace graveyard"),
            ("fish-minion-giant", "RoyaleFish Minion Giant 2.8 v342",
             firstlight_sim.ROYALEFISH / "models/H-minion-giant-28-v342.pt", "minion giant 2.8")):
        out.append(Entry(key, name, "", path, SPECIALIST_DECKS[deck], live="lib_forms", sim="lib_forms", project=PROJECTS[key],
                         speciality="lib_spec_deck"))
    return out


def chosen_versions(e):
    """{key: checkpoint} of a model trained here: each training's newest version, and its best where an older one proved
    better than the weights it started from."""
    from royale import sim_train
    out, runs = {}, {}
    for c in e.trained:
        runs.setdefault(c["run"], []).append(c)
    for run, rows in runs.items():
        out[f"{e.key}@{run}"] = rows[0]
        top = sim_train.best(rows)
        if top is not None and top is not rows[0] and sim_train.lead(top["evaluation"]) > 0.5:
            out[f"{e.key}@{run}#{top['iteration']}"] = top
    return out


def roster(checkpoints=()):
    """Every model of the list on the AI page, each once: those that play the game, those that play in CRForge with what
    was trained here from them, and those that cannot be used, with the reason."""
    from royale import model_manager as M, sim_train
    from royale.simulation import deck_parts
    known = {m.key: m for m in M.models()}
    live = [known.pop(k) for k in ("original", "native", "cr-bot")]
    playing, rest, trained = [], [], []
    for e in entries(checkpoints):
        if e.key in ("cr-bot", "native"):
            continue
        base = known.pop(e.key, None)
        if e.key != "board":
            cards = base.cards if base else e.cards
            row = M.Model(e.key, e.name, e.version or e.project, e.weights,
                          tuple(c.replace("-", "_") for c in cards), mode="inventory" if e.sim else "crforge",
                          reason=e.sim or e.live, plays=e.key)
            (rest if e.sim else playing).append(row)
        for key, c in ({} if e.sim else chosen_versions(e)).items():
            deck = tuple(c.get("deck") or ())
            try:
                deck_parts(deck)
            except ValueError:
                deck = ()
            newest = "#" not in key
            file = newest and sim_train.published(c["run"]) or c["path"]
            trained.append(M.Model(key, (c.get("title") or c["run"]) + ("" if newest else f" ★#{c['iteration']}"),
                                   f"{e.name} \u00b7 #{c['iteration']}", Path(file), deck, mode="crforge",
                                   reason="lib_live_unseen", plays=e.key, trained=str(file)))
    rest += [M.Model(m.key, m.name, m.architecture, m.checkpoint, mode="inventory", reason="lib_part_of_original")
             for m in known.values() if m.key.startswith("royale_")]
    return live + trained + playing + rest
