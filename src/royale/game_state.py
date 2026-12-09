"""Unified Game State (Crownlab 8.0): one shape for a battle's state, whichever source saw it.

Sources (``SOURCES``), each with what it can know and where it may be used:

  screen_vision     the live game, from the screen only: YOLO detector + tracker + HUD readers, built into a
                    BattleState by ``abi.state.StateTracker.from_vision``. Hidden things (enemy hand, enemy elixir)
                    are estimated or unknown, never invented. Live and recorded matches.
  crforge_seat      CRForge, what one seat is shown (``fight.seat_state``): the fair view a policy gets.
  crforge_observer  CRForge's full state (both seats' hands, elixir and exact unit life): the GAME OBSERVER of the
                    local simulator. It is ground truth for measuring the other two and is never given to a policy.
  memory_reading    version-checked observations from a device-bound reader; never assumed infallible.

Everything here is plain data (dicts of numbers and names), so the same state goes through the job pipe, the web
face, FirstLight and CRForge adapters and the tests. ``Observer`` runs inside a CRForge battle (sim_session
``--observe``); ``Fidelity`` measures how far the seat view's estimates are from the observer's truth;
``vision_states`` reads recorded screen-vision frames. ``HUB`` keeps the newest state per source for the app.
"""
import json
import math
import threading
import time
from pathlib import Path

SCHEMA = "crownlab.state/1"
EVERY_TICKS = 10                     # an observer state every 0.5 s of battle (20 ticks a second)

SOURCES = {
    "screen_vision": {
        "name": "Screen Vision", "where": "live game, recorded matches", "truth": False, "policy_input": True,
        "knows": "own hand, own elixir, clock, towers, units seen on screen",
        "estimates": "enemy elixir (plays seen + clock), units out of sight (Kalman belief)",
        "unknown": "enemy hand and cycle until cards are shown, exact unit hit points"},
    "crforge_seat": {
        "name": "CRForge seat view", "where": "local simulator", "truth": False, "policy_input": True,
        "knows": "everything one seat is shown by CRForge", "estimates": "enemy elixir", "unknown": "enemy hand"},
    "crforge_observer": {
        "name": "Game Observer (CRForge)", "where": "local simulator only", "truth": True, "policy_input": False,
        "knows": "the whole battle: both hands, both elixir bars, exact unit life, every entity",
        "estimates": "nothing", "unknown": "nothing"},
    "memory_reading": {
        "name": "Memory Reading", "where": "selected game process", "truth": False, "policy_input": False,
        "supported": True,
        "knows": "hand, elixir, units, towers, timers direct from process memory",
        "estimates": "none; requires build, freshness and instance checks", "unknown": "unread or unvalidated fields"},
}


def from_memory_sample(sample, frame_id=None):
    """Keep the reader's field vocabulary and provenance; do not relabel it as vision."""
    s = sample['state']
    context = {"kind": "memory", "source": "memory_reading", "device": sample['device'],
               "timestamp": sample['timestamp'], "frame_id": frame_id,
               "game_version": s['game_version'], "tick": s['tick']}
    def fact(value):
        return {**context, "value": value, "kind": "memory" if value is not None else "unknown"}
    deck = s.get('deck', [])
    hand = [deck[i]['card_id'] for i in s.get('hand_slots', [])]
    return {"schema": SCHEMA, "source": "memory_reading", "truth": False, "engine": "RoyaleMind reader",
            "battle_id": s.get('state_address'), "revision": s['tick'], "t": s['tick'] / 20,
            "phase": "finished" if s.get('finalized') else "battle", "frame_id": frame_id,
            "elixir": {"own": fact(s['elixir'] / 10000), "enemy": fact(None)},
            "hand": {"own": hand, "own_known": "memory", "enemy": None, "enemy_known": "unknown"},
            "units": s.get('entities', []), "towers": {},
            "provenance": {name: dict(context) for name in ('hand', 'elixir', 'units', 'tick')},
            "device": sample['device'], "timestamp": sample['timestamp']}


# ------------------------------------------------------------------ the unified shape
def _fact(state, name):
    f = (state.facts or {}).get(name)
    if f is None:
        return {"value": None, "kind": "unknown", "confidence": 0.0, "source": None}
    d = f.describe(state.t)
    value = d.get("value")
    if isinstance(value, float):
        value = round(value, 2)
    return {"value": value, "kind": d.get("kind"), "confidence": round(float(d.get("confidence") or 0), 3),
            "source": d.get("source")}


