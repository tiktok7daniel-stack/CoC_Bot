"""What the app knows it can do, and how it knows: every measured result with its label.

Labels (never mixed):
  VERIFIED      measured by a script in this repository (CRForge or offline), with its numbers;
  RECORDED      read from real sessions played from this app (Match History), as they were recorded;
  EXPERIMENTAL  built and tested in code, not measured where it would matter (live), so not active;
  NOT RUN       planned measurements that have not been run;
  REJECTED      measured and not good enough: kept off.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "assets" / "royale" / "evidence"
LABELS = ("VERIFIED", "RECORDED", "EXPERIMENTAL", "NOT RUN", "REJECTED")


def items():
    out = []
    try:
        from royale import card_intel
        m = card_intel.meta()
        out.append({"area": "Cards", "label": "VERIFIED", "what": "Card knowledge base",
                    "result": f"{m['playable']} playable cards of {m['count']} rows, game data {m['version']} "
                              f"checked against {m['checked_against']}; {m['conflicts']} conflicts, each explained",
                    "source": "scripts/build_card_intel.py"})
    except FileNotFoundError as e:
        out.append({"area": "Cards", "label": "NOT RUN", "what": "Card knowledge base", "result": str(e)})
    path = ROOT / "assets/royale/decks/meta_decks_crforge.json"
    if path.is_file():
        s = json.loads(path.read_text(encoding="utf-8"))["summary"]
        out.append({"area": "Decks", "label": "VERIFIED", "what": "Meta decks in CRForge (exact play, one battle each)",
                    "result": f"{s['playable']} play exactly, {s['not_playable']} do not, {s['faults']} faults; "
                              "not a strength measure", "source": "scripts/eval_meta_decks.py"})
    for f in sorted(EVIDENCE.glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        out.append({"area": "Battle intelligence", "label": d.get("label", "VERIFIED"), "what": d["what"],
                    "result": _short(d), "source": d.get("script"), "scope": d.get("scope"), "detail": d})
    out += [
        {"area": "Battle intelligence", "label": "EXPERIMENTAL", "what": "Projectile answers in live play",
         "result": "computed in the live shadow and logged; no card is played from them", "source": "abi/live_shadow"},
        {"area": "Battle intelligence", "label": "EXPERIMENTAL", "what": "BattleState / twin / deep path live",
         "result": "SHADOW (6.13): decisions unchanged; twin fails its gates", "source": "docs/release-6.13.0-dev.md"},
        {"area": "Battle intelligence", "label": "REJECTED", "what": "Value estimator and calibration (6.13)",
         "result": "did not pass their CRForge gates", "source": "docs/evaluation-6.13.md"},
        {"area": "Live", "label": "NOT RUN", "what": "Real matches with 7.0",
         "result": "no real match was played for 7.0 (emulator tests were deferred)", "source": "-"},
    ]
    try:
        from royale import match_history
        t = match_history.totals(match_history.history())
        out.append({"area": "Live", "label": "RECORDED", "what": "Sessions played from this app",
                    "result": f"{t['sessions']} sessions, {t['with_result']} with a read result "
                              f"({t['wins']} W / {t['losses']} L / {t['draws']} D)", "source": "Match History"})
    except Exception as e:                    # history is optional for this list; say why it is missing
        out.append({"area": "Live", "label": "RECORDED", "what": "Sessions", "result": f"unreadable: {e}"})
    return out


def _short(d):
    s = d.get("summary") or {}
    if "normal" in s:
        return ("landing error at loss <= {:.2f} tiles; normal top-1 {}, deep top-2 {}, side top-1 {}, "
                "short top-2 {}").format(max(s[k]["landing_error_tiles(mean,max,n)"][1] for k in
                                             ("normal", "deep", "side", "short")),
                                         s["normal"]["top1"], s["deep"]["top2"], s["side"]["top1"], s["short"]["top2"])
    if "seen_3" in s:
        return "hidden cards named right: " + ", ".join(
            f"{n} seen {s[f'seen_{n}']['precision_combined']} (pro.json {s[f'seen_{n}']['precision_pro_json']})"
            for n in (2, 3, 4, 5))
    return json.dumps(s)[:200]
