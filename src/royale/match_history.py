"""Match history from the live sessions the app already writes (~/.CoC_Bot/royale_sessions/<id>/).

Each session folder holds ``session.json`` (model, deck, device, start time) and ``events.jsonl`` (one line per
worker answer: outcome, decision, battle evidence). This module reads them; it writes nothing into them.

A result (win / loss / draw, crowns) is reported only when the session recorded one: a line of ``results.jsonl``
(``royale.session_log.SessionLog.result``, one per finished battle, written when the result screen was read) or a
``result`` line written by ``record_result``. A session without one says "unknown": tower readings at the end
of a session are not a result (a tower read 0 may be unread, and the session may end before the battle does).
"""
import csv
import io
import json
import time
from collections import Counter
from pathlib import Path

SESSIONS = Path.home() / ".CoC_Bot" / "royale_sessions"
ERRORS = ("observation_rejected", "stale_frame", "brain_returned_none", "no_recognized_cards", "worker_error")


def record_result(session_dir, result, crowns_for=None, crowns_against=None, source="result_screen"):
    """Append a read result to a session (result: 'win' | 'loss' | 'draw')."""
    if result not in ("win", "loss", "draw"):
        raise ValueError(result)
    line = {"result": result, "crowns_for": crowns_for, "crowns_against": crowns_against, "source": source,
            "time": time.time()}
    with open(Path(session_dir) / "events.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def summarize(folder):
    folder = Path(folder)
    try:
        meta = json.loads((folder / "session.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    counts, plays, inference, result, battle_s, last_t = Counter(), 0, [], None, 0.0, None
    phases = Counter()
    try:
        lines = (folder / "events.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for raw in lines:
        try:
            e = json.loads(raw)
        except ValueError:
            continue
        if "result" in e:
            result = e
            continue
        outcome = e.get("outcome")
        if outcome:
            counts[outcome] += 1
        if outcome == "proposal" and e.get("decision"):
            plays += 1
        if isinstance(e.get("inference_ms"), (int, float)):
            inference.append(e["inference_ms"])
        ev = e.get("battle_evidence") or {}
        if ev.get("phase"):
            phases[ev["phase"]] += 1
        if isinstance(e.get("elapsed_s"), (int, float)) and e["elapsed_s"] >= 0:
            last_t = e["elapsed_s"]
    battles = []
    try:
        for raw in (folder / "results.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                b = json.loads(raw)
            except ValueError:
                continue
            if b.get("result") in ("win", "loss", "draw"):
                battles.append(b)
    except OSError:
        pass
    if battles and result is None:
        last = battles[-1]
        stats = last.get("stats") or {}
        result = {"result": last["result"], "crowns_for": stats.get("crowns_for"),
                  "crowns_against": stats.get("crowns_against")}
    started = meta.get("started")
    duration = last_t if last_t is not None else None
    inference.sort()
    return {
        "id": folder.name, "started": started,
        "started_text": time.strftime("%Y-%m-%d %H:%M", time.localtime(started)) if started else folder.name,
        "model": meta.get("model"), "deck": meta.get("deck"), "device": meta.get("device"),
        "mode": meta.get("mode") or "unknown",
        "duration_s": round(duration, 1) if duration is not None else None,
        "decisions": sum(counts.values()), "plays_proposed": plays,
        "in_battle": sum(phases.values()) > 0,
        "result": result["result"] if result else "unknown",
        "battles": [{"result": b["result"], "seconds": b.get("seconds")} for b in battles],
        "ended": meta.get("ended"),
        "crowns_for": result.get("crowns_for") if result else None,
        "crowns_against": result.get("crowns_against") if result else None,
        "errors": {k: counts[k] for k in ERRORS if counts[k]},
        "inference_ms_p50": round(inference[len(inference) // 2], 1) if inference else None,
        "inference_ms_p95": round(inference[min(len(inference) - 1, int(.95 * len(inference)))], 1)
        if inference else None,
        "outcomes": dict(counts.most_common()),
    }


def history(root=SESSIONS):
    rows = [summarize(p) for p in sorted(Path(root).glob("*"), reverse=True) if p.is_dir()]
    return [r for r in rows if r]


def totals(rows):
    known = [r for r in rows if r["result"] != "unknown"]
    wins = sum(r["result"] == "win" for r in known)
    return {"sessions": len(rows), "with_result": len(known), "wins": wins,
            "losses": sum(r["result"] == "loss" for r in known), "draws": sum(r["result"] == "draw" for r in known),
            "win_rate": round(wins / len(known), 3) if known else None,
            "crowns_for": sum(r["crowns_for"] or 0 for r in known),
            "crowns_against": sum(r["crowns_against"] or 0 for r in known),
            "plays": sum(r["plays_proposed"] for r in rows)}


COLUMNS = ("id", "started_text", "model", "deck", "device", "mode", "duration_s", "result", "crowns_for",
           "crowns_against", "plays_proposed", "decisions", "inference_ms_p50", "inference_ms_p95")


def to_csv(rows):
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=COLUMNS + ("errors",), extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(dict(r, errors=";".join(f"{k}={v}" for k, v in r["errors"].items())))
    return out.getvalue()


def to_json(rows):
    return json.dumps({"exported": time.time(), "totals": totals(rows), "sessions": rows}, indent=1)
