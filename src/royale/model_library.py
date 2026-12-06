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
    live: str = ""                      # why it cannot play the game from this app ("" = it can)
    live_note: str = ""                 # what its playing is proven on
    sim: str = ""                       # why it cannot play in CRForge
    trained: tuple = field(default=())  # checkpoints trained here, newest first

    @property
    def has_weights(self):
        return self.weights is not None and self.weights.is_file()


def entries(checkpoints=()):
    from royale import firstlight_sim, model_manager as M
    from royale.simulation import SPECIALIST_DECKS
    trained = lambda key: tuple(c for c in checkpoints if c["model"] == key)
    known = {m.key: m for m in M.models()}
    out = []
    for key, sim, note in (("original", "", "lib_note_original"), ("cr-bot", "lib_sim_none", "lib_note_crbot"),
                           ("native", "lib_sim_none", "lib_note_native")):
        m = known[key]
        out.append(Entry("board" if key == "original" else key, m.name, m.architecture, m.checkpoint, m.cards,
                         "" if m.status == "ready" else "lib_missing", note, sim,
                         trained("board") if key == "original" else ()))
    for row in firstlight_sim.available():
        fish = row["key"] in firstlight_sim.ROYALEFISH_MODELS
        version = "FirstLight V4 / 16.635" if fish else known[row["key"]].architecture
        out.append(Entry(row["key"], row["name"], version, row["checkpoint"], M.HOG if row["hog_only"] else (),
                         "lib_live_fish" if fish else "lib_live_unseen", "", "lib_missing" if row["why"] else "",
                         trained(row["key"])))
    survey = firstlight_sim.ROYALEFISH.parent
    for key, name, path, deck in (
            ("zero", "FirstLight-Zero v1450", next(iter(sorted((survey / "FirstLight-Zero").rglob("*1450*.pt"))), None),
             "x-bow 3.0"),
            ("fish-furnace", "RoyaleFish Furnace Graveyard v862",
             firstlight_sim.ROYALEFISH / "models/C-furnace-graveyard-v862.pt", "furnace graveyard"),
            ("fish-minion-giant", "RoyaleFish Minion Giant 2.8 v342",
             firstlight_sim.ROYALEFISH / "models/H-minion-giant-28-v342.pt", "minion giant 2.8")):
        out.append(Entry(key, name, "", path, SPECIALIST_DECKS[deck], "lib_forms", "", "lib_forms"))
    return out
