"""The simulation process behind the Simulation screen: battles, self-play training and replays.

    python src/royale/sim_session.py watch  --engine cpp --policy board --opponent random --deck hog --opponent-deck native
    python src/royale/sim_session.py train  --engine cpp --deck hog --run my-run [--headless]
    python src/royale/sim_session.py replay --file replay.json

Events go out as one JSON object a line. Every "frame" event is the state of the battle being played, read from the
engine after it stepped: nothing is drawn that was not simulated. Commands come in one JSON object a line:
{"cmd": "pause" | "resume" | "stop"} or {"cmd": "speed", "value": 2.0} (0: as fast as it can).

It never talks to a phone or an emulator.
"""
import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

if __name__ == "__main__":
    sys.path[0] = str(Path(__file__).resolve().parents[1])

from royale import bridge, firstlight_sim, simulation as S  # noqa: E402

REPLAYS = Path.home() / ".CoC_Bot/royale_ai/sim_replays"
KEEP_REPLAYS = 200


class Control:
    """Pause, speed and stop, safe to set from the thread that reads the commands."""

    def __init__(self, speed=1.0):
        self.speed, self._stop = speed, threading.Event()
        self._go = threading.Event()
        self._go.set()
        self._due = None
        self.last = time.monotonic()                      # when the work last asked whether to go on

    def command(self, row):
        cmd = row.get("cmd")
        if cmd == "pause":
            self._go.clear()
        elif cmd == "resume":
            self._due = None
            self._go.set()
        elif cmd == "stop":
            self._stop.set()
            self._go.set()
        elif cmd == "speed":
            value = row.get("value")
            if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 100:
                self.speed, self._due = float(value), None

    def stopped(self):
        """True after Stop. While paused it waits here, so nothing is simulated."""
        self.last = time.monotonic()
        self._go.wait()
        self.last = time.monotonic()
        return self._stop.is_set()

    def paused(self):
        return not self._go.is_set()

    def beat(self, send, every=10.0):
        """Says every few seconds how long the work has not moved: the app tells a hang from a long step by it."""
        while not self._stop.wait(every):
            send({"event": "alive", "quiet": round(time.monotonic() - self.last, 1), "paused": self.paused()})

    def pace(self, seconds):
        """Waits until `seconds` of battle should have passed on screen."""
        if self.speed <= 0:
            return
        now = time.perf_counter()
        self._due = max(now, (self._due if self._due is not None else now) + seconds / self.speed)
        self._stop.wait(max(0.0, self._due - now))

    def listen(self, stream):
        """Follows the commands; the app closing its end is a Stop."""
        for line in stream:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                self.command(row)
        self.command({"cmd": "stop"})


def command_lines():
    """The lines of stdin. On Windows a thread that waits inside a read of a pipe freezes every library loaded
    meanwhile (its start-up asks about stdin), so the pipe is only read when something is in it."""
    if os.name != "nt":
        yield from sys.stdin
        return
    import ctypes
    import msvcrt
    from ctypes import wintypes
    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, wintypes.LPVOID,
                     ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID]
    handle, waiting, held = msvcrt.get_osfhandle(0), wintypes.DWORD(), b""
    while peek(handle, None, 0, None, ctypes.byref(waiting), None):
        if not waiting.value:
            time.sleep(0.03)
            continue
        *lines, held = (held + os.read(0, waiting.value)).split(bytes([10]))
        yield from lines


class Recorded:
    """One seat of a recorded battle, played again."""

    name = "replay"

    def __init__(self, actions, seat):
        self.todo = {a[0]: S.Play(*a[2:5]) for a in actions if a[1] == seat}
        self.fight = None

    @property
    def period(self):
        return self.fight.FRAME                           # whoever played it may have decided this often

    def __call__(self, view, rng):
        return self.todo.get(self.fight.tick)


