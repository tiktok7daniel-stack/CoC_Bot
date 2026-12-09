"""Run local read-only Clash-AI in its own Python environment."""
import argparse
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
from secrets import token_hex
import socket
import sys
from time import monotonic
from model_stop import StopSignal
from observation_contract import screen_evidence, proposal_target


def battle_state_shadow(out):
    """6.13: royale.abi BattleState in SHADOW on every battle frame, after the answer is sent (never in its way).
    Off with CF_BATTLE_STATE_SHADOW=0. Any failure to start leaves the worker exactly as before."""
    if os.environ.get("CF_BATTLE_STATE_SHADOW", "1") == "0":
        return None
    src = str(Path(__file__).resolve().parents[1])
    added = src not in sys.path
    if added:
        sys.path.append(src)                     # last: the worker's own modules keep their precedence
    try:
        from royale.abi.live_shadow import LiveShadow
        return LiveShadow(out)                   # loads what a frame needs now; later imports go via the package
    except Exception as error:                   # noqa: BLE001  the shadow must never stop the worker
        print(f"battle state shadow off: {type(error).__name__}: {error}", file=sys.stderr)
        return None
    finally:
        if added:
            sys.path.remove(src)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--engine", choices=("native", "cr-bot"), required=True)
    parser.add_argument("--policy-device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--evidence", type=Path)
    parser.add_argument("--scrcpy", type=Path)
    parser.add_argument("--phone-feed", action="store_true")
    parser.add_argument("--local-feed", action="store_true")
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
    if args.phone_feed and (args.scrcpy or mumu):
        parser.error("The shared frame feed cannot start another capture.")
    if args.local_feed and not (args.phone_feed and args.engine == "native"):
        parser.error("The local frame transport requires Native Brain and shared Live.")
    if bool(args.source) == bool(args.scrcpy or mumu or args.phone_feed) or (args.evidence and not args.source):
        parser.error("Provide a recording or a live source. Reviewed telemetry requires a recording.")
    if args.scrcpy:
        os.environ["ADB"] = str(args.scrcpy / "adb.exe")
        os.environ["SCRCPY_SERVER_PATH"] = str(args.scrcpy / "scrcpy-server")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if mumu:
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
        elif "native_ready" in message or "feed_port" in message:
            event = message
        else:
            event = {key: message[key] for key in
                     ("frame", "elapsed_s", "outcome", "observation", "decision", "inference_ms", "wait_reason")
                     if key in message}
            source = "reviewed_cr_bot" if args.evidence else "clash_ai_screen"
            event["battle_evidence"] = screen_evidence(message, source).summary()
            if args.engine == "native" and args.phone_feed:
                event["native_battle"] = message.get("battle") is True and message["outcome"] not in (
                    "stale_frame", "proposal_rejected")
            if args.phone_feed and message.get("battle") and message.get("outcome") != "stale_frame":
                w, h = message["width"], message["height"]
                event["phone_boxes"] = [
                    {"n": unit["name"], "m": not unit["enemy"],
                     "b": [value / extent for value, extent in zip(unit["box"], (w, h, w, h), strict=True)]}
                    for unit in message.get("units", ()) if not unit["coasted"]
                ]
            if event.get("outcome") != "proposal":
                event.pop("decision", None)
            elif (decision := event.get("decision")):
                target = proposal_target((decision.get("x"), decision.get("y")), "screen_fraction")
                preview = {"status": "control_disabled", "space": "screen_fraction",
                           "target": target, "slot": decision.get("slot")}
                if target is not None and (mumu or args.phone_feed):
                    from mumu_capture import portrait_point
                    preview["frame_pixel"] = portrait_point(message["width"], message["height"], target)
                event["execution_preview"] = preview
        print(json.dumps(event, ensure_ascii=True, allow_nan=False), file=protocol, flush=True)
        if shadow is not None and isinstance(message, dict):
            shadow.observe(message)              # after the answer went out: the decision never waits for it

    shadow = battle_state_shadow(args.out)
    try:
        work(args, stop, send)
    finally:
        if shadow is not None:
            shadow.close()


