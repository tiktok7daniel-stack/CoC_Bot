"""Deep path (Phase E): slow analysis beside the fast path, never in its way.

The fast path (the model's decision every frame) calls `submit(state)` and `result_for(state)`, both O(1) under one
short lock: it never waits for the deep path. One long-lived worker thread (never one a frame) takes the NEWEST
snapshot: the slot holds one job, and a newer snapshot replaces a waiting one (superseded, counted), so the queue
cannot grow. Each job gets:

  a Cancel token   set when a newer battle starts, when the path closes, or when the job's deadline passes; the job
                   checks `token.stop()` between steps (cooperative: Python cannot kill a thread safely)
  a deadline       time.perf_counter() + budget; `token.left()` is the time left
  the snapshot     an immutable royale.abi.state.BattleState (battle_id, revision, made_at)

A result is used only when it answers THIS battle (battle_id), a recent enough revision (`max_lag` revisions behind
at most), the same model version, and is not older than `max_age_s` (perf_counter: monotonic, fine-grained; time.monotonic ticks every ~15 ms on Windows); otherwise `result_for` says
why it was rejected (stale_battle, stale_revision, stale_model, expired, failed, none). A job that raises is
recorded and the worker goes on (a crashed job never takes the path down); a worker that dies is restarted up to
`restarts` times, then the path reports itself unhealthy and every answer is "none" (the fast path plays on).

Adaptive budget: the next job's budget shrinks when jobs run late or the fast path is slow (its own p95 reported via
`fast_ms`), grows back when there is room, within [min_ms, max_ms]. Jobs stop early on their own when they are sure
(the job returns as soon as it can).
"""
import itertools
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field

STALE_BATTLE, STALE_REVISION, STALE_MODEL, EXPIRED, FAILED, NONE = (
    "stale_battle", "stale_revision", "stale_model", "expired", "failed", "none")


class Cancelled(Exception):
    pass


class Cancel:
    def __init__(self, deadline):
        self.deadline = deadline
        self._event = threading.Event()
        self.reason = None

    def set(self, reason):
        if not self._event.is_set():
            self.reason = reason
            self._event.set()

    def left(self):
        return self.deadline - time.perf_counter()

    def stop(self):
        """True when the job must stop now (cancelled, or past its deadline)."""
        if not self._event.is_set() and time.perf_counter() >= self.deadline:
            self.set("deadline")
        return self._event.is_set()

    def check(self):
        if self.stop():
            raise Cancelled(self.reason)


@dataclass(frozen=True)
class Result:
    battle_id: str
    revision: int
    model: str
    value: object
    started: float
    finished: float
    budget_ms: float
    error: str = None

    @property
    def ms(self):
        return (self.finished - self.started) * 1000


@dataclass
class Budget:
    start_ms: float = 150.0
    min_ms: float = 40.0
    max_ms: float = 600.0
    fast_limit_ms: float = 150.0      # the fast path's p95 above this: the deep path gives way
    now_ms: float = None
    _fast: deque = field(default_factory=lambda: deque(maxlen=50))

    def __post_init__(self):
        self.now_ms = self.start_ms

    def fast(self, ms):
        self._fast.append(ms)

    def fast_p95(self):
        v = sorted(self._fast)
        return v[int(0.95 * (len(v) - 1))] if v else None

    def after(self, result_ms, late):
        """Adjust after a job: late or the fast path slow -> shrink by a quarter; quick and room -> grow by a tenth."""
        p95 = self.fast_p95()
        if late or (p95 is not None and p95 > self.fast_limit_ms):
            self.now_ms = max(self.min_ms, self.now_ms * 0.75)
        elif result_ms < 0.5 * self.now_ms:
            self.now_ms = min(self.max_ms, self.now_ms * 1.1)
        return self.now_ms


