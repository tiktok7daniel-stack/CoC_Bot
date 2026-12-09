"""FirstLight V4 and Everlight (Apache-2.0) playing in the simulator.

Two parts. FirstLight is the policy the simulator asks; it sends what its seat sees (CRForgeBattle.seat_state) to a
process of its own, because the two releases are two versions of one Python package. That process (main, below) writes
FirstLight's own fair observation from it and asks the network.

What the observation holds is what CRForge shows a player: nothing is filled in for what it does not show. The enemy's
deck, hand and elixir are never sent. Left unknown, as FirstLight's contract allows: attack phases, the enemy's
abilities and what caused an effect. Units of one card that appeared together are one group.
"""
import argparse
import functools
import gc
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from collections import Counter, deque
from collections.abc import Sequence
from pathlib import Path

DELAY = 20                 # CRForge's, and the one Everlight learned with. FirstLight V4 learned with none.
FIRST_TICK, PERIOD = 90, 5
WARMUP_SECONDS = 180
ANSWER_SECONDS, LEARN_SECONDS = 60, 1800       # a network that has not answered by then is ended, and said so
RULES = hashlib.sha256(b"crforge").hexdigest()


# Every checkpoint is the released file, byte for byte, or it is not played.
RELEASED = {
    "everlight": "39e3a6e9929227aea0ad9841c5aa050ac10fa0061b8aa969708331a0f73adf12",
    "general": "2fb7a94fa5df0f12bd72433874487bc7d84a4efb2a6dac827d7adff0a5eef083",
    "il": "aafeb446fde7586d8815a5fcb98b024c67236e45927f6ce05c3fd4c54522d729",
    "active-il": "769ead4de0bb77a799ebb28d0baa44b221e9b2620a83cc6b4bc96a011b777594",
    "hog-specialist-1": "aa4e9f7ae3bd975cf112f73744255ca36ff1ef3aadc411754ae66c11aad96628",
    "hog-specialist-2": "dcd4f272f7c2277c32a6008a489d2995bf4d507a80053ac04140673d43976186",
    "royalefish-hog": "3f1ddb5d1947a1d290f8cf418e0d6a38daa9bc1f8d669d529ed17f1d9eeb94bc",
    "royalefish-general": "fd756235ec2583f67672efd299091392713fbac4d506c6f3c8d5be6f55af781c",
}
# RoyaleFish (Apache-2.0) is FirstLight V4 trained further, on rules 16.635. Its author allows no use against the real
# game, so these two play and train in the simulator only.
ROYALEFISH = Path(os.environ.get("CLASH_FARMER_ROYALEFISH", "C:/AI/External-Survey/RoyaleFish"))
ROYALEFISH_MODELS = {"royalefish-hog": ("RoyaleFish Hog 2.6 v1881", "models/A-hog26-v1881.pt"),
                     "royalefish-general": ("RoyaleFish General v275", "models/B-general-v275.pt")}
HOG_ONLY = ("hog-specialist-1", "hog-specialist-2", "royalefish-hog")


def available():
    """[{key, name, checkpoint, runtime, hog_only, why}], `why` telling what is missing here, or ""."""
    from royale import model_manager as M
    from royale.simulation import CRFORGE_PYTHON
    out, known = [], {m.key: m for m in M.models()}
    for key in RELEASED:
        if key in ROYALEFISH_MODELS:
            name, relative = ROYALEFISH_MODELS[key]
            runtime, checkpoint = M.FIRSTLIGHT / "runtime/royalefish-16635", ROYALEFISH / relative
        else:
            runtime = M.EVERLIGHT_RUNTIME if key == "everlight" else M.FIRSTLIGHT / "upstream/firstlight"
            name, checkpoint = known[key].name, known[key].checkpoint
        missing = next((p for p in (checkpoint, runtime / "native_runner/contracts.py", CRFORGE_PYTHON)
                        if not Path(p).is_file()), None)
        out.append({"key": key, "name": name, "checkpoint": checkpoint, "runtime": runtime,
                    "hog_only": key in HOG_ONLY, "why": f"missing: {missing}" if missing else ""})
    return out


def policy(key, checkpoint=None):
    """The released model, or one trained here from it (its manifest lies beside it and says so)."""
    from royale.simulation import CRFORGE_PYTHON
    row = next((r for r in available() if r["key"] == key), None)
    if row is None:
        raise ValueError(f"Unknown model: {key}")
    if row["why"]:
        raise ValueError(f"{row['name']}: {row['why']}")
    sha256 = RELEASED[key]
    if checkpoint:
        manifest = json.loads(Path(checkpoint).with_name("manifest.json").read_text(encoding="utf-8"))
        if manifest.get("model") != key:
            raise ValueError(f"This checkpoint was not trained from {row['name']}.")
        sha256 = manifest["sha256"]
    return FirstLight(key, CRFORGE_PYTHON, row["runtime"], checkpoint or row["checkpoint"], sha256)


CARDS_CACHE = Path.home() / ".CoC_Bot/royale_ai/cards_known"


def runtime_stamp(runtime):
    """What a FirstLight's code and tables are, by the size and time of each file (about 40 ms)."""
    stamp = hashlib.sha256(str(Path(runtime).resolve()).encode())
    for folder, inner, files in sorted(os.walk(Path(runtime) / "native_runner")):
        inner[:] = sorted(d for d in inner if d != "__pycache__")
        for name in sorted(files):
            info = os.stat(os.path.join(folder, name))
            stamp.update(f"{folder}/{name}:{info.st_size}:{info.st_mtime_ns};".encode())
    return stamp.hexdigest()[:24]


@functools.lru_cache(maxsize=None)
def cards_known(python, runtime):
    """{card: (as a hero, as an evolution)} that the models of this FirstLight know. Asked of it once, then kept on disk
    for as long as its files stay the same (asking takes about 6 s)."""
    cached = CARDS_CACHE / f"{runtime_stamp(runtime)}.json"
    try:
        return {int(c): tuple(v) for c, v in json.loads(cached.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, AttributeError):
        pass
    answer = _ask_cards(python, runtime)
    CARDS_CACHE.mkdir(parents=True, exist_ok=True)
    temporary = cached.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps({str(c): list(v) for c, v in answer.items()}), encoding="utf-8")
    os.replace(temporary, cached)
    return answer


def cards_cached(runtime):
    """Whether cards_known answers at once, without asking FirstLight."""
    return (CARDS_CACHE / f"{runtime_stamp(runtime)}.json").is_file()