def outcome(fight):
    return {"winner": fight.winner(), "tick": fight.tick, "seconds": round(fight.view(0).seconds, 2),
            "plays": list(fight.plays), "refused": list(fight.refused), "towers": S.spectate(fight)["towers"]}


def save_replay(fight, decks, seed, actions, names, folder=None):
    folder = Path(folder or REPLAYS)
    folder.mkdir(parents=True, exist_ok=True)
    row = {"schema": "sim-replay/1", "engine": fight.backend, "seed": seed, "decks": decks, "policies": names,
           "actions": actions, "outcome": outcome(fight), "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{fight.backend}-{seed}-{time.time_ns() % 1000000:06d}.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(row), encoding="utf-8")
    os.replace(temporary, path)
    if hasattr(fight, "replay_json"):                     # the same battle for CRForge's own window
        own = folder / "crforge"
        own.mkdir(exist_ok=True)
        (own / path.name).write_text(fight.replay_json(), encoding="utf-8")
    for kept in (folder, folder / "crforge"):
        for old in sorted(kept.glob("*.json"))[:-KEEP_REPLAYS]:
            old.unlink()
    return path


def load_replay(path):
    row = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(row, dict) or row.get("schema") != "sim-replay/1" or row.get("engine") not in S.BATTLES:
        raise ValueError("This file is not a simulation replay.")
    return row


def policy(name, checkpoint=None):
    if name in firstlight_sim.RELEASED:
        return firstlight_sim.policy(name, checkpoint)
    if name != "board":
        return S.policy(name)
    from royale.sim_train import START, TorchBoard
    return TorchBoard(checkpoint or START)


class Session:
    def __init__(self, control, send, replays=None):
        self.control, self.send, self.replays = control, send, replays
        self._shown, self.open = None, []
        self.observe = False                              # --observe: the Game Observer's states beside the frames
        self.observer = None

    def close(self):
        lock = getattr(self, "locked", None)
        if lock is not None:
            lock.unlink(missing_ok=True)
            if not any(lock.parent.iterdir()):            # it ended before its first round: the name is free again
                lock.parent.rmdir()
        for p in self.open:
            if hasattr(p, "close"):
                p.close()

    def frame(self, fight):
        state = S.spectate(fight)
        seconds = state["seconds"]
        if self._shown is not None and seconds > self._shown:
            self.control.pace(seconds - self._shown)
        self._shown = seconds
        self.send({"event": "frame", **state})
        if self.observe:
            if self.observer is None:
                from royale import game_state
                self.observer = game_state.Observer()
            event = self.observer.observe(fight)
            if event is not None:
                self.send(event)

    def decision(self, actions):
        def on_play(fight, seat, act, card, confidence):
            actions.append([fight.tick, seat, act.slot, act.x, act.y])
            x, y = (act.x, act.y) if seat == 0 else (S.WIDTH - 1 - act.x, S.HEIGHT - 1 - act.y)
            self.send({"event": "decision", "tick": fight.tick, "seat": seat, "card": card, "x": x, "y": y,
                       "confidence": confidence})
        return on_play

    def battle(self, engine, players, names, decks, seed, *, show=True, keep=True):
        self._shown, actions, self.observer = None, [], None
        self.send({"event": "battle", "engine": engine, "policies": names, "decks": decks, "seed": seed})
        fight = S.play(players, decks, seed, engine=engine, stop=self.control.stopped,
                       on_frame=self.frame if show else None, on_play=self.decision(actions))
        if fight is None or not fight.done:
            return None
        path = save_replay(fight, decks, seed, actions, names, self.replays) if keep else None
        self.send({"event": "result", **outcome(fight), "replay": str(path) if path else None})
        return fight

    def watch(self, args, decks):
        players = policy(args.policy, args.policy_checkpoint), policy(args.opponent, args.opponent_checkpoint)
        self.open += players
        for p, deck in zip(players, decks):
            if hasattr(p, "check_deck"):
                p.check_deck(deck)
        names, score = [p.name for p in players], [0, 0, 0]
        for n in range(args.battles):
            if self.control.stopped():
                break
            try:
                fight = self.battle(args.engine, players, names, decks, args.seed + n, show=not args.headless)
            except S.SimulationFault as error:
                self.send({"event": "fault", "text": str(error)})
                continue
            if fight is None:
                break
            won = fight.winner()
            score[2 if won is None else won] += 1
            self.send({"event": "score", "wins": score[0], "losses": score[1], "draws": score[2]})

    def replay(self, path):
        row = load_replay(path)
        players = [Recorded(row["actions"], seat) for seat in (0, 1)]

        def bind(fight):
            for p in players:
                p.fight = fight
        self._shown, self.observer = None, None
        self.send({"event": "battle", "engine": row["engine"], "policies": row["policies"], "decks": row["decks"],
                   "seed": row["seed"], "replay": str(path)})
        fight = S.play(players, row["decks"], row["seed"], engine=row["engine"], stop=self.control.stopped,
                       on_frame=self.frame, on_play=self.decision([]), bind=bind)
        if fight is None or not fight.done:
            return
        again = outcome(fight)
        self.send({"event": "result", **again, "replay": str(path),
                   "same_as_recorded": json.loads(json.dumps(again)) == row["outcome"]})

    def player(self, given):
        """"model|checkpoint" -> its policy, closed with the session."""
        kind, _, path = given.partition("|")
        p = policy(kind, path or None)
        p.kind = given
        self.open.append(p)
        return p

    def train(self, args, decks):
        from royale import sim_train
        home = args.home or sim_train.HOME
        resume = None
        if args.resume:
            resume = sim_train.newest(args.run, home)
            if resume is None:
                raise ValueError(f"There is nothing to go on from in {args.run}.")
            row = resume[1]
            policy_name, start, mode, title = row["model"], row["started_from"], row.get("mode", "mix"), row.get("title")
            deck, opponents, rivals = row["deck"], row["opponents"], row.get("rivals", [])
            scratch, held = row.get("scratch", False), row.get("held")
            if row["model"] != "board" and not Path(start).with_name("manifest.json").is_file():
                start = None                              # a released model, found by its name
        else:
            known = bridge.decks()
            policy_name, start, mode, title = args.policy, args.policy_checkpoint, args.mode, args.title
            rivals, scratch, held = list(args.rivals or ()), args.scratch, None
            if mode == "league":
                from royale import league
                deck = json.loads(args.setup.read_text(encoding="utf-8"))["deck"] if args.setup else decks[0]
                opponents, kept = league.decks()
                rivals, held = league.rivals(args.policy), {"model": league.held_model(args.policy), "decks": kept}
            elif args.setup:
                setup = json.loads(args.setup.read_text(encoding="utf-8"))
                deck, opponents = setup["deck"], setup["opponents"]
            else:
                names = args.opponents or [args.opponent_deck]
                missing = [n for n in names if n not in known]
                if missing:
                    raise ValueError(f"Unknown deck: {missing[0]}")
                deck, opponents = decks[0], {n: known[n] for n in names}
            if args.opponent and (args.opponent, args.opponent_checkpoint) != (args.policy, args.policy_checkpoint):
                rivals.append(f"{args.opponent}|{args.opponent_checkpoint or ''}")
        # A league's first rival is the model it starts from: that one is the trainer's own.
        base = f"{policy_name}|"
        rivals = [self.player(r) for r in (rivals if mode != "self" else ()) if mode != "league" or r != base or start]
        common = {"battles": args.battles, "start": start, "home": home, "seed": args.seed, "rivals": rivals,
                  "mode": mode, "title": title, "resume": resume, "scratch": scratch, "held": held}
        if not resume and sim_train.taken(args.run, home):
            raise ValueError(f"A training run named {args.run} already exists.")
        self.lock(Path(home) / args.run)
        if policy_name == "board":
            trainer = sim_train.Trainer(args.run, args.engine, deck, opponents, **common)
        else:
            trainer = sim_train.FirstLightTrainer(args.run, args.engine, deck, opponents, key=policy_name, **common)
        self.open.append(trainer)
        self.send({"event": "training", "run": args.run, "engine": args.engine, "device": trainer.policy.device,
                   "model": policy_name, "against": ", ".join(r.name for r in rivals) or None, "mode": mode,
                   "title": trainer.title, "deck": deck, "opponents": opponents, "iteration": trainer.iteration,
                   "totals": trainer.totals, "parallel": args.battles, "parent": str(trainer.parent),
                   "rounds": args.iterations if not args.minutes else None, "minutes": args.minutes,
                   "scratch": scratch})
        skipped = dict(trainer.skipped)
        if trainer.league:
            skipped.update(trainer.league.unreadable)
            for rival, decks in trainer.league.skipped.items():
                for name, why in decks.items():
                    skipped.setdefault(f"{rival} Â· {name}", why)
        if skipped:                                       # told, never hidden: these battles are not played
            self.send({"event": "skipped", "count": len(skipped),
                       "rows": [f"{k}: {v}" for k, v in sorted(skipped.items())][:40]})
        names, mirror, file = ["training", "training"], None, None
        if args.mirror:
            from royale import crforge_view
            mirror = crforge_view.Mirror(self.send, keep=lambda *battle: save_replay(*battle, self.replays))
            self.open.append(mirror)
        last = trainer.iteration + args.iterations
        ends = time.monotonic() + 60 * args.minutes if args.minutes else None

        def over():
            return trainer.iteration >= last or (ends is not None and time.monotonic() >= ends)
        while not over() and not self.control.stopped():
            self.fit(trainer)
            self._shown, watch = None, {"stop": self.control.stopped, "mirror": mirror}
            if not args.headless and mirror is None:
                self.send({"event": "battle", "engine": args.engine, "policies": names, "decks": None, "seed": None})
                watch.update(on_frame=self.frame, on_play=self.decision([]))
            self.send({"event": "status", "text": "playing"})
            stats = trainer.iterate(**watch, on_update=lambda: self.send({"event": "status", "text": "learning"}))
            if stats is None:
                break
            evaluation = None
            if trainer.iteration % args.evaluate_every == 0 or over():
                self.send({"event": "status", "text": "evaluating"})
                evaluation = sim_train.score(trainer.policy, trainer.start,
                                             [(deck, d) for d in trainer.opponents.values()] if trainer.plays_both() else
                                             [(deck, deck)], range(args.evaluate_seeds),
                                             args.engine, self.control.stopped, max(8, trainer.battles))
                trainer.rest()
            self.send({"event": "status", "text": "saving"})
            folder = trainer.checkpoint(stats, evaluation)
            file = sim_train.publish(folder, args.models)
            best = evaluation and sim_train.best([c for c in sim_train.checkpoints(home) if c["run"] == args.run])
            if best and best["iteration"] == trainer.iteration:
                sim_train.publish(folder, args.models, "best")
            self.send({"event": "iteration", **stats, "evaluation": evaluation, "checkpoint": str(folder),
                       "file": str(file), "parallel": trainer.battles,
                       "league": trainer.league.record if trainer.league else None})

    def lock(self, folder):
        """One training of a run at a time, also from a second copy of the app."""
        try:
            import psutil as _psutil
        except ImportError:
            _psutil = None
        folder.mkdir(parents=True, exist_ok=True)
        lock = folder / "training.lock"
        try:
            other = int(lock.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            other = None
        if other and other != os.getpid() and _psutil is not None and _psutil.pid_exists(other):
            try:
                alive = "sim_session" in " ".join(_psutil.Process(other).cmdline())
            except (_psutil.Error, OSError):
                alive = False
            if alive:
                raise ValueError(f"{folder.name} is being trained already (process {other}).")
        lock.write_text(str(os.getpid()), encoding="utf-8")
        self.locked = lock

    def fit(self, trainer):
        """Fewer battles at once while the PC is short of memory."""
        from royale import resources
        free = resources.free_gb()
        if free is not None and free < resources.LOW_GB and trainer.battles > 2:
            trainer.battles = max(2, trainer.battles // 2)
            self.send({"event": "memory", "free": round(free, 1), "parallel": trainer.battles})

    def compare(self, args, decks):
        """A trained model and the one it started from, each against rivals its training did not use: same battles."""
        from royale import sim_train
        folder = Path(args.checkpoint).parent
        row = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        start = row["started_from"]
        if row["model"] != "board" and not Path(start).with_name("manifest.json").is_file():
            start = ""
        new = self.player(f"{row['model']}|{args.checkpoint}")
        old = self.player(f"{row['model']}|{start}")
        known = bridge.decks()
        held = row.get("held") or {}
        names = args.opponents or list(held.get("decks") or row["opponents"])
        theirs = {n: (held.get("decks") or {}).get(n) or row["opponents"].get(n) or known[n] for n in names}
        rivals = args.rivals or ([f"{held['model']}|"] if held else [])
        rows = []

        def measure(label, candidate, rival, pairs):
            def told(done, of):
                self.send({"event": "progress", "what": label, "done": done, "of": of})
            told(0, len(pairs) * args.seeds * 2)
            return sim_train.score(candidate, rival, pairs, range(args.seeds), row["engine"], self.control.stopped, 16,
                                   told)
        result = measure("original", new, old, [(row["deck"], row["deck"])])
        if result is None:
            return
        rows.append({"rival": old.name, "what": "original", "new": result})
        used = {r.partition("|")[0] for r in row.get("rivals", ())} | {row["model"]}
        for given in rivals:
            rival = self.player(given)
            pairs, skipped = [], {}
            for name, d in theirs.items():
                why = (firstlight_sim.match_problem(rival, d, row["deck"]) or
                       firstlight_sim.match_problem(new, row["deck"], d))
                if why:
                    skipped[name] = why
                else:
                    pairs.append((row["deck"], d))
            if skipped:
                self.send({"event": "skipped", "count": len(skipped), "rows": [f"{rival.name} Â· {k}: {v}"
                                                                               for k, v in skipped.items()]})
            if not pairs:
                rows.append({"rival": rival.name, "what": "skipped", "skipped": skipped})
                continue
            results = [measure(rival.name, p, rival, pairs) for p in (new, old)]
            if None in results:
                return
            rows.append({"rival": rival.name, "what": "used" if given.partition("|")[0] in used else "independent",
                         "new": results[0], "old": results[1]})
        out = {"schema": "sim-comparison/1", "decks": names, "seeds": args.seeds, "rows": rows,
               "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
        temporary = folder / "comparison.tmp"
        temporary.write_text(json.dumps(out, indent=1), encoding="utf-8")
        os.replace(temporary, folder / "comparison.json")
        self.send({"event": "comparison", **out})


def parse(argv=None):
    parser = argparse.ArgumentParser(prog="royale.sim_session")
    sub = parser.add_subparsers(dest="job", required=True)
    w, t, r, c = (sub.add_parser(n) for n in ("watch", "train", "replay", "compare"))
    for p in (w, t):
        p.add_argument("--engine", choices=tuple(S.BATTLES), required=True)
        p.add_argument("--deck", default="hog")
        p.add_argument("--opponent-deck", default="hog")
        p.add_argument("--policy-checkpoint")
        p.add_argument("--seed", type=int, default=0)
        p.add_argument("--headless", action="store_true")
    for side in ("policy", "opponent"):
        w.add_argument(f"--{side}", choices=("board", "random", "wait", *firstlight_sim.RELEASED), default="board")
    t.add_argument("--policy", choices=("board", *firstlight_sim.RELEASED), default="board", help="the one that learns")
    t.add_argument("--opponent", choices=("board", "random", "wait", *firstlight_sim.RELEASED),
                   help="plays a third of the battles against it (without: the one it started as)")
    for p in (w, t):
        p.add_argument("--opponent-checkpoint")
    w.add_argument("--battles", type=int, default=1)
    t.add_argument("--run", required=True)
    t.add_argument("--mode", choices=("self", "frozen", "mix", "league"), default="mix")
    t.add_argument("--scratch", action="store_true", help="learns from nothing: none of the starting weights is kept")
    t.add_argument("--title", default="", help="the name its user gave the new model")
    t.add_argument("--resume", action="store_true", help="goes on with the run of this name")
    c.add_argument("--checkpoint", required=True)
    c.add_argument("--seeds", type=int, default=5)
    for p in (t, c):
        p.add_argument("--opponents", nargs="*", help="the rivals' decks")
        p.add_argument("--rivals", nargs="*", help='models as "name" or "name|checkpoint"')
    t.add_argument("--battles", type=int)
    t.add_argument("--minutes", type=float, help="no new round after this long")
    t.add_argument("--mirror", action="store_true", help="one battle of each round can be followed in CRForge's window")
    t.add_argument("--setup", type=Path, help='the decks: {"deck": [...], "opponents": {name: [...]}}')
    t.add_argument("--models", help="where the finished model's file goes")
    t.add_argument("--iterations", type=int, default=100000)
    t.add_argument("--evaluate-every", type=int, default=10)
    t.add_argument("--evaluate-seeds", type=int, default=10)
    t.add_argument("--home")
    r.add_argument("--file", type=Path, required=True)
    for p in (w, r):
        p.add_argument("--observe", action="store_true",
                       help="also send the Game Observer's full state and the seat view's fidelity (simulator only)")
    for p in (w, t, r, c):
        p.add_argument("--speed", type=float, default=1.0)
    args = parser.parse_args(argv)
    if args.job == "train" and (not args.run.replace("-", "").replace("_", "").isalnum()):
        parser.error("a run's name holds letters, digits, - and _ only")
    if args.job == "train" and args.battles is None:
        args.battles = 16 if args.policy == "board" else 8
    if args.job == "train" and min(args.battles, args.iterations, args.evaluate_every, args.evaluate_seeds) < 1:
        parser.error("these numbers start at 1")
    return args


def run(args, control, send, replays=None):
    """-> the exit code. Always ends with one "end" event."""
    session = Session(control, send, replays)
    session.observe = bool(getattr(args, "observe", False))
    try:
        if args.job == "replay":
            session.replay(args.file)
        elif args.job == "compare":
            session.compare(args, None)
        else:
            known = bridge.decks()
            missing = [d for d in (args.deck, args.opponent_deck) if d not in known]
            if missing:
                raise ValueError(f"Unknown deck: {missing[0]}")
            getattr(session, args.job)(args, [known[args.deck], known[args.opponent_deck]])
    except Exception as error:      # whatever it is (the engine's Java errors too), the screen is told what ended it
        send({"event": "error", "kind": type(error).__name__, "text": str(error)})
        send({"event": "end", "ok": False})
        return 1
    finally:
        session.close()
    send({"event": "end", "ok": True})
    return 0


def main(argv=None):
    args = parse(argv)
    control = Control(args.speed)
    threading.Thread(target=control.listen, args=(command_lines(),), daemon=True).start()
    out, said = sys.stdout, threading.Lock()
    sys.stdout = sys.stderr                               # only events go to the app

    def send(event):
        with said:                                        # the heartbeat speaks from its own thread
            out.write(json.dumps(event) + "\n")
            out.flush()
    if args.job in ("train", "compare"):
        threading.Thread(target=control.beat, args=(send,), daemon=True, name="heartbeat").start()
    return run(args, control, send)


if __name__ == "__main__":
    from royale import sim_session                        # the module itself, not a second copy named __main__
    os._exit(sim_session.main())
