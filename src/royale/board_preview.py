"""Compare a Clash Farmer Board ONNX checkpoint in the local C++ simulator."""
import argparse
import json
from pathlib import Path
import sys
from model_stop import StopSignal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--deck", nargs=8, required=True)
    parser.add_argument("--stop-file", type=Path)
    args = parser.parse_args()
    stop = StopSignal(args.stop_file)
    from royale import exit_train
    from royale.model_manager import training_deck

    class Halt(Exception):
        pass

    class Timing:
        def append(self, _elapsed):
            if stop.is_set():
                raise Halt

    def send(event):
        print(json.dumps(event, allow_nan=False), flush=True)

    class Trace:
        def __init__(self, team):
            self.team = team

        def append(self, row):
            move = row["plays"][self.team]
            if move:
                send({"outcome": "proposal", "frame": row["tick"],
                      "execution_preview": {"status": "control_disabled", "space": "cpp_simulator"},
                      "decision": {"card": move["card"], "x": move["world_x"], "y": move["world_y"]}})

    try:
        deck = training_deck(args.deck)
        if deck is None:
            raise ValueError("The C++ simulator could not load the exact deck")
        if not args.checkpoint.is_file():
            raise ValueError(f"Local board checkpoint missing: {args.checkpoint}")
        candidate = exit_train.Ctx(args.checkpoint)
        baseline = exit_train.Ctx()
        ids = candidate.deck_ids(deck)
        wins = losses = draws = 0
        for match, (seed, team) in enumerate(((17, 0), (17, 1), (18, 0), (18, 1)), 1):
            send({"status": f"{args.checkpoint.name} · C++ simulator · match {match}/4"})
            pilots = (candidate, baseline) if team == 0 else (baseline, candidate)
            _, winner, _ = exit_train.battle(candidate, (ids, ids), pilots, record=False,
                                            seed=seed, trace=Trace(team),
                                            decision_ms=(Timing(), Timing()))
            wins += winner == team
            losses += winner == 1 - team
            draws += winner is None
        send({"status": f"Simulation complete · {wins} wins, {losses} losses, {draws} draws"
                        f" · {wins / 4:.0%} wins · 0 game inputs"})
    except Halt:
        return
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(str(error))


if __name__ == "__main__":
    main()