def from_battle_state(state, *, source, engine=None):
    """A BattleState (vision or CRForge seat view) in the unified shape."""
    oe, spread = state.opponent_elixir() if state.opponent else (None, None)
    units = [{"id": str(u.uid), "card": u.card, "side": u.side, "x": round(u.x, 2), "y": round(u.y, 2),
              "life": round(u.life, 3) if u.life is not None else None, "flying": bool(u.flying),
              "building": bool(u.building), "known": u.known, "confidence": round(u.confidence, 3)}
             for u in state.units]
    return {
        "schema": SCHEMA, "source": source, "engine": engine, "truth": SOURCES[source]["truth"],
        "battle_id": state.battle_id, "revision": state.revision, "t": round(state.t, 2), "phase": state.phase,
        "elixir": {"own": _fact(state, "elixir"),
                   "enemy": {"value": round(oe, 2) if oe is not None else None,
                             "kind": "estimated" if oe is not None else "unknown",
                             "confidence": round(max(0.0, 1 - (spread or 5) / 5), 3) if oe is not None else 0.0,
                             "source": "plays seen + clock"}},
        "hand": {"own": [h[1] for h in state.hand], "own_known": _fact(state, "hand")["kind"],
                 "enemy": None, "enemy_known": "unknown"},
        "next": list(state.queue[:1]) if state.queue else [],
        "towers": {k: round(v, 3) for k, v in state.towers.items()},
        "units": units, "crowns": list(state.crowns), "overtime": bool(state.overtime),
        "provenance": dict(state.provenance),
    }


def observer_truth(fight):
    """The whole battle as CRForge holds it (both seats), in the unified shape. Simulator only; never a policy input."""
    own, enemy = fight.seat_state(0), fight.seat_state(1)
    tile = fight.s.tile_units
    from royale.abi import cards as cardinfo
    from royale.spatial import tactics

    def hand(s):
        return [cardinfo.name_of(h["id"]) or str(h["id"]) for h in s["hand"]]
    units = []
    for e in own["entities"]:
        if e["kind"] != "character" or e["side"] not in (0, 1):
            continue
        full = e["max_hp"]
        units.append({"id": str(e["id"]), "card": cardinfo.name_of(e["card"]) or tactics.norm(e["row"]),
                      "side": "own" if e["side"] == 0 else "enemy", "x": round(e["x"] / tile, 2),
                      "y": round(e["y"] / tile, 2), "life": round(e["hp"] / full, 3) if full > 0 and e["hp"] >= 0 else None,
                      "hp": e["hp"], "flying": None, "building": bool(e["building"]), "known": "observed",
                      "confidence": 1.0})
    towers = {f"{side}_{w}": round(v[0] / v[1], 3) if v[1] else 0.0
              for side, group in zip(("own", "enemy"), own["towers"]) for w, v in group.items()}
    t = own["tick"] / 20.0
    from royale.abi.state import phase
    return {
        "schema": SCHEMA, "source": "crforge_observer", "engine": fight.backend, "truth": True,
        "battle_id": None, "revision": int(own["tick"]), "t": round(t, 2), "phase": phase(t),
        # spendable elixir (the bar minus what pending plays have reserved), as the seat view and the screen show it
        "elixir": {"own": {"value": round(own["elixir"] - own["reserved"], 2), "reserved": round(own["reserved"], 2),
                           "kind": "observed", "confidence": 1.0, "source": "crforge"},
                   "enemy": {"value": round(enemy["elixir"] - enemy["reserved"], 2),
                             "reserved": round(enemy["reserved"], 2), "kind": "observed", "confidence": 1.0,
                             "source": "crforge (observer)"}},
        "hand": {"own": hand(own), "own_known": "observed", "enemy": hand(enemy), "enemy_known": "observed"},
        "next": [cardinfo.name_of(c) for c in own["queue"][:1]],
        "towers": towers, "units": units, "crowns": list(own["crowns"]), "overtime": bool(own["overtime"]),
        "provenance": {"all": "CRForge full state (Game Observer): ground truth, simulator only"},
    }