def _ask_cards(python, runtime):
    from royale.simulation import OTHER_PYTHON
    done = subprocess.run([python, "-W", "ignore", str(Path(__file__).resolve()), "--runtime", runtime, "--cards"],
                          capture_output=True, text=True, encoding="utf-8", timeout=WARMUP_SECONDS,
                          env={k: v for k, v in os.environ.items() if k.upper() not in OTHER_PYTHON},
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        raise RuntimeError(f"FirstLight did not say which cards it knows: {done.stderr.strip()[-300:]}")
    return {int(c): tuple(v) for c, v in json.loads(done.stdout.splitlines()[-1]).items()}


def match_problem(player, own, other):
    """Why `player` cannot play `own` against `other`, or "". It plays its own deck and reads every card of the other."""
    try:
        if hasattr(player, "check_deck"):
            player.check_deck(own)
        if hasattr(player, "check_sight"):
            player.check_sight(other)
    except ValueError as error:
        return str(error)
    return ""


class FirstLight:
    """One network, in its own process, playing any number of seats. `begin` gives the player of one seat.

    With a `host` (another of these on the same FirstLight) it lives in that one's process: a second process of this kind
    would hold more than a gigabyte of its own.
    """

    def __init__(self, key, python, runtime, checkpoint, sha256, device="cuda"):
        self.key, self.weights = key, Path(checkpoint)
        self.name = key if key == "everlight" or key in ROYALEFISH_MODELS else f"firstlight:{key}"
        if sha256 != RELEASED.get(key):
            self.name += f":{self.weights.parent.parent.name}/{self.weights.parent.name}"
        self.device, self.runtime, self.python, self.sha256 = device, str(runtime), str(python), sha256
        self.host, self.inside = None, None
        self.command = [str(python), "-W", "ignore", str(Path(__file__).resolve()), "--runtime", str(runtime),
                        "--checkpoint", str(checkpoint), "--sha256", sha256, "--device", device]
        self.process, self.notes, self.count = None, {}, 0
        self.inference_ms, self.parts = [], Counter()        # parts: ms in each part of its deciding
        # What its decisions really held: how many asked for more than one action at once, and what became of each action
        # (played, not legal any more when its turn came, pushed out by newer ones while it waited).
        self.plans = Counter()
        self.sample = False                    # while it learns: tries plays out instead of always its best one

    @staticmethod
    def log():
        """Its own errors go where this process's go, when that is a real file or console."""
        try:
            return sys.stderr.fileno()
        except (AttributeError, OSError, ValueError):
            return subprocess.DEVNULL

    def ask(self, row):
        if self.host is not None:
            if self.inside is None or self.inside is not self.host.process:
                self.host.ask({"op": "guest", "who": self.name, "checkpoint": str(self.weights), "sha256": self.sha256})
                self.inside, self.device = self.host.process, self.host.device
            return self.host.ask({**row, "who": self.name})
        if self.process is None:
            from royale.simulation import OTHER_PYTHON
            self.process = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=self.log(), text=True, encoding="utf-8",
                                            env={k: v for k, v in os.environ.items() if k.upper() not in OTHER_PYTHON},
                                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            watchdog = threading.Timer(WARMUP_SECONDS, self.process.kill)
            watchdog.start()
            hello = self.process.stdout.readline()
            watchdog.cancel()
            if not hello or not json.loads(hello).get("ok"):
                why = json.loads(hello).get("error") if hello else "its process ended"
                self.close()
                raise RuntimeError(f"{self.name} did not start: {why}")
            self.device = json.loads(hello)["device"]
        late = threading.Event()

        def end(process=self.process):
            late.set()
            process.kill()
        watchdog = threading.Timer(LEARN_SECONDS if row["op"] == "learn" else ANSWER_SECONDS, end)
        watchdog.daemon = True
        watchdog.start()
        try:
            self.process.stdin.write(json.dumps(row) + "\n")
            self.process.stdin.flush()
            line = self.process.stdout.readline()
        except OSError:
            line = ""
        finally:
            watchdog.cancel()
        answer = json.loads(line) if line else {"error": "it stopped answering" if late.is_set() else
                                                "its process ended"}
        if not answer.get("ok"):
            self.close()
            raise RuntimeError(f"{self.name}: {answer.get('error')}")
        return answer

    def check_deck(self, deck):
        from royale.simulation import cards_of, decks
        deck = cards_of(deck)
        if self.key in HOG_ONLY and sorted(deck) != sorted(decks()["hog"]):
            raise ValueError(f"{self.name} plays the Hog 2.6 deck only")
        if "mirror" in deck:
            raise ValueError(f"{self.name} does not know this card: mirror")
        if not Path(self.runtime, "native_runner").is_dir():
            return
        from royale import bridge
        from royale.simulation import CHAMPIONS, deck_parts
        known, ids = cards_known(self.python, self.runtime), {c: n for n, c in bridge._cards().items()}
        cards, forms, _tower = deck_parts(deck)
        forms = [0 if f == 2 and c in CHAMPIONS else f for c, f in zip(cards, forms)]
        outside = [c for c, f in zip(cards, forms) if ids.get(c) not in known
                   or (f == 2 and not known[ids[c]][0]) or (f == 1 and not known[ids[c]][1])]
        if outside:
            raise ValueError(f"{self.name} does not know these cards, or this form of them: {', '.join(outside)}")
        if sum(f == 2 for f in forms) > 2 or sum(f == 1 for f in forms) > 2 or sum(map(bool, forms)) > 3:
            raise ValueError(f"{self.name} plays two evolutions and two heroes at most, and three of them together")

    def check_sight(self, deck):
        """The enemy's cards are read too: FirstLight stops a battle in which the enemy shows a card its catalogue does not
        hold ("global card catalog is missing public opponent cards"). Its form does not matter there."""
        from royale.simulation import cards_of, deck_parts
        deck = cards_of(deck)
        if not Path(self.runtime, "native_runner").is_dir():
            return
        from royale import bridge
        known, ids = cards_known(self.python, self.runtime), {c: n for n, c in bridge._cards().items()}
        cards, _forms, _tower = deck_parts(deck)
        outside = [c for c in cards if ids.get(c) not in known]
        if outside:
            raise ValueError(f"{self.name} cannot read these enemy cards: {', '.join(outside)}")

    def begin(self, fight, seat):
        if not hasattr(fight, "seat_state"):
            raise ValueError(f"{self.name} plays on CRForge only")
        return FirstLightSeat(self, fight, seat)

    def act(self, asked, sample=False):
        """[(FirstLightSeat, view)] -> [Play or None], one network call for all.

        sample: False its most likely choice, "play" drawn from its choices, as FirstLight's own matches are played (two
        of these models that always take the likeliest one, waiting, wait for each other), True drawn and kept to learn.
        """
        from royale.simulation import Play
        states = [s.fight.seat_state(s.seat) for s, _ in asked]
        answer = self.ask({"op": "act", "sample": sample,
                           "rows": [{"id": s.id, "state": state} for (s, _), state in zip(asked, states)]})
        self.notes = answer["unknown"]
        if answer["ms"] is not None:
            self.inference_ms.append(answer["ms"])
        self.parts.update(answer.get("parts") or {})
        faults = {int(n): text for n, text in (answer.get("faults") or {}).items()}
        out = []
        for n, ((s, view), state, plays) in enumerate(zip(asked, states, answer["plays"])):
            if n in faults:                    # this battle alone ends, with no result: the others go on
                s.fight.fault = f"{self.name}: {faults[n]}"
                s.held.clear()
                out.append(None)
                continue
            if plays:
                self.plans["decisions with actions"] += 1
                self.plans["actions asked"] += len(plays)
                self.plans[f"decisions with {min(len(plays), 3)}{'+' if len(plays) >= 3 else ''} actions"] += 1
                self.plans["pushed out while waiting"] += max(0, len(s.held) + len(plays) - s.held.maxlen)
            s.held.extend(plays)
            act = None
            while act is None and s.held:      # a seat gives one command a step; a second one waits for the next
                card, x, y = s.held.popleft()
                if x is None:                  # an ability, by the number of its button
                    slot, x, y = 4 + card, 0, 0
                    if view.legal(slot, x, y):
                        act = Play(slot, x, y)
                    else:
                        self.plans["not legal when its turn came"] += 1
                    continue
                slot = next((h["slot"] for h in state["hand"] if h["id"] == card), None)
                if slot is not None and view.legal(slot, x, y):
                    act = Play(slot, x, y)
                else:
                    self.plans["not legal when its turn came"] += 1
            if act is not None:
                self.plans["played"] += 1
            s.plan = list(s.held)              # what still waits for the next step, as the model chose it
            out.append(act)
        return out

    def save(self, path):
        self.ask({"op": "save", "path": str(path)})

    def open(self):
        return self.process is not None or (self.inside is not None and self.inside is self.host.process)

    def forget(self):
        if self.open():
            self.ask({"op": "forget"})

    def close(self):
        if self.host is not None:
            if self.open():
                self.host.ask({"op": "leave", "who": self.name})
            self.inside = None
            return
        if self.process is not None:
            self.process.kill()
            self.process.wait()
            for pipe in (self.process.stdin, self.process.stdout):
                try:
                    pipe.close()
                except OSError:                # what was still to be written to a process that is gone
                    pass
            self.process = None


class FirstLightSeat:
    """One seat of one battle. Calls must come every PERIOD ticks, in order."""

    period = PERIOD
    confidence = None                          # the network's answer comes without one

    def __init__(self, owner, fight, seat):
        self.owner, self.fight, self.seat, self.held, self.name = owner, fight, seat, deque(maxlen=2), owner.name
        owner.count += 1
        self.id = owner.count
        owner.ask({"op": "start", "id": self.id, "state": fight.seat_state(seat)})

    def __call__(self, view, rng):
        return self.owner.act([(self, view)], "play")[0]


# ---------------------------------------------------------------- the process, in FirstLight's own package
class Translator:
    """CRForge's seat state -> FirstLight's ObservationV1, for one battle."""

    def __init__(self, state):
        from native_runner.arena import card_placement_mask
        from native_runner import contracts as C
        from native_runner.training.v4.factory import production_semantic_bundle
        self.C, self.placement, self.bundle = C, card_placement_mask, production_semantic_bundle()
        self.seat = state["seat"]
        catalog = self.bundle.entity_archetype_catalog
        self.archetype = {name: gid for gid, name in catalog.character_global_ids}
        for key, node in zip(catalog.archetype_keys, catalog.archetype_node_ids):
            space, _, number = key.partition(":")
            if space in ("projectile", "area") and node:
                self.archetype[space, node.split(".", 1)[-1]] = int(number)
        self.effects = {n: e.buff_global_id for n, e in self.bundle.native_effect_catalog.by_name.items()}
        self.specs = self.bundle.card_specs
        from native_runner.training.card_features import HERO_FORM_TO_BASE_CARD
        heroes = set(HERO_FORM_TO_BASE_CARD.values())
        self.champions = {c for c, s in self.specs.items() if s.ability_ids and c not in heroes}
        self.troops = [159_000_000, 159_000_000]
        self.born, self.before, self.towers_before, self.hand_before, self.order = {}, {}, None, None, []
        self.played, self.placements, self.footprints, self.unknown = [], {}, {}, Counter()

    # the seat's frame <-> the arena as FirstLight holds it (the game's own frame)
    def point(self, x, y):
        return (18000.0 - x, float(y)) if self.seat == 0 else (float(x), 32000.0 - y)

    def move(self, dx, dy):
        return (-float(dx), float(dy)) if self.seat == 0 else (float(dx), -float(dy))

    def cell(self, x, y):
        return (17 - x, y) if self.seat == 0 else (x, 31 - y)

    def rows(self, seat_rows):
        return [[c == "1" for c in (row[::-1] if self.seat == 0 else row)]
                for row in (seat_rows if self.seat == 0 else seat_rows[::-1])]

    def owner(self, side):
        return {0: self.seat, 1: 1 - self.seat}.get(side)

    def known(self, universe, *names):
        level = self.C.SemanticEvidenceLevel
        return self.C.SemanticProvenanceV1(
            {n: level.NATIVE_DERIVED if n in names else level.UNKNOWN for n in universe},
            {n: ("crforge seat observation",) for n in names})

    def towers(self, state, ids):
        out = []
        for side in (0, 1):
            owner = self.owner(side)
            for kind, x, y in (("king", 9000, 3000), ("princess_left", 3500, 6500), ("princess_right", 14500, 6500)):
                number = owner * 3 + ("king", "princess_left", "princess_right").index(kind)
                # FirstLight's left is the arena's, the seat's is its player's
                place = "king" if kind == "king" else ("left", "right")[(kind == "princess_right") != (self.seat == 0)]
                hp, full = state["towers"][side][place]
                troop = self.troops[side]
                if troop == 159_000_004:                       # the Royal Chef stands on the king's tower
                    troop = troop if kind == "king" else 159_000_000
                elif kind == "king":
                    troop = None
                target = state["tower_targets"].get(f"{side}/{place}")
                awake = state["tower_awake"].get(f"{side}/{place}")
                out.append(self.C.TowerStateV1(
                    entity_id=number, owner=owner, tower_kind=kind,
                    position=(float(x), float(y if owner == 0 else 32000 - y)),
                    hitpoints=float(hp), max_hitpoints=float(max(full, hp, 1)),
                    tower_troop_id=troop, active=hp > 0,
                    visible_target=ids.get(target) if target is not None else None,
                    status=("activated",) if awake and kind == "king" else ()))
        return tuple(out)

    def entities(self, state, ids):
        C, out = self.C, []
        # An ability's unit that no card brings directly (a hero Goblin's banner) is the card of its button.
        buttons = {a["unit"]: a["card"] for a in self.abilities(state) if a["unit"] >= 0}
        for e in state["entities"]:
            number, owner = ids[e["id"]], self.owner(e["side"])
            born = self.born.setdefault(number, state["tick"])
            name, kind = e["row"], e["kind"]
            key = name if kind == "character" else (kind, name)
            gid = self.archetype.get(key)
            if gid is None:
                self.unknown[f"{kind}:{name}"] += 1
            source = buttons.get(e["id"], e["card"]) if e["side"] == 0 else e["card"]
            card = source if source in self.specs else None
            fields, proven = {}, []
            if kind == "character":
                hero = e["form"] == 2 or card in self.champions or (e["side"] == 0 and e["id"] in buttons)
                entity_kind = "building" if e["building"] else "hero" if hero else "troop"
                if e["form"] == 1 and card is not None:
                    proven.append("evolution_state")
                    fields["evolution_state"] = C.EvolutionRuntimeStateV1(
                        card_id=card, phase=C.EvolutionPhase.EVOLVED, active=True,
                        provenance=self.known(C.EVOLUTION_RUNTIME_STATE_FIELDS, "phase", "active"))
                # No health bar over it: a player knows it has not been hit.
                fields.update(hitpoints=float(e["max_hp"] if e["hp"] < 0 else e["hp"]), max_hitpoints=float(e["max_hp"]))
                if e["shield"] >= 0:
                    fields["shield"] = float(e["shield"])
                proven.append("deployment_runtime")
                fields["deployment_runtime"] = {
                    "version": "deployment-runtime.v1", "phase": "deploying" if e["deploy_ms"] > 0 else "active",
                    "remaining_native_ms": e["deploy_ms"], "remaining_wall_ms": None,
                    "configured_deploy_time_ms": None, "observed_step_native_ms": None,
                    "observed_tick": state["tick"], "complete": True}
                effects = []
                for buff, left in e["buffs"]:
                    effect = self.effects.get(buff)
                    if effect is None:
                        self.unknown[f"buff:{buff}"] += 1
                        continue
                    effects.append(C.EffectStateV1(
                        effect_id=f"buff:{effect}", remaining_ms=left if left >= 0 else None, active=True,
                        provenance=self.known(C.EFFECT_STATE_FIELDS, "active", *(["remaining_ms"] if left >= 0 else []))))
                if effects:
                    proven.append("effect_states")
                    fields["effect_states"] = tuple(effects)
                if card is not None:
                    fields["causal_group"] = C.CausalGroupRefV1(
                        kind=C.CausalGroupKind.DEPLOYMENT, handle=f"{owner}/{card}/{born}", source_card_id=card)
            elif kind == "projectile":
                entity_kind = "projectile"
                proven.append("projectile_state")
                aim = None if e["aim"] is None else self.point(*e["aim"])
                fields["projectile_state"] = C.ProjectileStateV1(
                    projectile_id=str(number), phase=C.ProjectilePhase.IN_FLIGHT, source_card_id=card,
                    target_entity=ids.get(e["target"]), target_position=aim,
                    attributes={"native_projectile_data_global_id": gid} if gid else {},
                    provenance=self.known(C.PROJECTILE_STATE_FIELDS, "phase", *(["target_position"] if aim else [])))
            else:
                entity_kind = "effect"
            out.append(C.EntityStateV1(
                entity_id=number, owner=owner, card_id=card, entity_kind=entity_kind,
                position=self.point(e["x"], e["y"]),
                velocity=self.move(e["dx"] / PERIOD, e["dy"] / PERIOD) if number in self.before else None,
                age_ms=(state["tick"] - born) * 50, native_data_global_id=gid, visible_target=ids.get(e["target"]),
                runtime_provenance=self.known(C.ENTITY_RUNTIME_SEMANTIC_FIELDS, *proven), **fields))
        return tuple(out)

    def events(self, state, entities, towers):
        """What changed on the screen since the last look, as FirstLight's own environment words it."""
        C, tick, out = self.C, state["tick"], []

        def damage(target, card, position, amount):
            names = ["kind", "target_entity", "position", "amount"] + (["target_card_id"] if card else [])
            return {"combat": C.CombatEventV1(kind=C.CombatEventKind.DAMAGE, target_entity=target, target_card_id=card,
                                              position=position, amount=amount,
                                              provenance=self.known(C.COMBAT_EVENT_FIELDS, *names)),
                    "runtime_provenance": self.known(C.EVENT_RUNTIME_SEMANTIC_FIELDS, "combat")}
        now = {e.entity_id: e for e in entities}
        for number, e in now.items():
            old = self.before.get(number)
            base = {"tick": tick, "owner": e.owner, "entity_id": number, "card_id": e.card_id}
            if old is None:
                if self.towers_before is not None:
                    out.append(C.EventV1(event_type="spawn", position=e.position, **base))
                continue
            if None not in (old.hitpoints, e.hitpoints) and e.hitpoints < old.hitpoints:
                lost = old.hitpoints - e.hitpoints
                out.append(C.EventV1(event_type="damage", position=e.position, data={"amount": lost}, **base,
                                     **damage(number, e.card_id, e.position, lost)))
            if old.visible_target != e.visible_target:
                kind = ("target_acquire" if old.visible_target is None else "target_lose" if e.visible_target is None
                        else "target_change")
                data = {} if e.visible_target is None else {"target_entity": e.visible_target}
                out.append(C.EventV1(event_type=kind, data=data, **base))
        for number, e in self.before.items():
            if number not in now:
                out.append(C.EventV1(event_type="death_or_despawn", tick=tick, owner=e.owner, entity_id=number,
                                     card_id=e.card_id, position=e.position))
        for old, new in zip(self.towers_before or (), towers):
            base = {"tick": tick, "owner": new.owner, "entity_id": new.entity_id, "position": new.position}
            if new.hitpoints < old.hitpoints:
                lost = old.hitpoints - new.hitpoints
                out.append(C.EventV1(event_type="tower_damage", data={"amount": lost}, **base,
                                     **damage(new.entity_id, None, new.position, lost)))
            if old.active and not new.active:
                out.append(C.EventV1(event_type="tower_destroyed", data={"tower_kind": new.tower_kind}, **base))
        for play in state["enemy_plays"]:                  # each once: they come numbered, as the screen showed the card
            if play["number"] in self.played or play["card"] not in self.specs:
                continue
            self.played.append(play["number"])
            data = {"form_code": play["form"], "visible_card_id": play["card"], "effective_card_id": play["cast"] or play["card"],
                    "effective_cost": float((self.specs[play["cast"]].elixir_cost or 0) + 1)
                    if play["mirror"] and play["cast"] in self.specs else 0.0}
            out.append(C.EventV1(tick=max(tick - PERIOD, tick - play["ticks"], 0), event_type="action_executed",
                                 owner=1 - self.seat, card_id=play["card"], data=data))
        self.before, self.towers_before = now, towers
        return tuple(out)

    def abilities(self, state):
        """The buttons of this seat's heroes and champions, each with the card of the deck it belongs to."""
        own = {c for c, f in zip(state["deck"], state["deck_forms"]) if f & 2 or c in self.champions}
        rows = [dict(a, card=a["card"] if a["card"] in own else None) for a in state["abilities"]]
        left = own - {a["card"] for a in rows}
        unclear = [a for a in rows if a["card"] is None]
        if len(left) == len(unclear) == 1:
            unclear[0]["card"] = left.pop()
        return [a for a in rows if a["card"] in self.specs and len(self.specs[a["card"]].ability_ids) == 1]

    def runtime(self, state, ids):
        """-> (ability states, evolution states) of this seat."""
        C, abilities, evolutions = self.C, [], []
        P = C.AbilityPhase
        phases = {1: P.UNAVAILABLE, 2: P.READY, 4: P.READY, 6: P.EXHAUSTED, 8: P.COOLDOWN, 9: P.UNAVAILABLE,
                  10: P.CASTING, 11: P.UNAVAILABLE, 12: P.UNAVAILABLE, 13: P.UNAVAILABLE}
        for a in self.abilities(state):
            name, = self.specs[a["card"]].ability_ids
            spec = self.bundle.ability_specs[name]
            abilities.append(C.AbilityRuntimeStateV1(
                ability_id=name, source_entity=ids.get(a["unit"]), phase=phases.get(a["state"], P.UNKNOWN),
                elixir_cost=spec.elixir_cost, remaining_cooldown_ms=max(0, a["cooldown_ms"]),
                charges=a["charges"] if a["charges"] >= 0 else None, available=a["state"] in (2, 4),
                attributes={"controller_slot": a["slot"], "source_card_id": a["card"]},
                provenance=self.known(C.ABILITY_RUNTIME_STATE_FIELDS, "source_entity", "phase", "elixir_cost",
                                      "remaining_cooldown_ms", "charges", "available")))
        for slot, (card, form, count) in enumerate(zip(state["deck"], state["deck_forms"], state["evolution"])):
            spec = self.specs[card].evolution if form & 1 else None
            if spec is None or count < 0:
                continue
            left = max(0, spec.cycle_required - count)
            E = C.EvolutionPhase
            evolutions.append(C.EvolutionRuntimeStateV1(
                card_id=card, deck_slot=slot, phase=E.READY if not left else E.CYCLING if count else E.BASE,
                cycle_required=spec.cycle_required, cycle_remaining=left, ready=not left, deployments_in_cycle=count,
                provenance=self.known(C.EVOLUTION_RUNTIME_STATE_FIELDS, "deck_slot", "phase", "cycle_required",
                                      "cycle_remaining", "ready", "deployments_in_cycle")))
        return tuple(abilities), tuple(evolutions)

    def mask(self, state, effective, abilities):
        C, slots, entries, kinds = self.C, [False] * 4, {}, self.C.ActionKind
        for h in state["hand"]:
            spec = self.specs[h["id"]]
            if h["id"] not in self.footprints:
                art = self.placement(spec, self.seat, ruleset_id=RULES)
                self.footprints[h["id"]] = {"footprint_width_tiles": art.footprint_width_tiles,
                                            "footprint_height_tiles": art.footprint_height_tiles,
                                            "model_subcell_offset": art.model_subcell_offset}
            slots[h["slot"]] = any("1" in row for row in h["tiles"]) and h["cost"] <= effective + 1e-6
            # The same object while nothing about it changed: FirstLight then does its work on it only once.
            key, (was, entry) = (h["id"], h["cost"], h["form"], tuple(h["tiles"])), self.placements.get(h["slot"], (None, None))
            if was != key:
                entry = C.frozen_mapping({
                    "card_id": h["id"], "visible_card_id": h["id"], "effective_card_id": h["id"],
                    "effective_cost": float(h["cost"]), "form_code": h["form"], "shape": [32, 18],
                    "row_major": self.rows(h["tiles"]), **self.footprints[h["id"]]})
                self.placements[h["slot"]] = key, entry
            entries[str(h["slot"])] = entry
        legal = {a["slot"] for a in state["abilities"] if a["legal"]}
        sources = tuple(sorted(a.source_entity for a in abilities if a.source_entity is not None
                               and a.attributes["controller_slot"] in legal and a.elixir_cost <= effective + 1e-6))
        return C.ActionMaskV1(
            kinds={kinds.WAIT.value: True, kinds.PLAY_CARD.value: any(slots),
                   kinds.ACTIVATE_ABILITY.value: bool(sources)},
            hand_slots=tuple(slots), ability_sources=sources,
            placement_masks=entries, reasons={"effective_elixir": effective, "reserved_elixir": state["reserved"]})

    def observe(self, state):
        C, seat, tick = self.C, self.seat, state["tick"]
        # Towers are 0-5; what else a seat is shown is numbered from 10, in the order it was first shown.
        ids = {int(n): self.owner(side) * 3 + (0 if place == "king" else 1 + ((place == "left") == (seat == 0)))
               for n, side, place in state["tower_ids"]}
        ids.update({e["id"]: 10 + e["id"] for e in state["entities"]})
        self.troops = [max(new or 0, old) for new, old in zip(state["tower_troops"], self.troops)]
        towers, entities = self.towers(state, ids), self.entities(state, ids)
        abilities, evolutions = self.runtime(state, ids)
        shown = {e.entity_id for e in entities}
        self.buttons = {a.source_entity: a.attributes["controller_slot"] for a in abilities}
        events = self.events(state, entities, towers)
        hand = [h["id"] for h in state["hand"]]
        for card in set(self.hand_before or hand) - set(hand):
            self.order = [c for c in self.order if c != card] + [card]
        self.hand_before = hand
        cycle = [c for c in state["queue"] if c not in hand]
        cycle += [c for c in self.order if c not in hand + cycle]      # just played: the last to come back
        effective = max(0.0, state["elixir"] - state["reserved"])
        own = C.PlayerStateV1(
            owner=seat, crowns=state["crowns"][0], tower_ids=tuple(t.entity_id for t in towers if t.owner == seat),
            elixir_exact=state["elixir"], elixir_visible=state["elixir"], hand=tuple(hand),
            next_card=cycle[0] if cycle else None, deck=tuple(state["deck"]), cycle=tuple(cycle),
            revealed_cards=tuple(sorted(self.order)), private_state_visible=True,
            ability_runtime_states=abilities, evolution_runtime_states=evolutions,
            runtime_provenance=self.known(C.PLAYER_RUNTIME_SEMANTIC_FIELDS, "ability_runtime_states",
                                          "evolution_runtime_states"),
            metadata={"hand_slot_by_card": {str(h["id"]): h["slot"] for h in state["hand"]},
                      "hand_runtime_by_slot": {str(h["slot"]): {"form_code": h["form"]} for h in state["hand"]}})
        enemy = C.PlayerStateV1(
            owner=1 - seat, crowns=state["crowns"][1], revealed_cards=tuple(sorted(set(state["enemy_seen"]))),
            tower_ids=tuple(t.entity_id for t in towers if t.owner != seat))
        pending = []
        for p in state["pending"]:
            slot = next((h["slot"] for h in state["hand"] if h["id"] == p["card"]), None)
            if slot is None:
                continue
            x, y = (min(17, max(0, p["x"] // 1000)), min(31, max(0, p["y"] // 1000)))
            action = C.ActionV1.play(seat, slot, self.cell(x, y), card_id=p["card"])
            pending.append(C.PendingActionV1(action=action, requested_tick=max(0, tick + p["ticks"] - DELAY),
                                             expected_execution_tick=tick + p["ticks"]))
        return C.ObservationV1(
            tier=C.ObservationTier.FAIR, tick=tick, owner=seat, episode_id="battle",
            time=C.TimeStateV1(elapsed_ms=tick * 50, remaining_ms=max(0, 6000 - tick) * 50,
                               elixir_multiplier=float(max(1, round(28000 / state["full_bar_ms"])))),
            phase="tiebreak" if tick >= 6000 else "overtime" if state["overtime"] else "normal",
            players=tuple(sorted((own, enemy), key=lambda p: p.owner)), towers=towers, entities=entities,
            events=events, action_mask=self.mask(state, effective, [a for a in abilities if a.source_entity in shown]), pending_actions=tuple(pending),
            metadata={"entity_overflow_count": state["entity_overflow"]})


def open_battle(state, loaded, device):
    """-> (Translator, PolicySessionV4) for a new battle."""
    from native_runner.training.tracking import AvailabilityIndex, DeterministicPublicTracker, PublicCardState
    from native_runner.training.v4.factory import production_semantic_bundle
    from native_runner.training.v4.policy_session import PolicySessionV4
    from native_runner.training.v4.tensorizer import UniversalObservationTensorizerV4
    bundle, seat, deck = production_semantic_bundle(), state["seat"], tuple(state["deck"])
    outside = [c for c in deck if c not in bundle.card_specs]
    if outside or 28_000_006 in deck:
        raise ValueError(f"this model does not know these cards: {outside or ['mirror']}")
    roles = {c: (bool(f & 2), bool(f & 1)) for c, f in zip(deck, state["deck_forms"])}
    unknown = [bundle.card_specs[c].name for c, (hero, evolved) in roles.items()
               if (hero and len(bundle.card_specs[c].ability_ids) != 1)
               or (evolved and not (bundle.card_specs[c].evolution and bundle.card_specs[c].evolution.cycle_required))]
    if unknown:
        raise ValueError(f"this model does not know this form of these cards: {unknown}")
    if sum(h for h, _ in roles.values()) > 2 or sum(e for _, e in roles.values()) > 2 or sum(map(sum, roles.values())) > 3:
        raise ValueError("this model plays two evolutions and two heroes at most, and three of them together")
    # Which cards the enemy holds is not known: any card may come. Eight stand in only where the class wants a deck.
    every = tuple(sorted(bundle.card_specs))
    costs = {c: float(s.elixir_cost) for c, s in bundle.card_specs.items() if s.elixir_cost is not None}
    stand_in = tuple(c for c in every if c in costs)[:8]
    decks = {seat: deck, 1 - seat: stand_in}
    cycles = {c: (s.evolution.cycle_required or 0) if s.evolution else 0 for c, s in bundle.card_specs.items()}

    class Tracker(DeterministicPublicTracker):
        def reset(self, **kw):
            super().reset(**kw)
            self._card_states[1 - seat] = {c: PublicCardState(AvailabilityIndex.UNKNOWN_INITIAL, 0, False, n, n)
                                           for c, n in cycles.items()}
    tracker = Tracker(decks=decks, card_costs=costs, ability_cost_by_owner={0: 0.0, 1: 0.0},
                      ability_cooldown_ms_by_owner={0: 50, 1: 50}, evolution_cycle_required={})
    tensorizer = UniversalObservationTensorizerV4(
        actor_owner=seat, card_catalog=bundle.card_catalog, ability_catalog=bundle.ability_catalog,
        entity_archetype_catalog=bundle.entity_archetype_catalog, effect_catalog=bundle.effect_catalog,
        card_specs=bundle.card_specs, deck=deck, tracker=tracker, deck_roles=roles)
    session = PolicySessionV4(loaded.model, tensorizer, device=device, sample=False)
    translator = Translator(state)
    observation = translator.observe(state)
    session.start_episode(observation, initial_elixir={0: state["elixir"], 1: state["elixir"]})
    tracker.decks[1 - seat] = every                       # a Mirror may repeat any of them
    return translator, session


KEEP_BATTLES = 128
GAMMA, LAMBDA, CLIP, TARGET_KL, LEARNING_RATE = 0.9997, 0.98, 0.1, 0.01, 1e-5      # FirstLight's own


class Joined(Sequence):
    """The battles' records side by side, put together as they are read: kept, they would fill the memory a second time."""

    def __init__(self, length, make):
        self.length, self.make = length, make

    def __len__(self):
        return self.length

    def __getitem__(self, k):
        if isinstance(k, slice):
            return tuple(self.make(n) for n in range(*k.indices(self.length)))
        if not -self.length <= k < self.length:
            raise IndexError(k)
        return self.make(k % self.length)


class Seats:
    """The seats the network plays in this process, and what it learns from them."""

    def __init__(self, loaded, device):
        import torch
        self.torch, self.model, self.device, self.loaded = torch, loaded.model, device, loaded
        self.battles, self.records, self.optimizer, self.updates = {}, {}, None, loaded.update_step
        self.parts = Counter()                            # seconds spent in each part of deciding, told and cleared

    def start(self, number, state):
        if len(self.battles) >= KEEP_BATTLES:
            self.battles.pop(next(iter(self.battles)))
        self.battles[number] = open_battle(state, self.loaded, self.device)

    # What one battle can fail on that the model cannot read (FirstLight raises ValueError for a card or a state outside
    # its catalogue). Only that battle ends; anything else (CUDA, memory) still ends the process.
    UNREADABLE = (ValueError, KeyError, IndexError)

    def drop(self, number, faults, n, error):
        faults[n] = f"{type(error).__name__}: {error}"
        self.battles.pop(number, None)
        self.records.pop(number, None)

    def act(self, rows, sample):
        """-> (plays, ms, unknown, faults {row: why that battle could not go on})"""
        plays, waiting, ms, unknown, faults = [[] for _ in rows], [], None, Counter(), {}
        clock = time.perf_counter()
        for n, row in enumerate(rows):
            if row["id"] not in self.battles:
                faults[n] = "this battle is not open in the model's process"
                continue
            translator, session = self.battles[row["id"]]
            try:
                observation = translator.observe(row["state"])
                unknown.update(translator.unknown)
                if row["state"]["tick"] < FIRST_TICK:
                    session.tensorizer.tensorize(observation, validate=False)
                else:
                    waiting.append((n, row, translator, session, observation))
            except self.UNREADABLE as error:
                self.drop(row["id"], faults, n, error)
        self.parts["observe"] += time.perf_counter() - clock
        if len(waiting) == 1 and not sample:
            n, row, translator, session, observation = waiting[0]
            try:
                decision = session.decide(observation)
                ms = round(decision.inference_ms, 2)
                plays[n] = self.plays(decision.decoded, row["state"], translator)
            except self.UNREADABLE as error:
                self.drop(row["id"], faults, n, error)
        elif waiting:
            started = time.perf_counter()
            for (n, row, translator, _, _), decoded in self.decide(waiting, sample, faults):
                plays[n] = self.plays(decoded, row["state"], translator)
            ms = round((time.perf_counter() - started) * 1000, 2)
        return plays, ms, dict(unknown.most_common(20)), faults

    @staticmethod
    def plays(decoded, state, translator):
        by_slot = {h["slot"]: h["id"] for h in state["hand"]}
        return [[by_slot[a.hand_slot], *translator.cell(*a.target_grid)] if a.kind.value == "play_card" else
                [translator.buttons[a.source_entity], None, None] for a in decoded.actions
                if a.kind.value in ("play_card", "activate_ability")]

    def decide(self, waiting, sample, faults):
        """PolicySessionV4.decide for many battles in one call. -> [(waiting row, decoded)] of those it could read."""
        from native_runner.training.v4.decoding import decode_action_sequence_v4
        from native_runner.training.v4.tensors import RecurrentPolicyStateV4, concatenate_padded_tensor_records
        t = self.torch
        hosts, kept, clock = [], [], time.perf_counter()
        for w in waiting:
            try:
                hosts.append(w[3].tensorizer.tensorize(w[4], validate=False))
                kept.append(w)
            except self.UNREADABLE as error:
                self.drop(w[1]["id"], faults, w[0], error)
        waiting = kept
        self.parts["tensorize"] += time.perf_counter() - clock
        if not waiting:
            return []
        clock = time.perf_counter()
        with t.inference_mode():
            batch = concatenate_padded_tensor_records(tuple(hosts)).to_model_input(self.device)
            state = RecurrentPolicyStateV4(hidden=t.cat([w[3].state.hidden for w in waiting]),
                                           cell=t.cat([w[3].state.cell for w in waiting]))
            first = t.tensor([w[3]._first_decision for w in waiting], device=self.device)
            choose = self.model.sample_for_ppo_rollout if sample else self.model.act
            out = choose(batch, state, episode_start=first, validate=False)
            actions = out.actions.to("cpu")
            log_prob, value = out.log_prob.float().tolist(), out.value.float().tolist()
        self.parts["network"] += time.perf_counter() - clock
        clock = time.perf_counter()
        decoded = []
        for k, (n, row, _, session, observation) in enumerate(waiting):
            at = t.tensor([k])
            action, tensorizer = actions.index_select(at), session.tensorizer
            decoded.append(decode_action_sequence_v4(
                action, hosts[k].candidates, row=0, observation=observation, catalog=tensorizer.catalog,
                deck=tensorizer.deck, card_costs=tensorizer.card_costs,
                ability_id_by_vocab_id=tensorizer.ability_id_by_vocab_id,
                horizontal_mirror=tensorizer.perspective.horizontal_mirror,
                hand_slot_permutation=tensorizer.perspective.hand_slot_permutation, config=tensorizer.config,
                base_latency_ticks=1, base_latency_ms=0.0, validate=False))
            tensorizer.record_action(action, hosts[k], row=0, validate=False)
            session.state = out.next_state.index_select(at.to(self.device))
            session._first_decision = False
            if sample is True:
                self.records.setdefault(row["id"], []).append(
                    (hosts[k].to_storage("cpu", float_dtype=t.float32), action.to_storage("cpu"), log_prob[k], value[k]))
        self.parts["decode"] += time.perf_counter() - clock
        return list(zip(waiting, decoded))

    def learn(self, rewards):
        """FirstLight's own PPO update on whole battles. rewards: {battle: one for every decision}."""
        from native_runner.training.v4.distributed_ppo import distributed_ppo_update_v4
        from native_runner.training.v4.ppo import PPOConfigV4, StoredRolloutV4
        from native_runner.training.v4.tensors import concatenate_padded_tensor_records
        t, model = self.torch, self.model
        lanes = [(self.records[int(n)], r) for n, r in rewards.items()]
        if not lanes or any(len(steps) != len(r) or not steps for steps, r in lanes):
            raise ValueError("every decision needs its reward")
        length, width = max(len(r) for _, r in lanes), len(lanes)

        def table(of, dtype=t.float32):
            return t.tensor([[of(steps, r, k) for steps, r in lanes] for k in range(length)], dtype=dtype)

        def at(k, values):                                # after a battle's end its last moment stands in, not counted
            return tuple(steps[min(k, len(steps) - 1)][values] for steps, _ in lanes)
        inside = table(lambda s, r, k: k < len(r), t.bool)
        rollout = StoredRolloutV4(
            observations=Joined(length, lambda k: concatenate_padded_tensor_records(at(k, 0))),
            actions=tuple(concatenate_padded_tensor_records(at(k, 1)) for k in range(length)),
            episode_start=table(lambda s, r, k: k == 0, t.bool), valid_mask=inside,
            behavior_log_prob=table(lambda s, r, k: s[k][2] if k < len(r) else 0.0),
            behavior_value=table(lambda s, r, k: s[k][3] if k < len(r) else 0.0),
            next_value=table(lambda s, r, k: s[k + 1][3] if k + 1 < len(r) else 0.0),
            rewards=table(lambda s, r, k: r[k] if k < len(r) else 0.0),
            terminated=table(lambda s, r, k: k >= len(r) - 1, t.bool),
            truncated=t.zeros((length, width), dtype=t.bool), initial_state=model.initial_state(width),
            gate_temperature=model.ppo_gate_temperature, action_temperature=model.ppo_action_temperature,
            continue_temperature=model.ppo_continue_temperature, policy_state_id=f"update-{self.updates}")
        if self.optimizer is None:
            self.optimizer = t.optim.AdamW(model.parameters(), lr=LEARNING_RATE, weight_decay=0.0)
        model.train()                                     # the recurrent core's backward pass needs it
        try:
            steps = distributed_ppo_update_v4(
                model, self.optimizer, rollout, epochs=2, lane_minibatch_size=8, lane_microbatch_size=4,
                sequence_chunk_steps=48, config=PPOConfigV4(
                    gamma=GAMMA, gae_lambda=LAMBDA, clip_range=CLIP, value_clip_range=CLIP, value_coefficient=0.5,
                    entropy_coefficient=0.0, max_grad_norm=0.5, target_kl=TARGET_KL),
                autocast_dtype=t.bfloat16 if self.device == "cuda" else None)
        finally:
            model.eval()
        self.optimizer.zero_grad(set_to_none=True)
        self.updates += 1
        decisions = int(inside.sum())
        self.forget()
        del rollout, lanes
        gc.collect()
        if self.device == "cuda":
            t.cuda.empty_cache()
        mean = {k: sum(s[k] for s in steps) / len(steps) for k in ("policy", "value", "approx_kl", "gradient_norm")}
        return {"policy_loss": mean["policy"], "value_loss": mean["value"], "kl": mean["approx_kl"],
                "first_kl": steps[0]["approx_kl"], "gradient_norm": mean["gradient_norm"], "updates": len(steps),
                "decisions": decisions}

    def forget(self):
        self.battles.clear()
        self.records.clear()

    def save(self, path):
        from native_runner.training.v4.checkpoint import save_actor_critic_checkpoint
        save_actor_critic_checkpoint(path, self.model, update_step=self.updates, training_stage="ppo-crforge",
                                     gamma_per_decision=GAMMA, gae_lambda=LAMBDA, extra=self.loaded_extra())

    def keep_state(self, path):
        """What the weights alone do not hold: where its learning stands."""
        self.torch.save({"optimizer": self.optimizer.state_dict() if self.optimizer else None,
                         "updates": self.updates}, path)

    def scratch(self, seed):
        """The same network with none of what it was taught."""
        from native_runner.training.v4.policy_session import build_production_model_v4
        self.torch.manual_seed(seed)
        fresh = build_production_model_v4(device=self.torch.device(self.device))
        self.model.load_state_dict(fresh.state_dict())
        self.updates = 0

    def restore(self, path):
        state = self.torch.load(path, map_location=self.device, weights_only=True)
        self.updates = state["updates"]
        if state["optimizer"] is not None:
            self.optimizer = self.torch.optim.AdamW(self.model.parameters(), lr=LEARNING_RATE, weight_decay=0.0)
            self.optimizer.load_state_dict(state["optimizer"])

    def loaded_extra(self):
        """The settings the checkpoint it came from was made with: they go on with its children."""
        extra = self.torch.load(self.loaded.checkpoint_path, map_location="cpu", weights_only=False).get("extra") or {}
        return {k: extra[k] for k in ("delay_policy", "inference_delay_offset_max_ms") if k in extra}


def load(checkpoint, sha256, device):
    with open(checkpoint, "rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha256:
            raise ValueError("the checkpoint is not the one it should be")
    from native_runner.training.v4.policy_session import load_policy_v4
    return load_policy_v4(checkpoint, device=device)


def serve(checkpoint, sha256, device, lines, send):
    import torch
    if device == "cuda" and not torch.cuda.is_available():
        device = "cpu"
    loaded = load(checkpoint, sha256, device)
    own, guests = Seats(loaded, device), {}
    send({"ok": True, "checkpoint": loaded.checkpoint_id, "step": loaded.update_step, "device": device})
    for line in lines:
        row = json.loads(line)
        seats = guests.get(row.get("who"), own)
        if row["op"] == "guest":
            guests[row["who"]] = Seats(load(row["checkpoint"], row["sha256"], device), device)
            send({"ok": True})
        elif row["op"] == "leave":
            guests.pop(row["who"], None)
            seats = None                                  # nothing holds it any more
            gc.collect()
            if device == "cuda":
                torch.cuda.empty_cache()
            send({"ok": True})
        elif row.get("who") and seats is own:
            raise ValueError(f"not here: {row['who']}")
        elif row["op"] == "start":
            seats.start(row["id"], row["state"])
            send({"ok": True})
        elif row["op"] == "act":
            plays, ms, unknown, faults = seats.act(row["rows"], row["sample"])
            parts = {k: round(v * 1000, 2) for k, v in seats.parts.items()}
            seats.parts.clear()
            send({"ok": True, "plays": plays, "ms": ms, "unknown": unknown, "faults": faults, "parts": parts})
        elif row["op"] == "learn":
            send({"ok": True, "stats": seats.learn(row["rewards"])})
        elif row["op"] == "save":
            seats.save(row["path"])
            if row.get("state"):
                seats.keep_state(row["state"])
            send({"ok": True})
        elif row["op"] == "scratch":
            seats.scratch(row["seed"])
            send({"ok": True})
        elif row["op"] == "restore":
            seats.restore(row["path"])
            send({"ok": True})
        else:
            seats.forget()
            send({"ok": True})


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--cards", action="store_true", help="say which cards it knows, and end")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--device", choices=("cpu", "cuda"))
    args = parser.parse_args(argv)
    sys.path[0] = str(args.runtime)                       # its own package, never this folder's modules
    out, sys.stdout = sys.stdout, sys.stderr

    def send(row):
        out.write(json.dumps(row) + "\n")
        out.flush()
    if args.cards:
        from native_runner.training.v4.factory import production_semantic_bundle
        send({c: [len(s.ability_ids) == 1, bool(s.evolution and s.evolution.cycle_required)]
              for c, s in production_semantic_bundle().card_specs.items()})
        return 0
    try:
        serve(args.checkpoint, args.sha256, args.device, sys.stdin, send)
    except Exception as error:                            # whatever it is, the app is told before the process ends
        import traceback
        traceback.print_exc()
        send({"ok": False, "error": f"{type(error).__name__}: {error}"})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
