"""BattleState in SHADOW inside the live worker: built from every battle frame the model sees, used by nothing.

The worker (`royale/model_worker.py`) hands each frame row to `LiveShadow.observe` AFTER the model's answer has been
sent, so the decision never waits for it. Each frame: `StateTracker.from_vision(row)` (screen-only: the row is what
the detector and HUD readers saw; nothing hidden), timed, checked, and written as one line of `battle_state.jsonl`
beside the worker's `frames.jsonl`. `close()` writes `battle_state_summary.json`.

Checks recorded per frame (a check never changes the row, the model or the state):
  coords      every unit inside the 18 x 32 board
  identity    a BattleState unit id whose card changes (identity switch)
  elixir      the Fact kind (observed / estimated / unknown) and its value inside 0..10
  towers      lives inside 0..1, how many of the six were read
  stale       facts older than their own max age at the frame's time; the longest a kept unit was unseen
  projectiles (7.0) the opponent's projectiles and spells among the units go through abi.projectiles.ProjectileIntel;
              its landing guesses are written ("projectiles") and counted; nothing reads them yet
A failure inside the shadow is counted and logged; after MAX_ERRORS the shadow turns itself off. It never raises into
the worker.
"""
import json
from dataclasses import replace
import time
from pathlib import Path

MAX_ERRORS = 5
MAX_LINES = 20000                 # ~1.5 h of battle frames (~4 MB); after it only the summary counts


class LiveShadow:
    def __init__(self, out_dir=None):
        from royale.abi.state import StateTracker      # one-time loads at worker start, not inside a frame
        from royale.abi import projectiles
        self._tracker_class = StateTracker
        self.tracker = StateTracker()
        self._proj_mod = projectiles
        self.projectiles = projectiles.ProjectileIntel()
        self._proj_names = projectiles.THROWN | projectiles.AREA | projectiles.ROLLING | projectiles.FLYING_TROOP
        self.projectile_tracks = 0
        self.projectile_landings = 0
        self.path = Path(out_dir) / "battle_state.jsonl" if out_dir else None
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self.path.open("a", encoding="utf-8") if self.path else None
        self.enabled = True
        self.errors = []
        self.ms = []
        self.frames = 0
        self.switches = 0
        self.out_of_board = 0
        self.elixir_kinds = {}
        self.stale = 0
        self.battles = set()
        self._track_uid = {}                           # BattleState uid -> card, this battle
        self.oldest = 0.0
        self.last = None

    def observe(self, row):
        """One worker frame row (dict). -> the BattleState or None. Never raises."""
        if not self.enabled or not isinstance(row, dict) or not row.get("battle"):
            return None
        started = time.perf_counter()
        try:
            state = self.tracker.from_vision(row)
            state = replace(state, provenance={**state.provenance, 'capture': {"source": "visible", "frame_id": row.get('frame'),
                                           "device": row.get('device'), "timestamp": row.get('timestamp'),
                                           "elapsed_s": row.get('elapsed_s')}})
            ms = (time.perf_counter() - started) * 1000
            self._check(row, state, ms)
            self.last = state
            return state
        except Exception as error:                     # noqa: BLE001  the shadow must never stop the worker
            self.errors.append(f"frame {row.get('frame')}: {type(error).__name__}: {error}")
            if len(self.errors) >= MAX_ERRORS:
                self.enabled = False
            return None

    def _check(self, row, state, ms):
        self.frames += 1
        self.ms.append(ms)
        if state.battle_id not in self.battles:
            self.battles.add(state.battle_id)
            self._track_uid = {}
            self.projectiles = self._proj_mod.ProjectileIntel(self.projectiles.prior)
        outside = sum(not (0 <= u.x <= 18 and 0 <= u.y <= 32) for u in state.units)
        self.out_of_board += outside
        switches = 0                                   # one BattleState identity that changed card
        for u in state.units:
            if self._track_uid.get(u.uid, u.card) != u.card:
                switches += 1
            self._track_uid[u.uid] = u.card
        self.switches += switches
        el = state.fact("elixir")
        kind = el.kind if el else "none"
        self.elixir_kinds[kind] = self.elixir_kinds.get(kind, 0) + 1
        stale = [k for k, f in state.facts.items() if not f.valid(state.t)]
        self.stale += bool(stale)
        oldest = max((state.t - u.last_seen for u in state.units), default=0.0)
        self.oldest = max(self.oldest, oldest)
        bad_towers = [k for k, v in state.towers.items() if not 0 <= v <= 1]
        sightings = [(u.card, u.x, u.y) for u in state.units if u.side == "enemy" and u.card in self._proj_names]
        before = self.projectiles._ids, len(self.projectiles.events)
        preds = self.projectiles.observe(state.t, sightings, dict(state.towers))
        self.projectile_tracks += self.projectiles._ids - before[0]
        self.projectile_landings += len(self.projectiles.events) - before[1]
        if self._file and self.frames <= MAX_LINES:
            self._file.write(json.dumps({
                "frame": row.get("frame"), "t": round(state.t, 2), "battle": state.battle_id, "rev": state.revision,
                "provenance": dict(state.provenance),
                "ms": round(ms, 3), "units": len(state.units), "estimated": sum(u.known != "observed" for u in state.units),
                "outside": outside, "switches": switches, "elixir": [kind, None if el is None else el.value],
                "towers_read": len(state.towers), "bad_towers": bad_towers, "stale": stale,
                "oldest_unit_s": round(oldest, 2), "departed": len(state.departed), "gap_s": state.gap_s}) + "\n")

    def summary(self):
        v = sorted(self.ms)

        def q(p):
            return round(v[min(len(v) - 1, int(p * len(v)))], 3) if v else None
        return {"frames": self.frames, "battles": len(self.battles), "enabled": self.enabled, "errors": self.errors,
                "ms": {"p50": q(.5), "p95": q(.95), "p99": q(.99), "max": q(1.0)},
                "identity_switches": self.switches, "units_outside_board": self.out_of_board,
                "elixir_kinds": self.elixir_kinds, "frames_with_stale_facts": self.stale,
                "oldest_unit_unseen_s": round(self.oldest, 2),
                "projectiles": {"tracks": self.projectile_tracks, "landings": self.projectile_landings}}

    def close(self):
        if self._file:
            self._file.close()
            self._file = None
            (self.path.parent / "battle_state_summary.json").write_text(json.dumps(self.summary(), indent=1),
                                                                         encoding="utf-8")