def work(args, stop, send):
    with redirect_stdout(sys.stderr):
        if stop.is_set():
            return
        if not (args.engine == "native" and args.phone_feed):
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


def run_native_feed(stop, duration, send, *, local=False):
    if stop.is_set():
        return
    from clashai.analysis import Analysis, load_profile, verify_models

    device = verify_models()
    if stop.is_set():
        return
    analyzer = Analysis(NativeLiveHand(load_profile("native")))
    if stop.is_set():
        return
    status = f"Native Brain · {device} · shared Live"
    if local:
        # Keep the existing frame protocol off Windows QProcess stdin, which
        # can close mid-battle while capture and the parent process are alive.
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            token = token_hex(24)
            send({"feed_port": listener.getsockname()[1], "feed_token": token})
            connection = accept_native_feed(listener, stop)
            if connection is None:
                return
        with connection:
            connection.settimeout(10)
            with connection.makefile("rb") as source:
                if source.read(len(token)) != token.encode("ascii"):
                    raise RuntimeError("The Native shared Live connection could not be authenticated")
                send({"native_ready": True, "status": status})
                read_native_frames(source, analyzer, stop, duration, send)
        return
    send({"native_ready": True, "status": status})
    if sys.platform == "win32":
        import msvcrt

        # Frame data is binary, including values treated as EOF by the CRT
        # when standard input is inherited in text mode.
        msvcrt.setmode(sys.stdin.fileno(), os.O_BINARY)
    read_native_frames(sys.stdin.buffer, analyzer, stop, duration, send)


def accept_native_feed(listener, stop):
    listener.settimeout(.1)
    deadline = monotonic() + 10
    while not stop.is_set():
        try:
            return listener.accept()[0]
        except TimeoutError:
            if monotonic() >= deadline:
                raise TimeoutError("The Native shared Live connection timed out") from None
    return None


def read_native_frames(source, analyzer, stop, duration, send):
    from phone_feed import pipe_frames
    from royale.native_layout import applies, restore, to_phone

    frames = pipe_frames(source, stop, duration)
    count = 0
    try:
        for img, number, elapsed, received in frames:
            height, width = img.shape[:2]
            emulator = applies(width, height)
            row = analyzer.process(to_phone(img) if emulator else img, number, elapsed, received)
            if emulator:
                restore(row, width, height)
            if row["detector_ms"] is not None and row["outcome"] not in ("stale_frame", "proposal_rejected"):
                row["inference_ms"] = row["processing_ms"]
            send(row)
            count += 1
    finally:
        frames.close()
    if not stop.is_set() and duration is None:
        raise RuntimeError(f"Native Brain lost the shared frame input after {count} frames")
    send(f"Native Brain · {count} live frames analyzed")


class NativeLiveHand:
    """Use the same templates for cards raised by the active phone HUD."""

    def __init__(self, recognizer):
        self.recognizer = recognizer

    def read(self, frame):
        from collections import Counter
        from dataclasses import replace

        hand = self.recognizer.read(frame)
        retry = {i for i, reading in enumerate(hand) if reading.status in {"below_threshold", "ambiguous"}}
        if not retry:
            return hand
        height = frame.shape[0]
        # Raised cards sit about 1.4% of the portrait frame above the normal crop.
        shift = round(height * .014)
        if shift == 0:
            return hand
        shifted = frame.copy()
        shifted[shift:] = frame[:-shift]
        candidates = self.recognizer.read(shifted)
        counts = Counter(reading.card or (candidates[i].card if i in retry else None)
                         for i, reading in enumerate(hand))
        for i in retry:
            original, candidate = hand[i], candidates[i]
            if candidate.card is not None and counts[candidate.card] == 1:
                hand[i] = replace(candidate, box=original.box, ready=original.ready)
        return hand


if __name__ == "__main__":
    main()