class DeepPath:
    def __init__(self, job, model="model", budget=None, max_lag=1, max_age_s=1.0, restarts=2, name="deep-path"):
        """job(state, token) -> value. It must call token.check() (or test token.stop()) between steps."""
        self.job, self.model = job, model
        self.budget = budget or Budget()
        self.max_lag, self.max_age_s, self.restarts = max_lag, max_age_s, restarts
        self.name = name
        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._slot = None                 # the newest waiting snapshot
        self._running = None              # (state, token) of the job in hand
        self._result = None
        self._closed = False
        self._thread = None
        self._crashes = 0
        self.healthy = True
        self.stats = Counter()
        self.job_ms = deque(maxlen=500)
        self._ids = itertools.count(1)
        self._start_thread()

    # ------------------------------------------------------------------------------------------------ fast path
    def submit(self, state):
        """Hand the newest snapshot to the deep path. O(1); never waits for the worker."""
        with self._lock:
            if self._closed or not self.healthy:
                self.stats["refused_closed"] += 1
                return False
            if self._slot is not None:
                self.stats["superseded"] += 1
            self._slot = state
            running = self._running
            if running is not None and running[0].battle_id != state.battle_id:
                running[1].set("new battle")
            self.stats["submitted"] += 1
            self._wake.notify()
            return True

    def result_for(self, state):
        """-> (value, None) when the newest result may be used for `state`, else (None, why)."""
        with self._lock:
            r = self._result
        if r is None:
            why = NONE
        elif r.battle_id != state.battle_id:
            why = STALE_BATTLE
        elif r.model != self.model:
            why = STALE_MODEL
        elif state.revision - r.revision > self.max_lag or r.revision > state.revision:
            why = STALE_REVISION
        elif time.perf_counter() - r.finished > self.max_age_s:
            why = EXPIRED
        elif r.error is not None:
            why = FAILED
        else:
            self.stats["used"] += 1
            return r.value, None
        self.stats[f"rejected_{why}"] += 1
        return None, why

    def set_model(self, model):
        """A new model version: results of the old one are not used."""
        with self._lock:
            self.model = model
            if self._running is not None:
                self._running[1].set("model changed")

    # ------------------------------------------------------------------------------------------------ worker
    def _start_thread(self):
        self._thread = threading.Thread(target=self._loop, name=f"{self.name}-{next(self._ids)}", daemon=True)
        self._thread.start()

    def _loop(self):
        try:
            while True:
                with self._lock:
                    while self._slot is None and not self._closed:
                        self._wake.wait()
                    if self._closed:
                        return
                    state, self._slot = self._slot, None
                    budget = self.budget.now_ms
                    token = Cancel(time.perf_counter() + budget / 1000.0)
                    self._running = (state, token)
                    model = self.model
                started = time.perf_counter()
                value, error = None, None
                try:
                    value = self.job(state, token)
                except Cancelled:
                    error = f"cancelled: {token.reason}"
                except Exception as e:              # a job's failure is recorded; the path goes on
                    error = f"{type(e).__name__}: {e}"
                finished = time.perf_counter()
                late = finished > token.deadline
                if error is None and token.stop() and token.reason != "deadline":
                    error = f"cancelled: {token.reason}"
                with self._lock:
                    self._running = None
                    ms = (finished - started) * 1000
                    self.job_ms.append(ms)
                    if error and error.startswith("cancelled"):
                        self.stats["cancelled"] += 1
                    elif error:
                        self.stats["failed"] += 1
                    elif late:
                        self.stats["late"] += 1       # finished after its deadline: not used
                    else:
                        self.stats["completed"] += 1
                    if not late and not (error and error.startswith("cancelled")):
                        self._result = Result(state.battle_id, state.revision, model, value, started, finished,
                                              budget, error)
                    self.budget.after(ms, late)
        except BaseException:                         # the worker itself died: restart or give up
            with self._lock:
                self._running = None
                self._crashes += 1
                self.stats["worker_crashes"] += 1
                again = self._crashes <= self.restarts and not self._closed
                if not again:
                    self.healthy = False
            if again:
                self._start_thread()

    # ------------------------------------------------------------------------------------------------ end
    def close(self, timeout=2.0):
        """Stop the worker: cancel the job in hand, wake the thread, wait for it. -> True when it ended."""
        with self._lock:
            self._closed = True
            self._slot = None
            if self._running is not None:
                self._running[1].set("closed")
            self._wake.notify_all()
        t = self._thread
        if t is not None and t is not threading.current_thread():
            t.join(timeout)
            return not t.is_alive()
        return True

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def report(self):
        v = sorted(self.job_ms)

        def q(p):
            return round(v[int(p * (len(v) - 1))], 2) if v else None
        return {"healthy": self.healthy, "stats": dict(self.stats), "budget_ms": round(self.budget.now_ms, 1),
                "job_ms": {"n": len(v), "p50": q(.5), "p95": q(.95), "p99": q(.99)}}
