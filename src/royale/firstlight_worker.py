"""FirstLight V4 adapter for complete reviewed public replay observations."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from model_stop import StopSignal
from firstlight_decks import reviewed_deck
from observation_contract import firstlight_evidence


def analyze(args, stop, send):
    sys.path.insert(0, str(args.root))
    from integration.benchmark_policy import REVISION, validate_schedule, verified_checkpoint
    from integration.replay_observation import validate_record

    upstream = args.root / "upstream/firstlight"
    revision = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()
    if revision != REVISION:
        raise ValueError("Unexpected FirstLight source revision")
    checkpoint, digest = verified_checkpoint(args.model, args.root)
    sys.path.insert(0, str(upstream))

    import torch
    from native_runner.contracts import EpisodeConfigV1, ObservationV1
    from native_runner.training.v4.expert import FIRST_POLICY_DECISION_TICK, POLICY_DECISION_TICKS
    from native_runner.training.v4.policy_session import load_policy_v4
    from native_runner.training.v4.serve_policy import PolicyService
    from native_runner.training.v4.factory import production_semantic_bundle

    data = json.loads(args.record.read_text(encoding="utf-8-sig"))
    owner, expected_deck, _ = reviewed_deck(data, args.model)
    episode = EpisodeConfigV1.from_mapping(data["episode"])
    if episode.tick_ms != 50 or episode.decision_hz != 20.0 / POLICY_DECISION_TICKS:
        raise ValueError("Replay timing differs from the FirstLight V4 policy")
    supported = production_semantic_bundle().card_specs
    unsupported = (set(episode.deck0) | set(episode.deck1)) - supported.keys()
    if unsupported:
        raise ValueError(f"Cards outside the pinned FirstLight ruleset: {sorted(unsupported)}")
    raw = data["observations"]
    observations = [validate_record({"source": data["source"], "observation": item},
                                    ObservationV1.from_mapping) for item in raw]
    validate_schedule(observations, FIRST_POLICY_DECISION_TICK, POLICY_DECISION_TICKS)
    for item, observation in zip(raw, observations):
        player = next(player for player in item["players"] if player["owner"] == observation.owner)
        if tuple(player["deck"]) != expected_deck or observation.ruleset_id != episode.ruleset_id:
            raise ValueError("Replay deck or ruleset changed")
    initial = data["initial_elixir"]
    if set(initial) != {"0", "1"} or any(type(v) not in (int, float) or not 0 <= v <= 10 for v in initial.values()):
        raise ValueError("Explicit initial elixir for both players is required")
    if args.device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA is unavailable for FirstLight")

    torch.set_num_threads(1)
    loaded = load_policy_v4(checkpoint, device=args.device)
    if loaded.checkpoint_sha256 != digest:
        raise RuntimeError("Loaded FirstLight checkpoint changed")
    send({"status": f"{loaded.checkpoint_id} · {args.device} · reviewed replay"})
    service = PolicyService(loaded, device=args.device, sample=False)
    count = 0
    try:
        service.handle({"op": "start", "episode": data["episode"], "observation": raw[0],
                        "initial_elixir": initial})
        for item, observation in zip(raw[1:], observations[1:]):
            if stop.is_set():
                break
            active = observation.tick >= FIRST_POLICY_DECISION_TICK
            result = service.handle({"op": "act" if active else "observe", "observation": item})
            if active:
                count += 1
                actions = result["actions"]
                proposals = [action for action in actions if action.get("kind") != "wait"]
                send({"outcome": "proposal" if proposals else "neural_wait", "frame": observation.tick,
                      "inference_ms": result["inference_ms"], "actions": proposals,
                      "battle_evidence": firstlight_evidence(item, owner).summary(),
                      "execution_preview": {"status": "control_disabled", "space": "firstlight_v4"}})
    finally:
        service.end()
    send({"status": f"{count} FirstLight decisions · 0 game inputs"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--record", type=Path, required=True)
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--stop-file", type=Path)
    args = parser.parse_args()
    stop = StopSignal(args.stop_file)
    try:
        analyze(args, stop, lambda event: print(json.dumps(event, allow_nan=False), flush=True))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
