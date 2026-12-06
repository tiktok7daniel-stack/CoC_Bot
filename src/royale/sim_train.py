"""Self-play training of the board network (PPO) on what a player sees.

Both seats are played by the network being trained, or one by the network it started from. The inputs come from
royale.simulation.SeatView only, so nothing the opponent hides ever reaches the network. The reward is the result of
the battle (+1 / -1) plus the change of the tower balance.

Every iteration is a checkpoint of its own under ~/.CoC_Bot/royale_ai/sim/<run>/: weights.npz and manifest.json. The
network the bot plays with is never touched.
"""
import hashlib
import json
import os
import random
import time
from pathlib import Path

from royale import simulation as S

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
        unknown = [c for c in deck if self.card_id(c) == 1]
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


def lockstep(jobs, engine, *, greedy=False, stop=lambda: False, on_frame=None, on_play=None):
    """Plays jobs [(policies of seat 0 and 1, decks, seed)] side by side, one network call for all their decisions.

    -> [(fight or None for a fault, [seat 0's steps, seat 1's])], or None when stopped. A step is (record, balance).
    on_frame / on_play follow the first battle.
    """
    Battle = S.BATTLES[engine]
    runs = [[fight, policies, [[], []], random.Random(seed)] for fight, (policies, _, seed)
            in zip(Battle.many([(pair, seed) for _, pair, seed in jobs]), jobs)]
    if on_frame and runs and runs[0][0]:
        on_frame(runs[0][0])
    while True:
        live = [r for r in runs if r[0] is not None and r[0].fault is None and not r[0].done]
        if not live:
            return [(r[0] if r[0] is not None and r[0].fault is None else None, r[2]) for r in runs]
        if stop():
            return None
        asked, acts = {}, {id(r): [None, None] for r in live}
        for r in live:
            for seat in (0, 1):
                view = r[0].view(seat)
                if isinstance(r[1][seat], TorchBoard):
                    asked.setdefault(id(r[1][seat]), (r[1][seat], []))[1].append((r, seat, view))
                else:
                    acts[id(r)][seat] = r[1][seat](view, r[3])
        for net, rows in asked.values():
            for (r, seat, view), (act, record) in zip(rows, net.act([v for _, _, v in rows], greedy)):
                acts[id(r)][seat] = act
                r[2][seat].append((record, balance(view)))
                if act is not None and on_play and r is runs[0]:
                    on_play(r[0], seat, act, next(c.card for c in view.hand if c.slot == act.slot),
                            round(record["p"], 3))
        fights, plays = [r[0] for r in live], [acts[id(r)] for r in live]
        if on_frame is None or live[0] is not runs[0]:
            Battle.step_many(fights, plays, Battle.DECISION)
            continue
        for frame in range(Battle.DECISION // Battle.FRAME):
            if stop():
                break
            Battle.step_many(fights, plays if not frame else [(None, None)] * len(fights), Battle.FRAME)
            if fights[0].fault is None:
                on_frame(fights[0])
            if fights[0].done or fights[0].fault:
                break


def score(candidate, opponent, pairs, seeds, engine, stop=lambda: False, batch=48):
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
    won = [None if d is None else "draws" if d[0] is None else "wins" if d[0] == s else "losses"
           for d, s in zip(done, seats)]
    out = {k: won.count(k) for k in ("wins", "losses", "draws")}
    out["faults"], out["games"] = won.count(None), len(won) - won.count(None)
    out["win_rate"] = round(out["wins"] / out["games"], 3) if out["games"] else None
    out["win_rate_95"] = S.wilson(out["wins"], out["games"])
    return out


class Trainer:
    def __init__(self, run, engine, deck, opponents, *, start=START, home=HOME, battles=16, device=None, seed=0,
                 lr=1e-4):
        import torch
        self.torch, self.engine, self.deck, self.opponents = torch, engine, list(deck), dict(opponents)
        self.dir, self.battles, self.seed = Path(home) / run, battles, seed
        torch.manual_seed(seed)
        self.rng = random.Random(seed)
        self.parent = Path(start)
        self.policy, self.start = TorchBoard(start, device), TorchBoard(start, device)
        for cards in (self.deck, *self.opponents.values()):
            self.policy.check_deck(cards)
        self.critic = self.policy.B.load(str(start), int(max(self.policy.vocab.values())) + 1).to(self.policy.device)
        torch.nn.init.zeros_(self.critic.play.weight)
        torch.nn.init.zeros_(self.critic.play.bias)
        self.optimizer = torch.optim.AdamW([*self.policy.net.parameters(), *self.critic.parameters()], lr=lr,
                                           weight_decay=0.0)
        self.iteration = 0

    def collect(self, **watch):
        """-> (records with their advantage and return, battle statistics) or None when stopped."""
        jobs, learns = [], []
        for n in range(self.battles):
            name, theirs = self.rng.choice(sorted(self.opponents.items()))
            against_start = n % 3 == 2
            seat = self.rng.randrange(2)
            players, pair = (self.policy, self.start if against_start else self.policy), (self.deck, theirs)
            step = 1 if seat == 0 else -1
            jobs.append((players[::step], pair[::step], TRAIN_SEEDS + self.rng.randrange(10 ** 9)))
            learns.append(((seat,) if against_start else (0, 1), seat))
        self.policy.net.eval()
        done = lockstep(jobs, self.engine, **watch)
        if done is None:
            return None
        data, stats = [], {"battles": 0, "faults": 0, "wins": 0, "losses": 0, "draws": 0, "return": 0.0}
        trajectories = []
        for (fight, steps), (seats, seat) in zip(done, learns):
            if fight is None:
                stats["faults"] += 1
                continue
            won = fight.winner()
            stats["battles"] += 1
            stats["draws" if won is None else "wins" if won == seat else "losses"] += 1
            for s in seats:
                final = 0.0 if won is None else 1.0 if won == s else -1.0
                trajectories.append((steps[s], balance(fight.view(s)), final))
        self._advantages(trajectories, data, stats)
        return data, stats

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

    def iterate(self, **watch):
        """One round of battles and learning -> its statistics, or None when stopped."""
        started = time.perf_counter()
        got = self.collect(**watch)
        if got is None:
            return None
        data, stats = got
        if not data:
            raise RuntimeError("no battle of this round gave anything to learn from")
        played = time.perf_counter() - started
        stats.update(self.update(data))
        self.iteration += 1
        seconds = time.perf_counter() - started
        stats.update(iteration=self.iteration, seconds=round(seconds, 2), play_seconds=round(played, 2))
        stats["return"] = round(stats["return"], 4)
        stats["decisions_per_s"] = round(len(data) / seconds)
        return stats

    def checkpoint(self, stats, evaluation=None):
        folder = self.dir / f"{self.iteration:05d}"
        folder.mkdir(parents=True, exist_ok=False)
        self.policy.save(folder / "weights.npz")
        manifest = {"schema": "sim-checkpoint/1", "model": "board", "view": S.SCHEMA, "engine": self.engine,
                    "data_version": S.data_version(self.engine),
                    "licence": next(r["licence"] for r in S.status() if r["key"] == self.engine),
                    "iteration": self.iteration, "deck": self.deck, "opponents": self.opponents, "seed": self.seed,
                    "started_from": str(self.parent), "started_from_sha256": sha256(self.parent),
                    "sha256": sha256(folder / "weights.npz"), "stats": stats, "evaluation": evaluation,
                    "created": time.strftime("%Y-%m-%dT%H:%M:%S")}
        temporary = folder / "manifest.tmp"
        temporary.write_text(json.dumps(manifest, indent=1), encoding="utf-8")
        os.replace(temporary, folder / "manifest.json")
        return folder


def checkpoints(home=HOME):
    """Every finished checkpoint whose weights are still the ones its manifest describes, newest first."""
    out = []
    for path in Path(home).glob("*/*/manifest.json"):
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
            if row["schema"] == "sim-checkpoint/1" and sha256(path.with_name("weights.npz")) == row["sha256"]:
                out.append({**row, "path": str(path.with_name("weights.npz")),
                            "name": f"{path.parent.parent.name}/{path.parent.name}"})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(out, key=lambda r: r["created"], reverse=True)
