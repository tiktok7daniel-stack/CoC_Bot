"""Decision records and reviewable knowledge: what the engine decided, why, what it expected and what happened.

Nothing here changes a model's weights or the engine's behaviour on its own. The flow is:

  record     every decision the arbiter looked ahead on becomes a DecisionRecord (context, choice, alternatives,
             reason, expected vs observed result, error type, confidence, versions), appended to a JSON-lines file
  split      a record belongs to "build" (may be used to make or tune knowledge) or "eval" (only to measure it),
             decided by the match seed alone, so evaluation situations never leak into what is learned
  propose    lessons are computed from CONFIRMED build records only (the play was executed and its evidence seen,
             and the outcome was observed): e.g. "card X on tile T against threat Y did worse than expected n times"
  review     a lesson stays "proposed" until a person accepts it; accepting or reverting writes a history entry, and
             every lesson can be reverted. The arbiter does not read lessons today (an accepted lesson is a note for
             the next tuning round, not a live switch).

Error types: perception (the state was wrong), coordinate (the tile sent was not the tile meant), execution (the
play was refused or never confirmed), strategy (executed as meant, and the result was worse than expected by more
than STRATEGY_MISS). A record without an observed result has no error type and is not used.
"""
import hashlib
import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

STRATEGY_MISS = 0.15                     # observed below expected by this much (score units) = a strategy error
EVAL_SEED_FROM = 1000                    # seeds from here on are held out (royale.abi tuning used seeds 1-5)
INTERVENTIONS = ("tile", "card", "timing", "wait", "plan", "plan_step")


def versions(model="board", simulator="crforge", game="unknown"):
    """Versions a record was made under. The game version is unknown in the simulator (CRForge does not state the
    balance patch its tables follow), so it is recorded as such and never guessed."""
    from version import VERSION
    return {"code": VERSION, "model": model, "simulator": simulator, "game": game}


def split_of(seed):
    return "eval" if seed >= EVAL_SEED_FROM else "build"


@dataclass
class DecisionRecord:
    match: str
    seed: int
    split: str
    t: float
    context: dict                        # strategy mode, threats, elixir, hand: what the decision saw
    base: list                           # the model's own play [card, x, y] or None
    chosen: list
    outcome: str                         # accept / tile / card / ... (royale.abi.arbiter)
    reason: str
    alternatives: list                   # [{name, kind, value}] as scored by the forks
    expected: float = None
    observed: float = None
    confidence: float = None             # share of forks that agreed with the choice
    contract: str = None                 # last contract state of the action sent (confirmed / failed / None)
    failed_layer: str = None
    error: str = None                    # perception / coordinate / execution / strategy / None
    versions: dict = field(default_factory=dict)

    @property
    def usable(self):
        """Confirmed and observed: the only records lessons may come from."""
        return self.observed is not None and (self.chosen is None or self.contract == "confirmed")


def classify(record):
    if record.contract == "failed":
        return record.failed_layer or "execution"
    if record.observed is None or record.expected is None:
        return None
    if record.observed < record.expected - STRATEGY_MISS:
        return "strategy"
    return None


def from_arbiter(log, actions, match, seed, vers):
    """DecisionRecords from one match's arbiter log and contract actions (only decisions that were looked ahead)."""
    by_time = {}
    for a in actions:
        by_time.setdefault(round(a.at, 2), a)
    out = []
    for r in log:
        if "candidates" not in r:
            continue
        action = by_time.get(r["t"]) if r.get("chosen") else None
        cands = r["candidates"]
        agree = None
        if r.get("gain") is not None:
            best = max(cands, key=lambda c: c["value"])
            agree = sum(b > a for a, b in zip(cands[0]["forks"], best["forks"])) / max(1, len(best["forks"]))
        rec = DecisionRecord(
            match=match, seed=seed, split=split_of(seed), t=r["t"],
            context={"strategy": r.get("strategy"), "threats": r.get("threats"), "elixir": r.get("elixir")},
            base=r.get("base"), chosen=r.get("chosen"), outcome=r["outcome"], reason=r.get("why", ""),
            alternatives=[{k: c[k] for k in ("name", "kind", "value")} for c in cands],
            expected=r.get("expected"), observed=r.get("observed"), confidence=agree,
            contract=getattr(action, "state", None), failed_layer=getattr(action, "layer", None), versions=vers)
        rec.error = classify(rec)
        out.append(rec)
    return out