# ------------------------------------------------------------------ fidelity: estimates against the truth
class Fidelity:
    """How far a non-truth state is from the observer's truth, frame by frame (running means)."""

    def __init__(self):
        self.n = 0
        self.sum = {"enemy_elixir_abs": 0.0, "own_elixir_abs": 0.0, "tower_abs": 0.0}
        self.count = {"enemy_elixir_abs": 0, "own_elixir_abs": 0, "tower_abs": 0}
        self.units_truth = self.units_seen = self.units_matched = 0
        self.position_err = 0.0

    def _add(self, key, value):
        self.sum[key] += value
        self.count[key] += 1

    def update(self, truth, state):
        self.n += 1
        for side, key in (("enemy", "enemy_elixir_abs"), ("own", "own_elixir_abs")):
            a, b = state["elixir"][side]["value"], truth["elixir"][side]["value"]
            if a is not None and b is not None:
                self._add(key, abs(a - b))
        for k, v in truth["towers"].items():
            if k in state["towers"]:
                self._add("tower_abs", abs(state["towers"][k] - v))
        # units: each truth unit matched to the nearest state unit of the same card and side within 1.5 tiles
        free = list(state["units"])
        self.units_truth += len(truth["units"])
        self.units_seen += len(free)
        for u in truth["units"]:
            best, d = None, 1.5
            for s in free:
                if s["card"] == u["card"] and s["side"] == u["side"]:
                    dist = math.hypot(s["x"] - u["x"], s["y"] - u["y"])
                    if dist <= d:
                        best, d = s, dist
            if best is not None:
                free.remove(best)
                self.units_matched += 1
                self.position_err += d

    def summary(self):
        mean = {k: round(self.sum[k] / self.count[k], 3) if self.count[k] else None for k in self.sum}
        return {"frames": self.n, **mean,
                "unit_recall": round(self.units_matched / self.units_truth, 3) if self.units_truth else None,
                "unit_precision": round(self.units_matched / self.units_seen, 3) if self.units_seen else None,
                "position_err_tiles": round(self.position_err / self.units_matched, 3) if self.units_matched else None}


class Observer:
    """Inside one CRForge battle: the observer's truth and the seat view, side by side, every EVERY_TICKS ticks."""

    def __init__(self, seat=0):
        from royale.abi.state import StateTracker
        self.tracker = StateTracker(seat=seat)
        self.fidelity = Fidelity()
        self.last_tick = None
        self.ms = []

    def observe(self, fight):
        if self.last_tick is not None and fight.tick - self.last_tick < EVERY_TICKS and not fight.done:
            return None
        self.last_tick = fight.tick
        t0 = time.perf_counter()
        truth = observer_truth(fight)
        seat = from_battle_state(self.tracker.from_crforge(fight), source="crforge_seat", engine=fight.backend)
        truth["battle_id"] = seat["battle_id"]
        self.fidelity.update(truth, seat)
        self.ms.append((time.perf_counter() - t0) * 1000)
        return {"event": "state", "truth": truth, "seat": seat, "fidelity": self.fidelity.summary(),
                "observe_ms": round(self.ms[-1], 2)}


# ------------------------------------------------------------------ screen vision (recorded frames)
def vision_states(path, limit=None):
    """Every battle frame of a recorded worker run (frames.jsonl) as unified screen-vision states, and a summary."""
    from royale.abi.state import StateTracker
    tracker, out, ms = StateTracker(), [], []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if not row.get("battle") or "units" not in row:
                continue
            t0 = time.perf_counter()
            s = tracker.from_vision(row)
            if s is None:
                continue
            out.append(from_battle_state(s, source="screen_vision", engine="live"))
            ms.append((time.perf_counter() - t0) * 1000)
            if limit and len(out) >= limit:
                break
    known = lambda k: sum(1 for s in out if s["elixir"]["own"]["kind"] == k)   # noqa: E731
    summary = {"frames": len(out), "ms_mean": round(sum(ms) / len(ms), 3) if ms else None,
               "units_mean": round(sum(len(s["units"]) for s in out) / len(out), 2) if out else None,
               "own_elixir": {k: known(k) for k in ("observed", "estimated", "unknown")},
               "hand_read": sum(1 for s in out if s["hand"]["own"]),
               "towers_read": sum(1 for s in out if s["towers"])}
    return out, summary


def recorded_vision_runs(root=None):
    """Recorded screen-vision runs on this PC (worker frames.jsonl), newest first."""
    roots = [Path(root)] if root else [Path(__file__).resolve().parents[3] / "intel-results",
                                       Path.home() / ".CoC_Bot" / "royale_ai"]
    found = []
    for r in roots:
        if r.is_dir():
            found += [p for p in r.glob("**/frames.jsonl") if p.stat().st_size > 0]
    return sorted(found, key=lambda p: p.stat().st_mtime, reverse=True)


# ------------------------------------------------------------------ the hub
class Hub:
    """The newest unified state per source, for the app's pages (thread-safe)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._latest, self._counts, self._at, self._fidelity = {}, {}, {}, None

    def publish(self, state, fidelity=None):
        with self._lock:
            src = state["source"]
            self._latest[src] = state
            self._counts[src] = self._counts.get(src, 0) + 1
            self._at[src] = time.time()
            if fidelity is not None:
                self._fidelity = fidelity

    def snapshot(self):
        with self._lock:
            now = time.time()
            rows = []
            for key, meta in SOURCES.items():
                rows.append({"key": key, **{k: v for k, v in meta.items()}, "supported": meta.get("supported", True),
                             "states": self._counts.get(key, 0),
                             "age_s": round(now - self._at[key], 1) if key in self._at else None})
            return {"schema": SCHEMA, "sources": rows, "latest": dict(self._latest), "fidelity": self._fidelity}


HUB = Hub()
