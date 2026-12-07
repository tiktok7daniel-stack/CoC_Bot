"""Self-play training of the board network (PPO) on what a player sees.

Three ways to train. "self": the network learns from both seats, playing itself. "frozen": it plays its own deck only,
against rivals whose weights never change (without rivals, the network it started from). "mix": two battles of itself to
one against a rival. "league": like frozen, against whom royale.league chooses, older versions of itself among them. The inputs come from royale.simulation.SeatView only, so nothing the opponent hides ever reaches the
network. The reward is the result of the battle (+1 / -1) plus the change of the tower balance.

Every iteration is a checkpoint of its own under ~/.CoC_Bot/royale_ai/sim/<run>/: the weights and manifest.json, and in
the newest one state.pt, with which the training goes on where it stopped. The network it started from is never touched.
"""
import hashlib
import json
import os
import random
import shutil
import time
from pathlib import Path

from royale import league, resources, simulation as S
from royale.firstlight_sim import FIRST_TICK, FirstLight, FirstLightSeat, match_problem

HOME = Path.home() / ".CoC_Bot/royale_ai/sim"
ROOT = Path(__file__).resolve().parents[2]
START = ROOT / "assets/royale/board_weights.npz"
TRAIN_SEEDS = 1_000_000                               # training battles start here: evaluation never sees their seeds
GAMMA, LAMBDA, CLIP, SHAPING, TARGET_KL = 0.997, 0.95, 0.2, 0.5, 0.02


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class TorchBoard:
    """The board network acting for many seats at once."""

    def __init__(self, weights=START, device=None):
        import torch
        from royale import board, board_net
        self.torch, self.B, self.key = torch, board_net, board.key
        self.vocab = json.loads((ROOT / "assets/royale/board.json").read_text(encoding="utf-8"))["vocab"]
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.net = board_net.load(str(weights), int(max(self.vocab.values())) + 1).to(self.device).eval()
        self.weights, self.name = Path(weights), f"board:{Path(weights).parent.name}/{Path(weights).stem}"
        self.confidence = None

    def card_id(self, card):
        return self.vocab.get(self.key(card), 1)

    def check_deck(self, deck):
        unknown = [c for c in S.cards_of(deck) if self.card_id(c) == 1]
        if unknown:
            raise ValueError(f"The board network does not know these cards: {unknown}")

    def encode(self, view):
        tok, ids = self.B.tokens([(u.mine, u.card, u.x, u.y, u.life, u.flying, u.building, u.deploying, u.age)
                                  for u in view.units], self.vocab, self.key)
        t = view.seconds
        glob = [min(t, 300) / 300.0, float(t >= 120), float(t >= 180), view.elixir / 10.0,
                view.opponent_elixir_estimate / 10.0, *view.our_towers[:2], 1.0, *view.their_towers[:2], 1.0]
        hand = sorted(self.card_id(c.card) for c in view.hand)[:4]
        return glob, tok, ids, hand + [0] * (4 - len(hand))

    def batch(self, rows):
        t = self.torch
        kinds = (t.float32, t.float32, t.int64, t.int64)
        return [t.tensor(col, dtype=k, device=self.device) for col, k in zip(zip(*rows), kinds)]

    def act(self, views, greedy=False):
        """-> [(Play or None, record)]; a record is None when the seat had nothing it could play."""
        t = self.torch
        options = [{c.slot: self.card_id(c.card) for c in v.playable} for v in views]
        out = [(None, None)] * len(views)
        idx = [i for i, o in enumerate(options) if o]
        if not idx:
            return out
        rows = [self.encode(views[i]) for i in idx]
        with t.no_grad():
            inputs = self.batch(rows)
            zero = t.zeros(len(idx), dtype=t.int64, device=self.device)
            play_l, card_l, _ = self.net(*inputs, zero)
            mask = t.full_like(card_l, -1e9)
            for k, i in enumerate(idx):
                mask[k, list(options[i].values())] = 0.0
            p = t.sigmoid(play_l)
            go = p >= 0.5 if greedy else t.rand_like(p) < p
            logp_c = t.log_softmax(card_l + mask, 1)
            card = logp_c.argmax(1) if greedy else t.multinomial(logp_c.exp(), 1)[:, 0]
            _, _, tile_l = self.net(*inputs, card)
            legal = t.zeros_like(tile_l, dtype=t.bool)
            slots, going, chosen = {}, go.tolist(), card.tolist()
            for k, i in enumerate(idx):
                if going[k]:
                    slot = slots[k] = next(s for s, c in options[i].items() if c == chosen[k])
                    legal[k] = t.as_tensor(views[i].tiles(slot))
            some = legal.any(1)
            logp_t = t.log_softmax(t.where(legal | ~some[:, None], tile_l, t.full_like(tile_l, -1e9)), 1)
            tile = logp_t.argmax(1) if greedy else t.multinomial(logp_t.exp(), 1)[:, 0]
            pick = t.arange(len(idx), device=self.device)
            played = go & some
            logp = t.where(played, t.nn.functional.logsigmoid(play_l) + logp_c[pick, card] + logp_t[pick, tile],
                           t.nn.functional.logsigmoid(-play_l))
        tiles, logps, ps, some = tile.tolist(), logp.tolist(), p.tolist(), some.tolist()
        legal_cpu = legal.cpu()
        for k, i in enumerate(idx):
            if going[k] and not some[k]:
                continue                                  # it wanted a card with no legal tile: nothing to learn from
            act = S.Play(slots[k], tiles[k] % S.WIDTH, tiles[k] // S.WIDTH) if going[k] else None
            out[i] = act, {"x": rows[k], "go": going[k], "card": chosen[k] if going[k] else 0,
                           "cards": sorted(options[i].values()), "tile": tiles[k] if going[k] else 0,
                           "legal": legal_cpu[k] if going[k] else None, "logp": logps[k], "p": ps[k]}
        return out

    def __call__(self, view, rng):
        (act, record), = self.act([view], greedy=True)
        self.confidence = round(record["p"], 3) if record else None
        return act

    def save(self, path):
        self.B.save_weights(self.net, path)


def balance(view):
    return (sum(view.our_towers) - sum(view.their_towers)) / 3.0


_ASKING = None


def asking():
    """Threads that wait on the models' processes: two processes think at the same time instead of in turn."""
    global _ASKING
    if _ASKING is None:
        from concurrent.futures import ThreadPoolExecutor
        _ASKING = ThreadPoolExecutor(4, thread_name_prefix="model-ask")
    return _ASKING


def process_of(owner):
    """Which process a FirstLight network thinks in: a guest in its host's."""
    return id(owner.host) if getattr(owner, "host", None) is not None else id(owner)


def lockstep(jobs, engine, *, greedy=False, stop=lambda: False, on_frame=None, on_play=None,
             mirror=None, faults=None):
    """Plays jobs [(policies of seat 0 and 1, decks, seed)] side by side, one network call for all their decisions.

    -> [(fight or None for a fault, [seat 0's steps, seat 1's])], or None when stopped. A step is (record, balance).
    on_frame / on_play follow the first battle; mirror (royale.crforge_view.Mirror) shows it in CRForge's window.
    faults: a list that gets (job, why) for every battle that ended with no result.
    """
    Battle = S.BATTLES[engine]
    runs = [[fight, list(policies), [[], []], random.Random(seed)] for fight, (policies, _, seed)
            in zip(Battle.many([(pair, seed) for _, pair, seed in jobs]), jobs)]
    for fight, players, _, _ in runs:
        if fight is not None:
            players[:] = [p.begin(fight, seat) if hasattr(p, "begin") else p for seat, p in enumerate(players)]

    def period(p):
        return getattr(p, "period", None) or Battle.DECISION
    step, now = min([Battle.DECISION, *(period(p) for r in runs for p in r[1])]), -1
    if on_frame and runs and runs[0][0]:
        on_frame(runs[0][0])
    followed = runs[0][0] if mirror and runs else None
    if followed is not None:
        mirror.begin(jobs[0][1], jobs[0][2], [p.name for p in jobs[0][0]])
    while True:
        live = [r for r in runs if r[0] is not None and r[0].fault is None and not r[0].done]
        if not live:
            if faults is not None:
                faults += [(n, r[0].fault if r[0] is not None else "CRForge could not open this battle")
                           for n, r in enumerate(runs) if r[0] is None or r[0].fault is not None]
            return [(r[0] if r[0] is not None and r[0].fault is None else None, r[2]) for r in runs]
        if stop():
            return None
        now += 1
        asked, others, acts = {}, {}, {id(r): [None, None] for r in live}
        for r in live:
            for seat in (0, 1):
                player = r[1][seat]
                if now * step % period(player):
                    continue
                view = r[0].view(seat)
                if isinstance(player, TorchBoard):
                    asked.setdefault(id(player), (player, []))[1].append((r, seat, view))
                elif isinstance(player, FirstLightSeat):
                    others.setdefault(id(player.owner), (player.owner, []))[1].append((r, seat, view))
                else:
                    acts[id(r)][seat] = player(view, r[3])
        # One process answers one question at a time: its networks are asked in turn, other processes meanwhile.
        groups = {}
        for owner, rows in others.values():
            groups.setdefault(process_of(owner), []).append((owner, rows))

        def ask(group):
            return [(rows, owner.act([(r[1][seat], view) for r, seat, view in rows],
                                     True if owner.sample and not greedy else "play")) for owner, rows in group]
        answers = (list(asking().map(ask, groups.values())) if len(groups) > 1 else
                   [ask(g) for g in groups.values()])
        for rows, done in (pair for answer in answers for pair in answer):
            for (r, seat, view), act in zip(rows, done):
                acts[id(r)][seat] = act
                if r[0].tick >= FIRST_TICK:
                    r[2][seat].append((r[1][seat].id, balance(view)))
                if act is not None and on_play and r is runs[0]:
                    on_play(r[0], seat, act, S.played_card(view, act), None)
        for net, rows in asked.values():
            for (r, seat, view), (act, record) in zip(rows, net.act([v for _, _, v in rows], greedy)):
                acts[id(r)][seat] = act
                r[2][seat].append((record, balance(view)))
                if act is not None and on_play and r is runs[0]:
                    on_play(r[0], seat, act, S.played_card(view, act),
                            round(record["p"], 3))
        fights, plays = [r[0] for r in live], [acts[id(r)] for r in live]
        if followed is not None:
            mirror.step(followed, acts[id(runs[0])])
        if on_frame is None or live[0] is not runs[0]:
            Battle.step_many(fights, plays, step)
            if followed is not None and (followed.done or followed.fault):
                mirror.end(followed)
                followed = None
            continue
        for frame in range(step // Battle.FRAME):
            if stop():
                break
            Battle.step_many(fights, plays if not frame else [(None, None)] * len(fights), Battle.FRAME)
            if fights[0].fault is None:
                on_frame(fights[0])
            if fights[0].done or fights[0].fault:
                break


def score(candidate, opponent, pairs, seeds, engine, stop=lambda: False, batch=48, on_batch=None):
    """The candidate against the opponent, greedy, on seeds training never uses, from both seats."""
    jobs, seats = [], []
    for ours, theirs in pairs:
        for seed in seeds:
            for seat in (0, 1):
                jobs.append(((candidate, opponent)[::1 if seat == 0 else -1], (ours, theirs)[::1 if seat == 0 else -1],
                             seed))
                seats.append(seat)
    done = []
    for n in range(0, len(jobs), batch):
        part = lockstep(jobs[n:n + batch], engine, greedy=True, stop=stop)
        if part is None:
            return None
        # A result is read now: the next batch plays in these battles' place.
        done += [None if f is None else (f.winner(),) for f, _ in part]
        for p in {id(p): p for p in (candidate, opponent) if isinstance(p, FirstLight)}.values():
            p.forget()
        if on_batch:
            on_batch(len(done), len(jobs))
    won = [None if d is None else "draws" if d[0] is None else "wins" if d[0] == s else "losses"
           for d, s in zip(done, seats)]
    out = {k: won.count(k) for k in ("wins", "losses", "draws")}
    out["faults"], out["games"] = won.count(None), len(won) - won.count(None)
    out["win_rate"] = round(out["wins"] / out["games"], 3) if out["games"] else None
    out["win_rate_95"] = S.wilson(out["wins"], out["games"])
    return out


MODELS = Path.home() / ".CoC_Bot/models/ClashFarmer"      # a trained model under the name its user gave it


def run_name(title):
    """The folder, and the file, of a model with this name."""
    name = "".join(c if c.isascii() and c.isalnum() else "-" for c in title.strip())
    while "--" in name:
        name = name.replace("--", "-")
    return name.strip("-")[:60]


def publish(folder, home=None, inside=""):
    """The checkpoint in this folder as a file with its model's own name, and what it is beside it. -> the file"""
    row = json.loads((Path(folder) / "manifest.json").read_text(encoding="utf-8"))
    name = Path(folder).parent.name
    out = Path(home or MODELS) / name / inside
    out.mkdir(parents=True, exist_ok=True)
    source, file = Path(folder) / row["file"], out / f"{name}{Path(row['file']).suffix}"
    temporary = out / "new.tmp"
    shutil.copyfile(source, temporary)
    os.replace(temporary, file)
    temporary.write_text(json.dumps({**row, "file": file.name, "checkpoint": str(source)}, indent=1), encoding="utf-8")
    os.replace(temporary, out / "manifest.json")
    return file


def published(run, home=None):
    """The file publish made of this training's newest checkpoint, or None."""
    for file in sorted((Path(home or MODELS) / run).glob(f"{run}.*")):
        if file.suffix in (".pt", ".npz"):
            return file
    return None


def taken(run, home=HOME):
    """Whether a run of this name holds anything: a lock left by a training that ended at once does not count."""
    folder = Path(home) / run
    return folder.is_dir() and any(p.name != "training.lock" for p in folder.iterdir())


MODES = ("self", "frozen", "mix", "league")
STATE = "state.pt"


def newest(run, home=HOME):
    """(folder, manifest) of a run's last checkpoint that its training can go on from, or None."""
    for path in sorted((Path(home) / run).glob("*/manifest.json"), reverse=True):
        row = json.loads(path.read_text(encoding="utf-8"))
        if (path.parent / STATE).is_file() and sha256(path.parent / row["file"]) == row["sha256"]:
            return path.parent, row
    return None


class Trainer:
    model, file = "board", "weights.npz"

    def __init__(self, run, engine, deck, opponents, *, start=None, home=HOME, battles=16, seed=0, rivals=(),
                 mode="mix", title="", resume=None, scratch=False, held=None, **more):
        if mode not in MODES:
            raise ValueError(f"Unknown way to train: {mode}")
        self.engine, self.deck, self.opponents = engine, list(deck), dict(opponents)
        self.rivals, self.mode, self.title = list(rivals), mode, title or run
        self.scratch, self.held = scratch, held
        self.dir, self.battles, self.seed = Path(home) / run, battles, seed
        self.rng, self.iteration = random.Random(seed), 0
        self.totals = {"battles": 0, "wins": 0, "losses": 0, "draws": 0, "faults": 0, "decisions": 0, "updates": 0,
                       "seconds": 0.0}
        self.league, self.skipped = None, {}             # skipped: {deck: why it is not played}
        self.prepare(start, **more)
        self.policy.check_deck(self.deck)
        if mode != "league":
            self.opponents = self.playable(self.opponents)
        if resume:
            folder, row = resume
            self.iteration, self.totals = row["iteration"], {**self.totals, **row.get("totals", {})}
            self.rng = random.Random(f"{seed}/{self.iteration}")
            self.go_on(folder)
        elif scratch:
            self.begin_again()
        if mode == "league":
            row = resume[1] if resume else {}
            self.league = league.League([*self.rivals, self.start], self.opponents, row.get("league"),
                                        self.policy, self.deck)
            if not any(self.league.fits.values()):
                raise ValueError("No rival can play any of the decks against this deck: "
                                 + "; ".join(f"{d}: {w}" for r in self.league.skipped.values() for d, w in r.items())[:600])
            paused = [str(resume[0] / self.file)] if resume and self.iteration % league.EVERY == 0 else []
            for path in (*row.get("versions", ()), *paused):
                if Path(path).is_file():
                    self.remember(path)
        self.settle()

    def playable(self, opponents):
        """The rivals' decks every model of this training can play, and read: the others are left out, and why is kept."""
        kept = {}
        for name, cards in opponents.items():
            # each rival plays this deck and reads ours; the learner reads it, and plays it too when it plays both sides
            problems = [match_problem(r, cards, self.deck) for r in (self.rivals or [self.start])]
            if self.plays_both():
                problems.append(match_problem(self.policy, cards, self.deck))
            if hasattr(self.policy, "check_sight"):
                try:
                    self.policy.check_sight(cards)
                except ValueError as error:
                    problems.append(str(error))
            why = next(filter(None, problems), "")
            if why:
                self.skipped[name] = why
            else:
                kept[name] = cards
        if not kept:
            raise ValueError("None of the rivals' decks can be played against this deck: "
                             + "; ".join(f"{n}: {w}" for n, w in self.skipped.items())[:600])
        return kept

    def settle(self):
        """The networks that can live in the process of the one that learns."""
        for m in {id(p): p for p in (self.start, *(self.league.members if self.league else self.rivals))}.values():
            if isinstance(m, FirstLight) and isinstance(self.policy, FirstLight) and m is not self.policy \
                    and m.runtime == self.policy.runtime and m.process is None:
                m.host = self.policy

    def version(self, path):
        """An older version of the one that learns, to play against."""
        return TorchBoard(path, self.policy.device)

    def remember(self, path):
        older = self.version(path)
        older.kind, older.older = f"{self.model}|{path}", str(path)
        self.league.add(older)
        self.settle()
        for m in [m for m in self.league.members if hasattr(m, "older")][:-league.VERSIONS]:
            if isinstance(m, FirstLight):
                m.close()
            self.league.members.remove(m)

    def versions(self):
        return [m.older for m in self.league.members if hasattr(m, "older")] if self.league else []

    def close(self):
        for m in (self.policy, self.start, *(self.league.members if self.league else self.rivals)):
            if isinstance(m, FirstLight):
                m.close()

    def plays_both(self):
        """Whether it is ever made to play the rivals' decks too."""
        return self.mode != "league" and (self.mode != "frozen" or not self.rivals)

    def prepare(self, start, device=None, lr=1e-4):
        import torch
        self.torch = torch
        torch.manual_seed(self.seed)
        self.parent = start = Path(start or START)
        self.policy, self.start = TorchBoard(start, device), TorchBoard(start, device)
        self.critic = self.policy.B.load(str(start), int(max(self.policy.vocab.values())) + 1).to(self.policy.device)
        torch.nn.init.zeros_(self.critic.play.weight)
        torch.nn.init.zeros_(self.critic.play.bias)
        self.optimizer = torch.optim.AdamW([*self.policy.net.parameters(), *self.critic.parameters()], lr=lr,
                                           weight_decay=0.0)

    def begin_again(self):
        """Nothing of what it was taught before is kept."""
        for net in (self.policy.net, self.critic):
            for m in net.modules():
                if hasattr(m, "reset_parameters"):
                    m.reset_parameters()

    def keep_state(self, folder):
        self.torch.save({"critic": self.critic.state_dict(), "optimizer": self.optimizer.state_dict()}, folder / STATE)

    def go_on(self, folder):
        state = self.torch.load(folder / STATE, map_location=self.policy.device, weights_only=True)
        learned = TorchBoard(folder / self.file, self.policy.device)
        self.policy.net.load_state_dict(learned.net.state_dict())
        self.critic.load_state_dict(state["critic"])
        self.optimizer.load_state_dict(state["optimizer"])

    def exploring(self, on):
        self.policy.net.eval()

    def collect(self, **watch):
        """-> (what there is to learn from, battle statistics) or None when stopped."""
        jobs, learns = [], []
        # One rival a round: every network that is open holds gigabytes.
        free = resources.free_gb()
        low = free is not None and free < (resources.ROOM_GB if getattr(self.policy, "process", None) else
                                           resources.ROOM_GB + resources.NETWORK_GB)
        fixed = (self.league.rival(self.rng, (lambda m: not isinstance(m, FirstLight) or m.host) if low else lambda m: True)
                 if self.league else self.rng.choice(self.rivals or [self.start]))
        for n in range(self.battles):
            name, theirs = self.league.deck(self.rng, fixed) if self.league else (
                self.rng.choice(sorted(self.opponents.items())))
            against = self.mode in ("frozen", "league") or (self.mode == "mix" and n % 3 == 2)
            rival = fixed if against else self.policy
            seat = self.rng.randrange(2)
            players, pair = (self.policy, rival), (self.deck, theirs)
            step = 1 if seat == 0 else -1
            jobs.append((players[::step], pair[::step], TRAIN_SEEDS + self.rng.randrange(10 ** 9)))
            learns.append(((seat,) if against else (0, 1), seat, rival.name if against else "", name))
        self.exploring(True)
        faults = []
        try:
            done = lockstep(jobs, self.engine, faults=faults, **watch)
        finally:
            self.exploring(False)
            self.rest()
        if done is None:
            return None
        data, stats = [], {"battles": 0, "faults": 0, "wins": 0, "losses": 0, "draws": 0, "return": 0.0,
                       "battle_seconds": 0.0, "steps": 0, "by": {}}
        trajectories = []
        for (fight, steps), (seats, seat, rival, theirs) in zip(done, learns):
            if fight is None:
                stats["faults"] += 1
                continue
            won = fight.winner()
            stats["battles"] += 1
            how = "draws" if won is None else "wins" if won == seat else "losses"
            stats[how] += 1
            stats["battle_seconds"] += fight.view(0).seconds
            stats["steps"] += fight.tick
            row = stats["by"].setdefault(f"{rival}|{theirs}", {"wins": 0, "losses": 0, "draws": 0})
            row[how] += 1
            for s in seats:
                final = 0.0 if won is None else 1.0 if won == s else -1.0
                trajectories.append((steps[s], balance(fight.view(s)), final))
        self._advantages(trajectories, data, stats)
        if self.league:
            self.league.played(stats["by"])
        stats["rival"] = fixed.name if any(len(seats) == 1 for seats, *_ in learns) else ""
        stats["fault_notes"] = []
        for n, why in faults:
            _, _, rival, theirs = learns[n]
            stats["fault_notes"].append(f"{rival or 'itself'} · {theirs}: {why}")
            if self.league and rival:
                self.league.drop(rival, theirs, why)
        stats["fault_notes"] = sorted(set(stats["fault_notes"]))[:3]
        return data, stats

    def rest(self):
        """Nothing but what learns is kept open when there is not much memory left."""
        free = resources.free_gb()
        for other in {id(p): p for p in (*(self.league.members if self.league else self.rivals), self.start)}.values():
            if isinstance(other, FirstLight):
                other.close() if len(self.rivals) > 1 or self.league or (free is not None and free < 4.0) else other.forget()

    def _advantages(self, trajectories, data, stats):
        t = self.torch
        for steps, last, final in trajectories:
            # Waiting with nothing to play is no decision: its reward counts for the decision before it.
            kept = [(r, b) for r, b in steps if r is not None]
            if not kept:
                continue
            after = [b for _, b in kept[1:]] + [last]
            rewards = [SHAPING * (b - a) for (_, a), b in zip(kept, after)]
            rewards[-1] += final
            stats["return"] += sum(rewards) / len(trajectories)
            with t.no_grad():
                rows = self.policy.batch([r["x"] for r, _ in kept])
                values = self.critic(*rows, t.zeros(len(kept), dtype=t.int64, device=self.policy.device))[0].tolist()
            advantage, following = 0.0, 0.0
            for (record, _), reward, value in reversed(list(zip(kept, rewards, values))):
                advantage = reward + GAMMA * following - value + GAMMA * LAMBDA * advantage
                following = value
                data.append({**record, "advantage": advantage, "return": advantage + value})

    def update(self, data, epochs=3, size=512):
        t, net, critic, device = self.torch, self.policy.net, self.critic, self.policy.device
        adv = t.tensor([d["advantage"] for d in data], device=device)
        adv = (adv - adv.mean()) / (adv.std() + 1e-6)
        old = t.tensor([d["logp"] for d in data], device=device)
        ret = t.tensor([d["return"] for d in data], device=device)
        none = t.ones(S.WIDTH * S.HEIGHT, dtype=t.bool)
        sums, n, stopped = {"policy_loss": 0.0, "value_loss": 0.0, "kl": 0.0}, 0, False
        for _ in range(epochs):
            for ix in t.randperm(len(data)).split(size):
                part = [data[i] for i in ix.tolist()]
                at = ix.to(device)
                x = self.policy.batch([d["x"] for d in part])
                go = t.tensor([d["go"] for d in part], device=device)
                card = t.tensor([d["card"] for d in part], device=device)
                tile = t.tensor([d["tile"] for d in part], device=device)
                legal = t.stack([d["legal"] if d["legal"] is not None else none for d in part]).to(device)
                play_l, card_l, tile_l = net(*x, card)
                mask = t.full_like(card_l, -1e9)
                for k, d in enumerate(part):
                    mask[k, d["cards"]] = 0.0
                    if not d["go"]:
                        mask[k, 0] = 0.0              # its card is the "none" id: not used below
                pick = t.arange(len(part), device=device)
                lc = t.log_softmax(card_l + mask, 1)[pick, card]
                lt = t.log_softmax(t.where(legal, tile_l, t.full_like(tile_l, -1e9)), 1)[pick, tile]
                F = t.nn.functional
                logp = t.where(go, F.logsigmoid(play_l) + lc + lt, F.logsigmoid(-play_l))
                ratio = (logp - old[at]).exp()
                kl = float((old[at] - logp).mean().detach())
                a = adv[at]
                policy_loss = -t.min(ratio * a, ratio.clamp(1 - CLIP, 1 + CLIP) * a).mean()
                # how undecided it is between playing and waiting: kept above zero so it goes on trying both
                entropy = -(t.sigmoid(play_l) * F.logsigmoid(play_l)
                            + t.sigmoid(-play_l) * F.logsigmoid(-play_l)).mean()
                value = critic(*x, t.zeros_like(card))[0]
                value_loss = (value - ret[at]).pow(2).mean()
                if kl > 1.5 * TARGET_KL:
                    stopped = True
                    break
                self.optimizer.zero_grad()
                (policy_loss + 0.5 * value_loss - 0.005 * entropy).backward()
                t.nn.utils.clip_grad_norm_([*net.parameters(), *critic.parameters()], 1.0)
                self.optimizer.step()
                n += 1
                for k, v in (("policy_loss", policy_loss.item()), ("value_loss", value_loss.item()), ("kl", kl)):
                    sums[k] += v
            if stopped:
                break
        return {**{k: round(v / max(1, n), 5) for k, v in sums.items()}, "updates": n, "decisions": len(data)}

    def iterate(self, on_update=None, **watch):
        """One round of battles and learning -> its statistics, or None when stopped."""
        started = time.perf_counter()
        got = self.collect(**watch)
        if got is None:
            return None
        data, stats = got
        if not data:
            raise RuntimeError("no battle of this round gave anything to learn from")
        played = time.perf_counter() - started
        if on_update:
            on_update()
        stats.update(self.update(data))
        self.iteration += 1
        seconds = time.perf_counter() - started
        for name in self.totals:
            self.totals[name] = round(self.totals[name] + (seconds if name == "seconds" else stats.get(name, 0)), 1)
        stats.update(iteration=self.iteration, seconds=round(seconds, 2), play_seconds=round(played, 2),
                     battle_speed=round(stats["battle_seconds"] / played, 1), totals=dict(self.totals))
        stats["return"] = round(stats["return"], 4)
        if getattr(self.policy, "plans", None) is not None:  # how many of its decisions held more than one action
            stats["plans"] = dict(self.policy.plans)
        stats["decisions_per_s"] = round(len(data) / seconds)
        stats["steps_per_s"] = round(stats["steps"] / played)
        stats["battles_per_minute"] = round(60 * stats["battles"] / seconds, 1)
        return stats

    def checkpoint(self, stats, evaluation=None):
        folder = self.dir / f"{self.iteration:05d}"
        folder.mkdir(parents=True, exist_ok=False)
        self.save(folder)
        manifest = {"schema": "sim-checkpoint/1", "model": self.model, "file": self.file, "view": S.SCHEMA,
                    "engine": self.engine, "data_version": S.data_version(self.engine),
                    "licence": next(r["licence"] for r in S.status() if r["key"] == self.engine),
                    "iteration": self.iteration, "deck": self.deck, "opponents": self.opponents, "seed": self.seed,
                    "against": ", ".join(r.name for r in self.rivals) or None, "mode": self.mode, "title": self.title,
                    "rivals": [f"{getattr(r, 'kind', r.name)}" for r in self.rivals], "parallel": self.battles,
                    "scratch": self.scratch, "held": self.held, "versions": self.versions(),
                    "league": self.league.record if self.league else None,
                    "started_from": str(self.parent), "started_from_sha256": sha256(self.parent),
                    "sha256": sha256(folder / self.file), "stats": stats, "evaluation": evaluation,
                    "battles": self.totals["battles"], "totals": self.totals,
                    "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
        temporary = folder / "manifest.tmp"
        temporary.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        os.replace(temporary, folder / "manifest.json")
        for old in self.dir.glob(f"*/{STATE}"):           # only the newest is gone on from
            if old.parent != folder:
                old.unlink()
        if self.league and self.iteration % league.EVERY == 0:
            self.remember(folder / self.file)
        return folder

    def save(self, folder):
        self.policy.save(folder / self.file)
        self.keep_state(folder)


class FirstLightTrainer(Trainer):
    """A FirstLight model learning on CRForge, by FirstLight's own PPO, in the model's own process.

    Its rewards are like FirstLight's: the battle's result, and a little for the towers on the way.
    """

    file, shaping, keep = "policy.pt", 0.05, 2

    def prepare(self, start, key):
        from royale import firstlight_sim
        if self.engine != "crforge":
            raise ValueError("FirstLight models train on CRForge only")
        self.model = key
        self.policy, self.start = firstlight_sim.policy(key, start), firstlight_sim.policy(key, start)
        self.parent = self.policy.weights

    def save(self, folder):
        self.policy.ask({"op": "save", "path": str(folder / self.file), "state": str(folder / STATE)})

    def go_on(self, folder):
        from royale import firstlight_sim
        self.policy = firstlight_sim.policy(self.model, folder / self.file)
        self.policy.ask({"op": "restore", "path": str(folder / STATE)})

    def version(self, path):
        from royale import firstlight_sim
        return firstlight_sim.policy(self.model, path)

    def begin_again(self):
        self.policy.ask({"op": "scratch", "seed": self.seed})

    def exploring(self, on):
        self.policy.sample = on

    def _advantages(self, trajectories, data, stats):
        self.rewards = {}
        for steps, last, final in trajectories:
            if not steps:
                continue
            after = [b for _, b in steps[1:]] + [last]
            row = [self.shaping * (b - a) for (_, a), b in zip(steps, after)]
            row[-1] += final
            self.rewards[steps[0][0]] = row
            data.extend(row)
            stats["return"] += sum(row) / len(trajectories)

    def update(self, data):
        stats = self.policy.ask({"op": "learn", "rewards": self.rewards})["stats"]
        return {k: round(v, 5) if isinstance(v, float) else v for k, v in stats.items()}

    def checkpoint(self, stats, evaluation=None):
        folder = super().checkpoint(stats, evaluation)
        # Each is 16 MB or more: one that was never measured goes when newer ones are there.
        names = sorted(p.parent for p in self.dir.glob("*/manifest.json"))
        unmeasured = [p for p in names if not json.loads((p / "manifest.json").read_text("utf-8"))["evaluation"]]
        for old in unmeasured[:-self.keep]:
            if (old / "comparison.json").is_file() or str(old / self.file) in self.versions():
                continue
            for name in (self.file, "manifest.json", STATE):
                (old / name).unlink(missing_ok=True)
            old.rmdir()
        return folder


def checkpoints(home=HOME):
    """Every finished checkpoint whose weights are still the ones its manifest describes, newest first."""
    out = []
    for path in Path(home).glob("*/*/manifest.json"):
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            weights = path.with_name(row.get("file", "weights.npz"))
            if row["schema"] == "sim-checkpoint/1" and sha256(weights) == row["sha256"]:
                compared = path.with_name("comparison.json")
                out.append({**row, "path": str(weights), "run": path.parent.parent.name,
                            "goes_on": path.with_name(STATE).is_file(),
                            "comparison": json.loads(compared.read_text(encoding="utf-8"))
                            if compared.is_file() else None,
                            "name": f"{path.parent.parent.name}/{path.parent.name}"})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda r: r["created"], reverse=True)


def lead(evaluation):
    """How good an evaluation is proven to be: the low end of its win rate's range."""
    return evaluation["win_rate_95"][0] if evaluation and evaluation.get("games") else -1.0


def best(rows):
    """The measured checkpoint that did best against the weights it started from, or None."""
    return max((r for r in rows if lead(r.get("evaluation")) >= 0), key=lambda r: lead(r["evaluation"]), default=None)
