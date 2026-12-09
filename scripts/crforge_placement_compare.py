"""Which source's tile did best in CRForge? Reads crforge_placement_eval.py's output.

  python scripts/crforge_placement_compare.py RESULTS.json

Per case: every labelled tile's tower life lost (model = the model's habitual tile, atlas = royale.sim's best,
players = pro.json's commonest). A source wins a case when its tile lost less than the model's, ties when equal.
Cases where every tile and doing nothing lose the same are counted apart: there the tile does not matter.
"""
import json
import sys
from collections import Counter
from pathlib import Path


def main(path):
    results = [r for r in json.loads(Path(path).read_text(encoding="utf-8")) if "tiles" in r]
    tally = {"atlas": Counter(), "players": Counter()}
    irrelevant, refused, best_source = 0, Counter(), Counter()
    for r in results:
        tiles = {k: v for k, v in r["tiles"].items() if k != "none"}
        for k, v in tiles.items():
            if not v.get("n"):
                refused[v.get("label") or "?"] += 1
        measured = {k: v["tower_life_lost"] for k, v in tiles.items() if v.get("n")}
        none = r["tiles"].get("none", {}).get("tower_life_lost")
        if measured and len(set(measured.values())) == 1 and next(iter(measured.values())) == none:
            irrelevant += 1
            continue
        model = next((measured[k] for k, v in tiles.items() if v.get("label") == "model" and k in measured), None)
        if model is None:
            continue
        low = min(measured.values())
        for k, lost in measured.items():
            if lost == low:
                best_source[tiles[k]["label"]] += 1
        for source in tally:
            for k, v in tiles.items():
                if v.get("label") == source and k in measured:
                    tally[source]["better" if measured[k] < model else "equal" if measured[k] == model
                                  else "worse"] += 1
    print(json.dumps({"cases": len(results), "tile_irrelevant": irrelevant, "refused_tiles": dict(refused),
                      "vs_model_tile": {k: dict(v) for k, v in tally.items()},
                      "holds_lowest_loss": dict(best_source)}, indent=1))


if __name__ == "__main__":
    main(sys.argv[1])
