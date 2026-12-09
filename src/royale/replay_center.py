"""Replay intelligence: problems that repeat across played sessions become test cases, for a person to review.

Reads the sessions the app writes (royale.match_history); writes only test-case files under
~/.CoC_Bot/replay_cases/. Nothing here changes a model, a rule or a setting: a case is evidence to fix and to test
against, never a self-modification.

  patterns(rows)   problems seen in two or more sessions (or many times in one), most widespread first;
  make_case(p)     one JSON case: the problem, the sessions, sample events from each (the frames to replay);
  cases()          the cases written so far.
"""
import hashlib
import json
import time
from pathlib import Path

CASES = Path.home() / ".CoC_Bot" / "replay_cases"
MIN_SESSIONS, MIN_EVENTS = 2, 25
HINTS = {"observation_rejected": "the vision row was refused (frame checks): replay those frames through the gates",
         "stale_frame": "frames arrived too late for a decision: replay with the capture timings",
         "brain_returned_none": "the model proposed nothing in battle: replay the battle states",
         "no_recognized_cards": "the hand reader saw no card: replay the hand crops",
         "worker_error": "the worker raised: replay the frames before the error"}


def patterns(rows, min_sessions=MIN_SESSIONS, min_events=MIN_EVENTS):
    by = {}
    for r in rows:
        for kind, n in (r.get("errors") or {}).items():
            p = by.setdefault(kind, {"kind": kind, "sessions": [], "events": 0, "models": set(), "decks": set()})
            p["sessions"].append(r["id"])
            p["events"] += n
            p["models"].add(r.get("model") or "?")
            p["decks"].add(r.get("deck") or "?")
    out = []
    for p in by.values():
        if len(p["sessions"]) >= min_sessions or p["events"] >= min_events:
            out.append(dict(p, models=sorted(p["models"]), decks=sorted(p["decks"]), hint=HINTS.get(p["kind"], "")))
    return sorted(out, key=lambda p: (-len(p["sessions"]), -p["events"]))


def _samples(session, kind, root, k=5):
    out = []
    try:
        for raw in (Path(root) / session / "events.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if e.get("outcome") == kind:
                out.append({f: e.get(f) for f in ("frame", "elapsed_s", "outcome", "reason", "detail") if f in e})
                if len(out) >= k:
                    break
    except OSError:
        pass
    return out


def make_case(pattern, root=None, folder=CASES):
    from royale.match_history import SESSIONS
    root = root or SESSIONS
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    ident = hashlib.sha1((pattern["kind"] + "|" + "|".join(sorted(pattern["sessions"]))).encode()).hexdigest()[:10]
    case = {"id": f"{pattern['kind']}-{ident}", "made": time.time(), "kind": pattern["kind"],
            "hint": pattern.get("hint", ""), "sessions": pattern["sessions"], "events": pattern["events"],
            "models": pattern.get("models"), "decks": pattern.get("decks"),
            "samples": {s: _samples(s, pattern["kind"], root) for s in pattern["sessions"][:6]},
            "status": "open", "note": "evidence for a fix and a regression test; nothing was changed automatically"}
    path = folder / f"{case['id']}.json"
    path.write_text(json.dumps(case, indent=1), encoding="utf-8")
    return path


def cases(folder=CASES):
    out = []
    for p in sorted(Path(folder).glob("*.json")) if Path(folder).is_dir() else ():
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except ValueError:
            continue
    return out