class KnowledgeStore:
    """Files under one folder: decisions.jsonl (append only), lessons.json (proposed/accepted/reverted, with history)."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.decisions = self.folder / "decisions.jsonl"
        self.lessons_file = self.folder / "lessons.json"

    def add(self, records):
        with self.decisions.open("a", encoding="utf-8") as f:
            for r in records:
                f.write(json.dumps(asdict(r)) + "\n")
        return len(records)

    def records(self, split=None):
        if not self.decisions.exists():
            return []
        out = []
        for line in self.decisions.read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = DecisionRecord(**json.loads(line))
                if split is None or r.split == split:
                    out.append(r)
        return out

    # ------------------------------------------------------------------------------------------- lessons
    def lessons(self):
        if not self.lessons_file.exists():
            return []
        return json.loads(self.lessons_file.read_text(encoding="utf-8"))

    def _save(self, lessons):
        self.lessons_file.write_text(json.dumps(lessons, indent=1), encoding="utf-8")

    def propose(self, min_count=5):
        """Lessons from usable BUILD records: interventions of one kind and card whose observed result fell short of
        the forks' expectation on average (the look-ahead over-rates them), or beat it. New lessons are 'proposed'."""
        groups = {}
        for r in self.records("build"):
            if not r.usable or r.outcome not in INTERVENTIONS or r.expected is None:
                continue
            key = (r.outcome, r.chosen[0] if r.chosen else None)
            groups.setdefault(key, []).append(r.observed - r.expected)
        lessons = self.lessons()
        known = {l["id"] for l in lessons}
        new = []
        for (kind, card), gaps in sorted(groups.items(), key=str):
            if len(gaps) < min_count:
                continue
            mean = sum(gaps) / len(gaps)
            if abs(mean) < STRATEGY_MISS / 2:
                continue
            text = (f"{kind} interventions with {card or 'waiting'}: observed {'below' if mean < 0 else 'above'} "
                    f"the look-ahead's expectation by {abs(mean):.3f} on average over {len(gaps)} confirmed decisions")
            lid = hashlib.sha1(f"{kind}|{card}|{len(gaps)}|{mean:.4f}".encode()).hexdigest()[:10]
            if lid in known:
                continue
            new.append({"id": lid, "kind": kind, "card": card, "mean_gap": round(mean, 4), "count": len(gaps),
                        "text": text, "status": "proposed",
                        "history": [["proposed", time.strftime("%Y-%m-%d %H:%M:%S")]]})
        self._save(lessons + new)
        return new

    def _set(self, lesson_id, status, why=""):
        lessons = self.lessons()
        for l in lessons:
            if l["id"] == lesson_id:
                l["status"] = status
                l["history"].append([status, time.strftime("%Y-%m-%d %H:%M:%S"), why])
                self._save(lessons)
                return l
        raise KeyError(f"no lesson {lesson_id} in {self.lessons_file}")

    def accept(self, lesson_id, why=""):
        return self._set(lesson_id, "accepted", why)

    def revert(self, lesson_id, why=""):
        return self._set(lesson_id, "reverted", why)

    def report(self, split="eval"):
        """Calibration of the look-ahead on records of one split: how far observed results are from expected."""
        rs = [r for r in self.records(split) if r.observed is not None and r.expected is not None]
        errors = {}
        for r in self.records(split):
            if r.error:
                errors[r.error] = errors.get(r.error, 0) + 1
        if not rs:
            return {"n": 0, "errors": errors}
        gaps = [r.observed - r.expected for r in rs]
        inter = [r for r in rs if r.outcome in INTERVENTIONS]
        return {"n": len(rs), "mean_gap": round(sum(gaps) / len(gaps), 4),
                "mean_abs_gap": round(sum(abs(g) for g in gaps) / len(gaps), 4),
                "interventions": len(inter),
                "intervention_observed": round(sum(r.observed for r in inter) / len(inter), 4) if inter else None,
                "errors": errors}
