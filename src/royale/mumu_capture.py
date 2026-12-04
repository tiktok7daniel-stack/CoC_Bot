"""Read-only portrait capture for a selected MuMu instance."""
import subprocess
import time

from mumu_runtime import MuMuRuntime, adb_address, royale_activity


def portrait_size(width, height):
    return type(width) is int and type(height) is int and 480 <= width < height


def portrait_point(width, height, point):
    if not portrait_size(width, height) or len(point) != 2 or not all(0 <= coordinate <= 1 for coordinate in point):
        return None
    return tuple(round(coordinate * (extent - 1)) for coordinate, extent in zip(point, (width, height)))


def capture_mumu(manager, index, stop, update, duration, interval, *, max_size=2688, scrcpy=True):
    """Reuse the read-only scrcpy transport, with ADB screenshots during recovery."""
    import cv2
    import numpy as np
    from scripts.analyze_readonly import live_frames

    runtime = MuMuRuntime(manager)
    adb = runtime.adb
    if not adb:
        raise FileNotFoundError("ADB executable not found beside MuMuManager.exe.")
    start = time.perf_counter()
    last_frame = start
    sequence = 0
    verified = None

    def adb_run(*args):
        return subprocess.run([adb, *args], capture_output=True, timeout=5, check=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout

    def active():
        return not stop.is_set() and (duration is None or time.perf_counter() - start < duration)

    while active():
        address = None
        try:
            info = runtime.info(index)
            address = adb_address(info) if info.get("is_android_started") else None
            if address is None:
                raise ConnectionError(f"MuMu instance {index} is not ready. Launch it from Setup.")
            adb_run("connect", address)
            if adb_run("-s", address, "get-state").strip() != b"device":
                raise ConnectionError("The selected MuMu ADB device is not ready.")
            if verified != address:
                if not royale_activity(lambda command: adb_run("-s", address, "shell", command).decode("utf-8", "replace")):
                    raise RuntimeError("The official Clash Royale package is not installed on this MuMu instance.")
                update(f"MuMu · {info.get('name') or index} · {address}")
                verified = address
        except (ConnectionError, OSError, subprocess.SubprocessError) as exc:
            if time.perf_counter() - last_frame > 15:
                raise RuntimeError(str(exc)) from exc
            time.sleep(.5)
            continue

        if scrcpy:
            remaining = None if duration is None else max(0, duration - (time.perf_counter() - start))
            try:
                for img, _sequence, _elapsed, received in live_frames(address, max_size, interval, stop, update, remaining):
                    if not active():
                        return
                    h, w = img.shape[:2]
                    if not portrait_size(w, h):
                        raise RuntimeError("Open Clash Royale in portrait on the selected MuMu instance.")
                    sequence += 1
                    last_frame = received
                    yield img, sequence, received - start, received
                return
            except (OSError, RuntimeError, subprocess.SubprocessError):
                if not active():
                    return
                update("MuMu · using read-only ADB screenshots until the stream recovers")
        retry_at = time.perf_counter() + 5.0
        while active() and time.perf_counter() < retry_at:
            try:
                png = adb_run("-s", address, "exec-out", "screencap", "-p")
                img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    raise ConnectionError("MuMu did not return a screenshot.")
                h, w = img.shape[:2]
                if not portrait_size(w, h):
                    raise RuntimeError("Open Clash Royale in portrait on the selected MuMu instance.")
                received = time.perf_counter()
                sequence += 1
                last_frame = received
                yield img, sequence, received - start, received
                time.sleep(max(0, interval - (time.perf_counter() - received)))
            except (OSError, subprocess.SubprocessError) as exc:
                if time.perf_counter() - last_frame > 15:
                    raise RuntimeError("Could not recover the selected MuMu capture.") from exc
                verified = None
                time.sleep(.5)
                break
