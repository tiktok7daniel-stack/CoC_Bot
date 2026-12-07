"""Spatial intelligence offline: shadow reviews of replays, the versioned placement knowledge, and CRForge cases.

  python scripts/royale_spatial.py shadow OUT.json LABEL=frames.jsonl [LABEL=frames.jsonl ...]
      every proposal reviewed (royale.spatial.shadow), never changed; per-label verdicts, failed layers, timings
  python scripts/royale_spatial.py knowledge OUT.json [SESSIONS_DIR] [--replay LABEL=frames.jsonl ...]
      own plays of the CR-Bot sessions (landed tile, confirmed by the game) and opponent tracker tiles, versioned
  python scripts/royale_spatial.py cases SHADOW.json CASES.json
      the defending situations of the reviews as CRForge cases: CR-Bot's tile, the atlas's, the players' commonest

Nothing here plays, touches a device or changes a model.
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from royale.simulation import percentiles  # noqa: E402
from royale.spatial import knowledge, tactics  # noqa: E402
from royale.spatial.shadow import SpatialShadow  # noqa: E402


def _pairs(items):
    return [tuple(item.split("=", 1)) for item in items]


def shadow(out, items):
    report, reviews = {}, []
    for label, path in _pairs(items):
        sh, verdicts, layers, modes = SpatialShadow(), Counter(), Counter(), Counter()
        for line in open(path, encoding="utf-8", errors="replace"):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("outcome") != "proposal":
                continue
            review = sh.review(row)
            if review is None:
                continue
            review["label"] = label
            reviews.append(review)
            verdicts[review["verdict"]] += 1
            layers[review["validation"]["layer"] or "passed"] += 1
            modes[review["situation"]["mode"]] += 1
        report[label] = {"proposals": sum(verdicts.values()), "verdicts": dict(verdicts),
                         "validation": dict(layers), "modes": dict(modes), "review_ms": percentiles(sh.timings_ms)}
        print(label, json.dumps(report[label]))
    Path(out).write_text(json.dumps({"summary": report, "reviews": reviews}, indent=1), encoding="utf-8")


def build_knowledge(out, sessions_dir, replays, model="CR-Bot"):
    obs = knowledge.Observed()
    root = Path(sessions_dir or Path.home() / ".CoC_Bot" / "royale_sessions")
    for session in sorted(p for p in root.iterdir() if (p / "events.jsonl").is_file() and (p / "plays.jsonl").is_file()):
        try:
            meta = json.loads((session / "session.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(meta.get("model", "")).startswith(model):
            obs.add_session(session)
    for label, path in _pairs(replays or []):
        obs.add_replay_opponents(path, label)
    version = obs.save(out)
    doc = obs.as_json()
    splits = Counter(s["split"] for s in doc["sessions"].values())
    print(f"knowledge {version}: {len(doc['cards'])} own cards, {len(doc['opponent'])} opponent cards, "
          f"sessions {dict(splits)} -> {out}")


def cases(shadow_json, out):
    reviews = json.loads(Path(shadow_json).read_text(encoding="utf-8"))["reviews"]
    seen, made = set(), []
    for r in reviews:
        s = r["situation"]
        f = tactics.facts(r["card"])
        if s["mode"] != "defend" or not r["validation"]["ok"] or f.kind not in ("troop", "building"):
            continue
        key = (s["threat"], tuple(s["threat_tile"]), r["card"], tuple(r["tile"]))
        if key in seen:
            continue
        seen.add(key)
        labels = {f"{r['tile'][0]}|{r['tile'][1]}": "model"}
        for a in r["alternatives"]["simulated"][:2]:
            labels.setdefault(f"{a['tile'][0]}|{a['tile'][1]}", "atlas")
        common = (r["alternatives"]["frequency"] or {}).get("tiles") or []
        if common:
            labels.setdefault(f"{common[0][0][0]}|{common[0][0][1]}", "players")
        made.append({"threat": s["threat"], "threat_tile": s["threat_tile"], "defender": r["card"],
                     "tiles": [[int(v) for v in k.split("|")] for k in labels], "labels": labels,
                     "delay_s": 0.5, "horizon_s": 14, "from": f"{r['label']}#{r['frame']}", "verdict": r["verdict"]})
    Path(out).write_text(json.dumps(made, indent=1), encoding="utf-8")
    print(f"{len(made)} cases -> {out}")


def matrix(knowledge_json, out, threats, defenders, threat_tile=(3, 17)):
    """Every threat against every defender: the model's habitual tile for the defender (its most used own tile in
    the recorded sessions, put on the threat's lane), the atlas's two best, the players' commonest answer."""
    doc = json.loads(Path(knowledge_json).read_text(encoding="utf-8"))
    lane = tactics.lane(threat_tile[0])
    made = []
    for threat in threats:
        for card in defenders:
            labels = {}
            used = doc["cards"].get(tactics.norm(card), {})
            if used:
                key = max(used, key=lambda k: sum(v for n, v in used[k].items() if n.endswith("_n")))
                x, y = (int(v) for v in key.split("|"))
                if tactics.lane(x) != lane:
                    x = tactics.mirror(x)
                labels[f"{x}|{y}"] = "model"
            for a in knowledge.atlas_value(card, threat, threat_tile, lane)[:2]:
                labels.setdefault(f"{a['tile'][0]}|{a['tile'][1]}", "atlas")
            common = knowledge.pro_frequency(card, lane, threat, threat_tile[1])
            if common and common["tiles"]:
                (cx, cy), _ = common["tiles"][0]
                labels.setdefault(f"{cx}|{cy}", "players")
            if len(labels) >= 2 and "model" in labels.values():
                made.append({"threat": tactics.norm(threat), "threat_tile": list(threat_tile), "defender":
                             tactics.norm(card), "tiles": [[int(v) for v in k.split("|")] for k in labels],
                             "labels": labels, "delay_s": 0.5, "horizon_s": 14})
    Path(out).write_text(json.dumps(made, indent=1), encoding="utf-8")
    print(f"{len(made)} cases -> {out}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("shadow")
    a.add_argument("out")
    a.add_argument("items", nargs="+")
    b = sub.add_parser("knowledge")
    b.add_argument("out")
    b.add_argument("sessions", nargs="?")
    b.add_argument("--replay", nargs="*")
    c = sub.add_parser("cases")
    c.add_argument("shadow")
    c.add_argument("out")
    m = sub.add_parser("matrix")
    m.add_argument("knowledge")
    m.add_argument("out")
    m.add_argument("--threats", nargs="+", required=True)
    m.add_argument("--defenders", nargs="+", required=True)
    args = ap.parse_args()
    if args.cmd == "shadow":
        shadow(args.out, args.items)
    elif args.cmd == "knowledge":
        build_knowledge(args.out, args.sessions, args.replay)
    elif args.cmd == "matrix":
        matrix(args.knowledge, args.out, args.threats, args.defenders)
    else:
        cases(args.shadow, args.out)


if __name__ == "__main__":
    main()
