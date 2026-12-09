"""CRForge's own visualizer, and the models playing in it.

The window is CRForge's, unchanged: playing both sides by hand, replays, stepping, overlays. A battle of the models is
shown by the same window: two of its classes are stood in for (crforge_java), so at every decision it asks this process,
which reads what each seat is shown exactly as it does in battles without a picture, and answers with the models' plays.

    python src/royale/crforge_view.py --seat0 human --seat1 everlight --deck0 '["knight:hero", ...]' --deck1 '[...]'

Events go out as one JSON object a line: "ready" names the file the visualizer is started with.
"""
import argparse
import hashlib
import json
import os
import random
import secrets
import shutil
import socket
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __name__ == "__main__":
    sys.path[0] = str(Path(__file__).resolve().parents[1])

from royale import simulation as S  # noqa: E402

JAVA_SOURCES = Path(__file__).resolve().parent / "crforge_java"
HOME = Path.home() / ".CoC_Bot/royale_ai/crforge_view"
WAIT_SECONDS = 120                                    # for the visualizer to call


def libraries():
    return S.CRFORGE / "desktop/build/install/desktop/lib"


def java(name="java"):
    """The Java on this PC, or None."""
    home = os.environ.get("JAVA_HOME")
    for folder in [Path(home) / "bin"] if home else []:
        if (folder / f"{name}.exe").is_file():
            return folder / f"{name}.exe"
    found = shutil.which(name)
    if found:
        return Path(found)
    kept = sorted(Path("C:/Program Files/Eclipse Adoptium").glob(f"*/bin/{name}.exe"))
    return kept[-1] if kept else None


def problem():
    """Why CRForge's visualizer cannot be opened here, or ""."""
    if not any(libraries().glob("*.jar")):
        return f"CRForge's visualizer is not built: run  gradlew :desktop:installDist  in {S.CRFORGE}"
    if S.crforge_tables() is None:
        return "CRForge's game tables are not on this PC"
    return "" if java() else "Java is not on this PC"


# CRForge's window waited for the models at every decision, and at a speed they could not keep up with each picture took
# longer than the one before: it stood still. A step its engine could not finish also stopped it, without a word to the
# app. These two of its classes are compiled again with that mended; CRForge's own files are read and left as they are.
SCREEN, SESSION = "screen/DebugGameScreen.java", "battle/BattleSession.java"
PATCHES = {
    SESSION: (
        # asked first, so the models' process is told of every end
        ("    return battle.getBattle().getMode().isOver() || (model != null && model.live().done());",
         "    return (model != null && model.live().done()) || battle.getBattle().getMode().isOver();"),
        ("        if (model.atDecision()) {\n          tell(model.act());",
         "        if (model.atDecision()) {\n          if (!model.ready()) {\n            return false;\n          }\n"
         "          tell(model.act());"),
        ('      say("battle stopped on tick " + tick() + ", " + halted',
         '      Remote.say("halted", "tick " + tick() + ": " + halted);\n'
         '      say("battle stopped on tick " + tick() + ", " + halted'),
        ('      say("battle stopped on tick " + tick() + ", " + reason',
         '      Remote.say("halted", "tick " + tick() + ": " + reason);\n'
         '      say("battle stopped on tick " + tick() + ", " + reason')),
    SCREEN: (
        ("        accumulator += delta * simSpeed;",
         "        accumulator = Math.min(accumulator + delta * simSpeed, 0.25f * Math.max(1f, simSpeed));"),
        ("          if (!stepped) {\n            logLatestMessage();\n            accumulator = 0f;",
         "          if (!stepped) {\n            if (session.getHalted() != null || session.isOver()) {\n"
         "              logLatestMessage();\n              accumulator = 0f;\n            } else {\n"
         "              accumulator += STEP_SECONDS;\n            }"),
        ("  @Override\n  public void show() {\n",
         "  private void remote(String command) {\n"
         "    String[] words = command.split(\" \");\n"
         "    switch (words[0]) {\n"
         "      case \"restart\" -> resetBattle();\n"
         "      case \"pause\" -> paused = true;\n"
         "      case \"resume\" -> paused = false;\n"
         "      case \"speed\" -> {\n        simSpeed = 1f;\n        adjustSpeed(Float.parseFloat(words[1]));\n      }\n"
         "      default -> log.warn(\"unknown command: {}\", command);\n    }\n  }\n\n"
         "  @Override\n  public void show() {\n    org.crforge.desktop.battle.Remote.listen(this::remote);\n")),
}


