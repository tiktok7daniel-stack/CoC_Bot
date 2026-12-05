"""Compare the installed Native Brain against waiting in seeded simulator positions."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
SITUATIONS = (
    ("hog", "hog_rider", ("cannon", "knight", "giant", "fireball"), 5.),
    ("balloon", "balloon", ("musketeer", "minions", "giant", "fireball"), 5.),
    ("mini_pekka", "mini_pekka", ("knight", "witch", "cannon", "fireball"), 6.),
    ("giant", "giant", ("mini_pekka", "musketeer", "cannon", "fireball"), 7.),
    ("musketeer", "musketeer", ("fireball", "witch", "minions", "giant"), 5.),
    ("empty_high_elixir", None, ("giant", "witch", "fireball", "cannon"), 9.),
    ("empty_low_elixir", None, ("giant", "witch", "fireball", "cannon"), 3.),
    ("hog_without_elixir", "hog_rider", ("cannon", "knight", "giant", "fireball"), 1.),
)


def towers(env, side):
    return sum(max(0, env.get_tower_hp(side, slot)) for slot in (0, 1, 2))


def run(clash_ai, seeds):
    # Import NumPy and torch before adding either source tree to the module path.
    import torch

    torch.set_num_threads(1)
    sys.path[:0] = [str(ROOT / "src"), str(clash_ai)]
    from clashai.brain import Brain, Seen
    from clashai.tiles import PHONE
    from royale import engine, exit_train
    from royale.deck_catalog import display_cards, variant_key
    from royale.model_manager import NATIVE
    from royale.native_training import inspect_play

    assert engine.selftest(), "The offline battle simulator failed its self-test"
    ids = {variant_key(name): forms[0] for name, forms in engine.card_ids().items()}
    module = engine.module()
    ours = [ids[variant_key(card)] for card in NATIVE]
    enemy = engine._filler_deck(module, [ids[variant_key(threat)] for _, threat, _, _ in SITUATIONS if threat])
    costs = {variant_key(card): cost for card, _, _, _, cost in display_cards(NATIVE)}
    deck = set(map(variant_key, NATIVE))
    brain = Brain()
    assert brain.placer is not None, "Install the local Native placement checkpoint before benchmarking"
    for seed in range(seeds):
        for name, threat, original_hand, elixir in SITUATIONS:
            for lane, column in enumerate((3, 14)):
                env = module.ClashRoyaleEnv(ours, enemy, 3600)
                env.seed(seed)
                env.reset()
                hand = original_hand[seed % 4:] + original_hand[:seed % 4]
                assert env.set_hand_for_team(0, [ids[variant_key(name)] for name in hand])
                env.set_elixir_for_team(0, elixir)
                hand = [name.replace("_", "-") for name in hand]
                seen = []
                if threat:
                    x, y = engine.eng_xy(column, 17)
                    env.inject(ids[variant_key(threat)], x, y, 1, -1.0, 0)
                    seen = [Seen(threat.replace("_", "-"), True, *PHONE.center(column, 14))]
                # Each branch starts from this exact simulator state and observes the same hand.
                policy = Brain()
                ready = [costs[variant_key(card)] <= elixir for card in hand]
                start = perf_counter()
                proposal = policy.decide(seen, hand, ready, elixir, now=30.)
                decision_ms = (perf_counter() - start) * 1000
                move, reason = inspect_play({
                    "outcome": "proposal" if proposal else "brain_returned_none", "native_battle": True,
                    "battle_evidence": {"hand": [[card, yes] for card, yes in zip(hand, ready)], "elixir": elixir},
                    "decision": vars(proposal) if proposal else None,
                }, deck, costs)
                baseline = exit_train._rollout(env, 0, None)
                action = None if move is None else (move[0], *engine.eng_xy(proposal.tile[0], 31 - proposal.tile[1]))
                projected = exit_train._rollout(env, 0, action) if action else baseline
                yield {"seed": seed, "lane": lane, "position": name, "hand": hand,
                       "card": proposal.card if proposal else None, "tile": proposal.tile if proposal else None,
                       "admitted": action is not None, "reason": reason, "decision_ms": round(decision_ms, 3),
                       "our_hp_saved": towers(projected, 0) - towers(baseline, 0),
                       "extra_enemy_damage": towers(baseline, 1) - towers(projected, 1),
                       "elixir_spent": costs[variant_key(proposal.card)] if action else 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clash-ai", type=Path, required=True)
    parser.add_argument("--seeds", type=int, default=3)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.seeds < 1:
        parser.error("--seeds must be positive")
    clash_ai = args.clash_ai.resolve()
    checkpoint = clash_ai / "models" / "placement" / "model.pt"
    with checkpoint.open("rb") as file:
        sha = hashlib.file_digest(file, "sha256").hexdigest()
    report = {"placement_sha256": sha, "rollout": "10-second paired snapshots, no follow-up actions",
              "observations": "simulator truth at six scripted positions; no vision",
              "rows": list(run(clash_ai, args.seeds))}
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{len(report['rows'])} paired simulator positions")


if __name__ == "__main__":
    main()
