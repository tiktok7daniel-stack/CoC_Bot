"""Run local read-only Clash-AI in its own Python environment."""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import sys
from model_stop import StopSignal
from observation_contract import screen_evidence, proposal_target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--engine", choices=("native", "cr-bot"), required=True)
    parser.add_argument("--policy-device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--scrcpy", type=Path)
    parser.add_argument("--mumu-manager", type=Path)
    parser.add_argument("--mumu-instance", type=int)
    parser.add_argument("--katacr-hud", nargs=3, type=Path)
    parser.add_argument("--opening-ocr", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--duration", type=float)
    parser.add_argument("--stop-file", type=Path)
    args = parser.parse_args()
    mumu = args.mumu_manager is not None
    if mumu != (args.mumu_instance is not None) or (mumu and args.mumu_instance < 0):
        parser.error("Provide a MuMu manager and a nonnegative instance index together.")
    if bool(args.source) == bool(args.scrcpy or mumu) or (args.evidence and not args.source):
        parser.error("Provide a recording or a live source. Reviewed telemetry requires a recording.")
    if args.scrcpy:
        os.environ["ADB"] = str(args.scrcpy / "adb.exe")
        os.environ["SCRCPY_SERVER_PATH"] = str(args.scrcpy / "scrcpy-server")
    if mumu:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from mumu_runtime import MuMuRuntime
        adb = MuMuRuntime(args.mumu_manager).adb
        if adb is None:
            parser.error("ADB was not found for the selected MuMu installation.")
        os.environ["ADB"] = adb

    sys.path.insert(0, str(args.root))
    stop = StopSignal(args.stop_file)
    protocol = sys.stdout

    def send(message):
        if isinstance(message, str):
            event = {"status": message.removesuffix(f" · {args.out}")}
        else:
            event = {key: message[key] for key in
                     ("frame", "elapsed_s", "outcome", "observation", "decision", "inference_ms", "wait_reason")
                     if key in message}
            source = "reviewed_cr_bot" if args.evidence else "clash_ai_screen"
            event["battle_evidence"] = screen_evidence(message, source).summary()
            if event.get("outcome") != "proposal":
                event.pop("decision", None)
            elif (decision := event.get("decision")):
                target = proposal_target((decision.get("x"), decision.get("y")), "screen_fraction")
                preview = {"status": "control_disabled", "space": "screen_fraction",
                           "target": target, "slot": decision.get("slot")}
                if target is not None and mumu:
                    from mumu_capture import portrait_point
                    preview["frame_pixel"] = portrait_point(message["width"], message["height"], target)
                event["execution_preview"] = preview
        print(json.dumps(event, ensure_ascii=True, allow_nan=False), file=protocol, flush=True)

    with redirect_stdout(sys.stderr):
        from scripts.analyze_readonly import run

        args.profile = "hog26" if args.engine == "cr-bot" else "native"
        if args.engine == "cr-bot":
            from clashai.neural import DECK

            expected = {"hog-rider", "cannon", "musketeer", "skeletons", "ice-golem", "ice-spirit", "fireball", "log"}
            if DECK != expected:
                raise RuntimeError("The installed CR-Bot deck differs from the declared model profile.")
        else:
            from clashai.cards import DECK

            expected = {"giant", "knight", "mini-pekka", "cannon", "musketeer", "witch", "minions", "fireball"}
            if set(DECK) != expected:
                raise RuntimeError("The installed Native Brain deck differs from the declared model profile.")
        args.save_images = args.gui = False
        args.device = None
        args.hud_device = "cuda:0"
        args.interval = 0.15
        args.resolution = 2688
        args.folder_fps = 3.48
        if args.engine == "cr-bot" and args.evidence is None:
            from cr_battle_capture import run_automatic

            run_automatic(args, stop, send)
        elif mumu:
            from mumu_capture import capture_mumu
            from scripts.analyze_readonly import Analysis, load_profile, verify_models

            send(f"Native Brain · {verify_models()} · read-only")
            analyzer = Analysis(load_profile(args.profile))
            frames = capture_mumu(args.mumu_manager, args.mumu_instance, stop, send, args.duration,
                                  args.interval, max_size=args.resolution, scrcpy=bool(args.scrcpy))
            count = 0
            try:
                for img, number, elapsed, received in frames:
                    send(analyzer.process(img, number, elapsed, received))
                    count += 1
            finally:
                frames.close()
            send(f"Native Brain · {count} frames · 0 game inputs")
        else:
            run(args, stop, send)


if __name__ == "__main__":
    main()
