"""Background jobs of the FirstLight and CRForge sections (Crownlab 8.0): simulator battles, replays, comparisons and
training, run as our own child processes of ``royale/sim_session.py`` in CRForge's Python, never in a window.

  start(kind, options) -> job id      kind: watch | replay | compare | train (options checked against a fixed list)
  poll(job id, since)                 new events since a sequence number + the job's newest frame, state, score
  command(job id, cmd)                pause | resume | stop | speed
  stop(job id) / stop_all()           ask the job to stop, then end it and only its own process tree

Events are sim_session's JSON lines (battle, frame, decision, state, result, score, alive, error, end). "state"
events (the Game Observer, --observe) are also handed to ``game_state.HUB``. No console window opens
(CREATE_NO_WINDOW); stderr goes to a log file per job under ~/.CoC_Bot/crownlab_jobs/.
"""
import atexit
import collections
import itertools
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
LOGS = Path.home() / ".CoC_Bot" / "crownlab_jobs"
KINDS = ("watch", "replay", "compare", "train")
KEEP_EVENTS = 600
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POLICIES_EXTRA = ("board", "random", "wait")


class JobError(ValueError):
    pass


def _choice(value, allowed, what):
    if value not in allowed:
        raise JobError(f"{what} must be one of {', '.join(map(str, allowed))} (got {value!r})")
    return value


def _int(value, lo, hi, what):
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise JobError(f"{what} must be a whole number") from None
    if not lo <= n <= hi:
        raise JobError(f"{what} must be between {lo} and {hi}")
    return n


def build_argv(kind, o):
    """sim_session's arguments for a job, from the page's options; anything unknown or out of range is refused."""
    from royale import bridge, firstlight_sim, simulation as S
    _choice(kind, KINDS, "kind")
    policies = (*POLICIES_EXTRA, *firstlight_sim.RELEASED)
    argv = [kind]
    if kind in ("watch", "train"):
        decks = bridge.decks()
        argv += ["--engine", _choice(o.get("engine", S.PRIMARY), tuple(S.BATTLES), "engine")]
        for flag, key in (("--deck", "deck"), ("--opponent-deck", "opponent_deck")):
            argv += [flag, _choice(o.get(key, "hog"), tuple(decks), key.replace("_", " "))]
        argv += ["--seed", str(_int(o.get("seed", 0), 0, 10**9, "seed"))]
    if kind == "watch":
        argv += ["--policy", _choice(o.get("policy", "board"), policies, "policy"),
                 "--opponent", _choice(o.get("opponent", "random"), policies, "opponent"),
                 "--battles", str(_int(o.get("battles", 1), 1, 50, "battles"))]
        if o.get("observe", True):
            argv.append("--observe")
    elif kind == "replay":
        f = Path(str(o.get("file", "")))
        if not f.is_file() or f.suffix != ".json":
            raise JobError("choose a replay file (.json) that exists")
        argv += ["--file", str(f)]
        if o.get("observe", True):
            argv.append("--observe")
    elif kind == "compare":
        c = Path(str(o.get("checkpoint", "")))
        if not c.is_file():
            raise JobError("choose a checkpoint file that exists")
        argv += ["--checkpoint", str(c), "--seeds", str(_int(o.get("seeds", 5), 1, 50, "seeds"))]
    elif kind == "train":
        run = str(o.get("run", "")).strip()
        if not run or not run.replace("-", "").replace("_", "").isalnum():
            raise JobError("a run's name holds letters, digits, - and _ only")
        argv += ["--run", run, "--policy", _choice(o.get("policy", "board"), ("board", *firstlight_sim.RELEASED), "policy"),
                 "--mode", _choice(o.get("mode", "mix"), ("self", "frozen", "mix", "league"), "mode"),
                 "--iterations", str(_int(o.get("iterations", 1), 1, 100000, "iterations")),
                 "--evaluate-every", str(_int(o.get("evaluate_every", 10), 1, 1000, "evaluate every"))]
        if o.get("minutes") not in (None, ""):
            argv += ["--minutes", str(_int(o["minutes"], 1, 24 * 60, "minutes"))]
        if o.get("battles") not in (None, ""):
            argv += ["--battles", str(_int(o["battles"], 1, 256, "battles"))]
        if o.get("resume"):
            argv.append("--resume")
        argv.append("--headless")
    speed = o.get("speed", 1.0 if kind in ("watch", "replay") else 0)
    if not isinstance(speed, (int, float)) or isinstance(speed, bool) or not 0 <= speed <= 100:
        raise JobError("speed must be between 0 and 100")
    argv += ["--speed", str(float(speed))]
    return argv