def patched():
    """{path: source} CRForge's classes, mended."""
    out = {}
    for path, changes in PATCHES.items():
        text = (S.CRFORGE / "desktop/src/main/java/org/crforge/desktop" / path).read_text(encoding="utf-8")
        for old, new in changes:
            if text.count(old) != 1:
                raise S.EngineUnavailable(f"this version of CRForge is not the one Clash Farmer knows ({path})")
            text = text.replace(old, new)
        out[path] = text
    return out


def lombok():
    """CRForge's sources are compiled with it. It lies where CRForge's own build put it."""
    found = sorted((Path.home() / ".gradle/caches/modules-2/files-2.1/org.projectlombok/lombok").glob("*/*/lombok-*.jar"))
    found = [p for p in found if "sources" not in p.name]
    if not found:
        raise S.EngineUnavailable(f"Lombok is missing: run  gradlew :desktop:installDist  in {S.CRFORGE}")
    return found[-1]


def classes():
    """The stand-in and mended classes, compiled once for this CRForge."""
    sources, mended = sorted(JAVA_SOURCES.glob("*.java")), patched()
    jars = sorted(p for p in libraries().glob("*.jar"))
    key = hashlib.sha256(b"".join(p.read_bytes() for p in sources) + "".join(mended.values()).encode() +
                         "".join(f"{p.name}{p.stat().st_size}" for p in jars).encode()).hexdigest()[:16]
    folder = HOME / key
    if (folder / "done").is_file():
        return folder
    compiler = java("javac")
    if compiler is None:
        raise S.EngineUnavailable("showing the models in CRForge's window needs a Java development kit (javac)")
    folder.mkdir(parents=True, exist_ok=True)
    for path, text in mended.items():
        copy = folder / "src" / Path(path).name
        copy.parent.mkdir(exist_ok=True)
        copy.write_text(text, encoding="utf-8")
        sources.append(copy)
    made = subprocess.run([str(compiler), "-encoding", "UTF-8", "-nowarn", "-d", str(folder),
                           "-processorpath", str(lombok()), "-cp",
                           os.pathsep.join((str(libraries() / "*"), str(lombok()))), *map(str, sources)],
                          capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if made.returncode:
        raise S.EngineUnavailable(f"CRForge's window cannot show the models: {made.stderr.strip()[-400:]}")
    (folder / "done").touch()
    return folder


def command(arguments=(), models=False):
    """The command that opens CRForge's window."""
    tables = S.crforge_tables()
    path = os.pathsep.join(([str(classes())] if models else []) + [str(libraries() / "*")])
    return [str(java()), "-Xmx1g", f"-Dcrforge.tablesRoot={tables.parent}", f"-Dcrforge.dataVersion={tables.name}",
            f"-Dcrforge.lockVersion={tables.name}", "-cp", path, "org.crforge.desktop.DesktopLauncher",
            *map(str, arguments)]


class Shown(S.CRForgeBattle):
    """The battle in the visualizer's window, as its two seats are shown it."""

    def __init__(self):
        self.v = self._vector(1)
        self.s, self.i, self.fault, self.done = self.v.schema, 0, None, False
        self.first, self.plays, self.refused = ({}, {}), [0, 0], [0, 0]
        self.obs = self.masks = None

    def _mine(self):
        pass

    @property
    def tick(self):
        return int(self.s.field(self.obs[0], "tick"))

    def step(self, plays, ticks=None):
        raise RuntimeError("the visualizer steps this battle")

    def crowns(self):
        return [int(self.s.field(self.obs[seat], "crowns")) for seat in (0, 1)]


class Server:
    """Answers the visualizer: one connection, any number of battles."""

    def __init__(self, policies, send):
        import numpy
        self.np, self.policies, self.send = numpy, policies, send
        self.fight, self.players, self.rngs = None, None, None
        self.schema = S.CRForgeBattle._vector(1).schema
        self.ints, self.actions = self.schema.seat_ints, self.schema.actions
        self.seat_bytes = 4 * self.ints + self.actions
        self.pool = ThreadPoolExecutor(2, "seat")

    def state(self, data):
        np, obs, masks = self.np, [], []
        for seat in (0, 1):
            part = data[seat * self.seat_bytes:(seat + 1) * self.seat_bytes]
            obs.append(np.frombuffer(part, "<i4", self.ints))
            masks.append(np.frombuffer(part, np.uint8, self.actions, 4 * self.ints))
        return obs, masks

    def begin(self):
        for p in {id(p): p for p in self.policies if hasattr(p, "forget")}.values():
            p.forget()
        self.players = [p.begin(self.fight, seat) if hasattr(p, "begin") else p
                        for seat, p in enumerate(self.policies)]
        self.rngs = [random.Random(secrets.randbits(32)) for _ in (0, 1)]

    def decide(self, seat):
        s, player = self.schema, self.players[seat]
        if player is None or self.fight.tick % (getattr(player, "period", None) or self.fight.DECISION):
            return s.wait
        view = self.fight.view(seat)
        act = player(view, self.rngs[seat])
        if act is None:
            return s.wait
        self.send({"event": "decision", "seat": seat, "tick": self.fight.tick, "card": S.played_card(view, act)})
        return s.play(act.slot, act.x, act.y) if act.slot < s.hand_slots else s.ability(act.slot - s.hand_slots)

    def answer(self):
        """Both seats at once: each has its own network, in its own process."""
        return list(self.pool.map(self.decide, (0, 1)))

    def serve(self, stream):
        def read(count):
            try:
                data = stream.read(count)
            except ConnectionError:                       # the window was closed
                return None
            return data if len(data) == count else None
        while True:
            kind = read(1)
            data = read(2 * self.seat_bytes) if kind else None
            if data is None:
                return
            if kind == b"R":
                self.fight = Shown()
            self.fight.obs, self.fight.masks = self.state(data)
            if kind == b"R":
                self.begin()
                self.send({"event": "battle"})
            elif kind == b"D":
                stream.write(b"".join(int(a).to_bytes(4, "big", signed=True) for a in self.answer()))
                try:
                    stream.flush()
                except ConnectionError:
                    return
            else:
                crowns = self.fight.crowns()
                result = int(self.schema.field(self.fight.obs[0], "result"))
                self.send({"event": "result", "crowns": crowns, "result": result})


class Mirror:
    """A battle being trained on, in CRForge's own window.

    The window plays the battle itself, from the same decks and seed, with the plays the training made: CRForge's battles
    go the same way every time, and each look of the window's is held against the training's. The training never waits
    for the window; the window waits for the training.
    """

    def __init__(self, send, keep=None):
        self.send, self.keep, self.turn, self.now, self.number = send, keep, threading.Condition(), None, 0
        self.token, self.schema = secrets.token_hex(16), S.CRForgeBattle._vector(1).schema
        self.listener = socket.create_server(("127.0.0.1", 0))
        HOME.mkdir(parents=True, exist_ok=True)
        self.file = HOME / f"training-{os.getpid()}.json"
        threading.Thread(target=self._accept, daemon=True, name="mirror").start()

    def close(self):
        self.listener.close()
        self.file.unlink(missing_ok=True)

    # -------------------------------------------------------- what the training did
    def begin(self, decks, seed, names):
        rows = [S.CRForgeBattle.deck(d) for d in decks]
        self.number += 1
        battle = {"setup": {"seed": seed, "decks": [list(map(str, r[0])) for r in rows],
                            "slots": [list(map(int, r[1])) for r in rows], "towers": [str(r[2]) for r in rows]},
                  "decks": decks, "seed": seed, "names": names, "number": self.number, "acts": {}, "looks": {},
                  "plays": [], "upto": -1, "over": False, "differs": False}
        with self.turn:
            self.now = battle
            self.turn.notify_all()
        given, arguments = settings(decks, [True, True], self.listener.getsockname()[1], self.token)
        self.file.write_text(json.dumps({**given, "follow": True}), encoding="utf-8")
        self.send({"event": "mirror", "number": self.number, "names": names, "decks": decks,
                   "command": command(["--model", self.file, "--seed", 0, *arguments], True)})

    @staticmethod
    def look(obs):
        return hashlib.blake2b(b"".join(o.astype("<i4").tobytes() for o in obs), digest_size=8).digest()

    def step(self, fight, plays):
        """Asked before the training's battle goes on."""
        s, tick, acts = self.schema, fight.tick, []
        for seat, p in enumerate(plays):
            acts.append(s.wait if p is None else s.play(p.slot, p.x, p.y) if p.slot < s.hand_slots else
                        s.ability(p.slot - s.hand_slots))
            if p is not None:
                self.now["plays"].append([tick, seat, p.slot, p.x, p.y])
        look = self.look(fight.obs)
        with self.turn:
            self.now["acts"][tick], self.now["looks"][tick], self.now["upto"] = acts, look, tick
            self.turn.notify_all()

    def end(self, fight):
        battle = self.now
        with self.turn:
            battle["over"] = True
            self.turn.notify_all()
        if self.keep and not fight.fault:
            self.keep(fight, battle["decks"], battle["seed"], battle["plays"], battle["names"])

    # -------------------------------------------------------- the window
    def _accept(self):
        while True:
            try:
                connection, _ = self.listener.accept()
            except OSError:                               # closed: the training is over
                return
            threading.Thread(target=self._follow, args=(connection,), daemon=True, name="mirror").start()

    def _follow(self, connection):
        try:
            with connection, connection.makefile("rwb") as stream:
                if stream.read(len(self.token)) == self.token.encode():
                    self._answer(stream)
        except OSError:                                   # the window was closed
            pass

    def _answer(self, stream):
        import numpy as np
        seat_bytes = 4 * self.schema.seat_ints + self.schema.actions
        shown, checked = None, 0
        while kind := stream.read(1):
            if kind == b"B":                              # which battle? the newest
                with self.turn:
                    self.turn.wait_for(lambda: self.now is not None)
                    shown, checked = self.now, 0
                text = json.dumps(shown["setup"]).encode()
                stream.write(len(text).to_bytes(4, "big") + text)
                stream.flush()
                continue
            data = stream.read(2 * seat_bytes)
            if len(data) < 2 * seat_bytes:
                return
            if kind == b"E" and shown is not None:
                self.send({"event": "mirror_end", "number": shown["number"], "checked": checked,
                           "same": not shown["differs"]})
            if kind != b"D" or shown is None:
                continue
            obs = [np.frombuffer(data, "<i4", self.schema.seat_ints, seat * seat_bytes) for seat in (0, 1)]
            tick = int(self.schema.field(obs[0], "tick"))
            with self.turn:
                self.turn.wait_for(lambda: shown is not self.now or shown["over"] or tick <= shown["upto"])
                acts, look = shown["acts"].get(tick, (self.schema.wait,) * 2), shown["looks"].get(tick)
            checked += look is not None
            if look is not None and look != self.look(obs) and not shown["differs"]:
                shown["differs"] = True
                self.send({"event": "mirror_differs", "number": shown["number"], "tick": tick})
            stream.write(b"".join(int(a).to_bytes(4, "big", signed=True) for a in acts))
            stream.flush()


def settings(decks, policies, port, token):
    """-> (what the stand-in classes read, the visualizer's own arguments)."""
    rows = [S.CRForgeBattle.deck(d) for d in decks]
    schema = S.CRForgeBattle._vector(1).schema
    side = 1 if policies[1] is not None else 0            # the side the visualizer calls the model's
    arguments = ["--model-side", str(side)]
    for name, (cards, slots, _) in (("model", rows[side]), ("my", rows[1 - side])):
        arguments += [f"--{name}-deck", ",".join(cards), f"--{name}-slots", ",".join(map(str, slots))]
    return {"port": port, "token": token, "both": None not in policies, "by_hand": policies == [None, None], "towers": [r[2] for r in rows],
            "data_version": S.crforge_tables().name, "name": "Clash Farmer",
            "sizes": [schema.seat_ints, schema.actions]}, arguments


def run(args, send, start=None):
    from royale.sim_session import policy
    decks = [json.loads(args.deck0), json.loads(args.deck1)]
    policies, opened = [], []
    try:
        from royale.firstlight_sim import match_problem
        for seat, (name, checkpoint, deck) in enumerate(zip((args.seat0, args.seat1), (args.checkpoint0, args.checkpoint1),
                                                            decks)):
            p = None if name == "human" else policy(name, checkpoint)
            why = match_problem(p, deck, decks[1 - seat]) if p is not None else ""
            if why:                                       # before CRForge starts: the battle would stop on its first sight
                raise ValueError(why)
            policies.append(p)
        token = secrets.token_hex(16)
        with socket.create_server(("127.0.0.1", 0)) as listener:
            listener.settimeout(WAIT_SECONDS)
            given, arguments = settings(decks, policies, listener.getsockname()[1], token)
            for p in policies:
                if hasattr(p, "ask"):
                    opened.append(p)
                    p.ask({"op": "forget"})               # its process starts now, not at the first decision
            HOME.mkdir(parents=True, exist_ok=True)
            file = HOME / f"battle-{os.getpid()}.json"
            file.write_text(json.dumps(given), encoding="utf-8")
            try:
                send({"event": "ready", "command": command(["--model", file, "--seed", args.seed, *arguments], True)})
                connection, _ = listener.accept()
                with connection, connection.makefile("rwb") as stream:
                    if stream.read(len(token)) != token.encode():
                        raise PermissionError("not the visualizer this battle was opened for")
                    Server(policies, send).serve(stream)
            finally:
                file.unlink(missing_ok=True)
    except Exception as error:                            # whatever it is, the screen is told what ended it
        import traceback
        traceback.print_exc()
        send({"event": "error", "text": str(error)})
        return 1
    finally:
        for p in opened:
            p.close()
    send({"event": "end"})
    return 0


def parse(argv=None):
    from royale import firstlight_sim
    models = ("human", "board", "random", "wait", *firstlight_sim.RELEASED)
    parser = argparse.ArgumentParser(description=__doc__)
    for seat in (0, 1):
        parser.add_argument(f"--seat{seat}", choices=models, required=True)
        parser.add_argument(f"--checkpoint{seat}")
        parser.add_argument(f"--deck{seat}", required=True, help="a JSON list")
    parser.add_argument("--seed", type=int, default=0)
    return parser.parse_args(argv)


def main(argv=None):
    args, out = parse(argv), sys.stdout
    sys.stdout = sys.stderr
    lock = threading.Lock()

    def send(event):
        with lock:
            out.write(json.dumps(event) + "\n")
            out.flush()
    return run(args, send)


if __name__ == "__main__":
    from royale import crforge_view                       # the module itself, not a second copy named __main__
    os._exit(crforge_view.main())
