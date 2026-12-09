"""FirstLight V4 adapter for complete reviewed public replay observations."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from model_stop import StopSignal
from firstlight_decks import EVERLIGHT_DELAY_TICKS, reviewed_deck, validate_delayed_observation
from observation_contract import firstlight_evidence


EVERLIGHT_REVISION = "d29716d57ee32a9d39ff92bf513aea1b0f3f1d23"
EVERLIGHT_SHA256 = "39e3a6e9929227aea0ad9841c5aa050ac10fa0061b8aa969708331a0f73adf12"


def everlight_checkpoint(path):
    if path is None or not path.is_file() or path.stat().st_size != 67_338_476:
        raise ValueError("Local Everlight checkpoint is missing or differs from the release size.")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != EVERLIGHT_SHA256:
            raise ValueError("Local Everlight checkpoint differs from the release SHA-256.")
    return path, EVERLIGHT_SHA256


def analyze(args, stop, send):
    sys.path.insert(0, str(args.root))
    from integration.benchmark_policy import REVISION, validate_schedule, verified_checkpoint
    from integration.replay_observation import validate_record

    delayed = args.model == "everlight"
    upstream = args.runtime if delayed else args.root / "upstream/firstlight"
    if upstream is None:
        raise ValueError("The pinned yes-delay source is required for Everlight.")
    revision = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()
    if revision != (EVERLIGHT_REVISION if delayed else REVISION):
        raise ValueError("Unexpected FirstLight source revision")
    if delayed:
        subprocess.run(["git", "-C", str(upstream), "diff", "--quiet", "HEAD", "--", "native_runner"], check=True)
        checkpoint, digest = everlight_checkpoint(args.checkpoint)
    else:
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
    if delayed:
        from native_runner.cr_native_env import COMMAND_EXECUTION_DELAY_TICKS

        if COMMAND_EXECUTION_DELAY_TICKS != EVERLIGHT_DELAY_TICKS:
            raise ValueError("Everlight runtime has a different command delay.")
        for item in raw:
            validate_delayed_observation(item)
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
    adapter = "Everlight yes-delay" if delayed else "FirstLight"
    send({"status": f"{adapter} · {args.device} · reviewed replay · {loaded.checkpoint_id}"})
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
                      "execution_preview": {"status": "control_disabled", "space": "everlight_v4" if delayed else "firstlight_v4"}})
    finally:
        service.end()
    send({"status": f"{count} {adapter} decisions · 0 game inputs"})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--checkpoint", type=Path)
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
