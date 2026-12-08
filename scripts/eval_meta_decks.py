"""Checks every deck of the deck library in CRForge: can the simulator play it exactly, and does a battle with it run
to the end. Runs in CRForge's own Python with Clash Farmer's src on the path:

  C:/AI/crforge-venv/Scripts/python.exe scripts/eval_meta_decks.py [--battles 1] [--budget-s 900]

Per deck: "crforge": "playable" (CRForge has every card and every evolution / hero form in the deck, exactly),
or "not playable" with CRForge's reason; then `--battles` full battles, random legal play on both seats against the
Hog 2.6 deck, which only prove the deck runs in the simulator without a fault. They measure nothing about how strong
the deck is or how well a model plays it: the deck library shows them as "simulates", never as a win rate.
Result: assets/royale/decks/meta_decks_crforge.json (the app reads it; nothing here touches the game).
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from royale import card_intel  # noqa: E402
from royale.simulation import CRForgeBattle, RandomLegal, SimulationFault, decks as sim_decks, play  # noqa: E402

DECKS = ROOT / "assets" / "royale" / "decks" / "meta_decks.json"
OUT = ROOT / "assets" / "royale" / "decks" / "meta_decks_crforge.json"


def engine_cards(cards):
    """card_intel keys with forms -> the simulator's card names, or (None, why)."""
    out = []
    for c in cards:
        name, _, form = str(c).partition(":")
        row = card_intel.get(name)
        if not row or not row.get("vision_name"):
            return None, f"{name}: not in this app's card set"
        out.append(row["vision_name"] + (":" + form if form else ""))
    return out, None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--battles", type=int, default=1)
    ap.add_argument("--budget-s", type=float, default=900)
    a = ap.parse_args(argv)
    rows = json.loads(DECKS.read_text(encoding="utf-8"))["decks"]
    opponent = sim_decks()["hog"]
    started, out = time.perf_counter(), {}
    for d in rows:
        rec = {"crforge": "not tested", "why": "", "battles": 0, "faults": 0, "battle_s": []}
        cards, why = engine_cards(d["cards"])
        if cards is None:
            rec.update(crforge="not playable", why=why)
        else:
            try:
                CRForgeBattle.deck(cards)
                rec["crforge"] = "playable"
            except ValueError as e:
                rec.update(crforge="not playable", why=str(e))
        if rec["crforge"] == "playable":
            for seed in range(a.battles):
                if time.perf_counter() - started > a.budget_s:
                    rec["why"] = "budget reached before its battles"
                    break
                t = time.perf_counter()
                try:
                    fight = play((RandomLegal(), RandomLegal()), (cards, opponent), seed, engine="crforge")
                    rec["battles"] += 1
                    rec["ticks"] = fight.tick
                except SimulationFault as e:
                    rec["faults"] += 1
                    rec["why"] = f"fault: {e}"
                rec["battle_s"].append(round(time.perf_counter() - t, 2))
        out[d["id"]] = rec
        print(d["id"], rec["crforge"], rec["battles"], rec["faults"], rec["why"][:80], flush=True)
    summary = {"playable": sum(r["crforge"] == "playable" for r in out.values()),
               "not_playable": sum(r["crforge"] == "not playable" for r in out.values()),
               "ran": sum(1 for r in out.values() if r["battles"]),
               "faults": sum(r["faults"] for r in out.values()),
               "seconds": round(time.perf_counter() - started, 1)}
    OUT.write_text(json.dumps({"what": "CRForge exact-play check and random-play smoke battles (not strength)",
                               "summary": summary, "decks": out}, indent=1), encoding="utf-8")
    print(summary)


if __name__ == "__main__":
    main()