class Job:
    def __init__(self, jid, kind, argv, python, title=""):
        self.id, self.kind, self.argv, self.title = jid, kind, argv, title or kind
        self.events = collections.deque(maxlen=KEEP_EVENTS)
        self.seq = 0
        self.frame = self.state = self.score = self.result = self.battle = None
        self.decisions = collections.deque(maxlen=60)
        self.results = []
        self.status, self.error, self.code = "starting", None, None
        self.started = time.time()
        self.ended = None
        self.lock = threading.Lock()
        LOGS.mkdir(parents=True, exist_ok=True)
        self.log = LOGS / f"{time.strftime('%Y%m%d-%H%M%S')}-{jid}-{kind}.log"
        env = {k: v for k, v in os.environ.items() if k.upper() not in ("PYTHONPATH", "PYTHONHOME")}
        env.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        self._err = open(self.log, "w", encoding="utf-8")
        self.proc = subprocess.Popen([str(python), "-u", str(SRC / "royale" / "sim_session.py"), *argv],
                                     cwd=str(SRC), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._err,
                                     env=env, creationflags=NO_WINDOW, text=True, encoding="utf-8", bufsize=1)
        self.status = "running"
        threading.Thread(target=self._read, daemon=True, name=f"job-{jid}").start()

    def _read(self):
        from royale import game_state
        for line in self.proc.stdout:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            kind = e.get("event")
            with self.lock:
                if kind == "frame":
                    self.frame = e                         # frames are many: only the newest is kept
                    continue
                self.seq += 1
                e["seq"] = self.seq
                if kind == "state":
                    self.state = e
                    game_state.HUB.publish(e["truth"])
                    game_state.HUB.publish(e["seat"], e.get("fidelity"))
                    continue                               # kept as the newest only, not in the event list
                self.events.append(e)
                if kind == "decision":
                    self.decisions.append(e)
                elif kind == "score":
                    self.score = e
                elif kind == "result":
                    self.result = e
                    self.results.append({k: e.get(k) for k in ("winner", "seconds", "towers", "replay")})
                elif kind == "battle":
                    self.battle = e
                elif kind == "error":
                    self.error = e.get("text")
                elif kind == "end":
                    self.status = "finished" if e.get("ok") else "failed"
        code = self.proc.wait()
        with self.lock:
            self.code = code
            self.ended = time.time()
            if self.status in ("running", "starting", "stopping"):
                self.status = "stopped" if self.status == "stopping" else ("finished" if code == 0 else "failed")
            if self.status == "failed" and not self.error:
                self.error = self._tail()
        self._err.close()

    def _tail(self, n=600):
        try:
            return self.log.read_text(encoding="utf-8", errors="replace")[-n:].strip() or None
        except OSError:
            return None

    def command(self, cmd, value=None):
        _choice(cmd, ("pause", "resume", "stop", "speed"), "command")
        row = {"cmd": cmd} if value is None else {"cmd": cmd, "value": value}
        try:
            self.proc.stdin.write(json.dumps(row) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            return False
        return True

    def stop(self, wait=4.0):
        if self.proc.poll() is not None:
            return True
        with self.lock:
            self.status = "stopping"
        self.command("stop")
        try:
            self.proc.stdin.close()                        # a closed pipe is a Stop too
        except OSError:
            pass
        try:
            self.proc.wait(wait)
        except subprocess.TimeoutExpired:
            kill_tree(self.proc.pid)
            try:
                self.proc.wait(3)
            except subprocess.TimeoutExpired:
                return False
        return True

    def view(self, since=0):
        with self.lock:
            return {"id": self.id, "kind": self.kind, "title": self.title, "status": self.status, "error": self.error,
                    "code": self.code, "started": self.started, "ended": self.ended, "argv": self.argv,
                    "log": str(self.log), "seq": self.seq, "battle": self.battle, "score": self.score,
                    "result": self.result, "results": list(self.results[-20:]),
                    "events": [e for e in self.events if e["seq"] > since],
                    "frame": self.frame, "state": self.state, "decisions": list(self.decisions)[-12:]}


def kill_tree(pid):
    """Ends one process and its children (only ours: the pid we started)."""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)
    else:
        try:
            os.kill(pid, 9)
        except OSError:
            pass


class Jobs:
    def __init__(self, python=None):
        self._python = python
        self._jobs = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    @property
    def python(self):
        if self._python:
            return Path(self._python)
        from royale.simulation import CRFORGE_PYTHON
        return CRFORGE_PYTHON

    def start(self, kind, options=None, title=""):
        options = dict(options or {})
        argv = build_argv(kind, options)
        if not self.python.is_file():
            raise JobError(f"CRForge's Python is not on this PC: {self.python}")
        with self._lock:
            busy = [j for j in self._jobs.values() if j.kind == "train" and j.proc.poll() is None]
            if kind == "train" and busy:
                raise JobError("a training run is already going: stop it first")
            jid = f"j{next(self._ids)}"
            self._jobs[jid] = Job(jid, kind, argv, self.python, title)
        return self._jobs[jid].view()

    def get(self, jid):
        j = self._jobs.get(jid)
        if j is None:
            raise JobError(f"no job {jid!r}")
        return j

    def poll(self, jid, since=0):
        return self.get(jid).view(int(since or 0))

    def command(self, jid, cmd, value=None):
        return {"ok": self.get(jid).command(cmd, value)}

    def stop(self, jid):
        return {"ok": self.get(jid).stop()}

    def list(self):
        return [{k: v for k, v in j.view(10**9).items() if k not in ("events", "frame", "state", "decisions")}
                for j in self._jobs.values()]

    def stop_all(self):
        for j in list(self._jobs.values()):
            j.stop(wait=2.0)


JOBS = Jobs()
atexit.register(JOBS.stop_all)                    # the app (or test server) ending ends our children
