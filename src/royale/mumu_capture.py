"""Read-only portrait capture for a selected MuMu instance."""
import os
from pathlib import Path
import shutil
import subprocess
import time
from royale import fine_clock
from mumu_runtime import MuMuRuntime, adb_address, royale_activity


class SelectedInstanceChanged(RuntimeError):
    """The selected capture owner disappeared or restarted."""


def portrait_size(width, height):
    return type(width) is int and type(height) is int and 480 <= width < height


def portrait_point(width, height, point):
    if not portrait_size(width, height) or len(point) != 2 or not all(0 <= coordinate <= 1 for coordinate in point):
        return None
    return tuple(round(coordinate * (extent - 1)) for coordinate, extent in zip(point, (width, height)))


def capture_mumu(manager, index, stop, update, duration, interval, *, max_size=2688,
                 scrcpy=True, stream=None, screenshots=True, ipc_factory=None):
    """Frame capture for a MuMu instance: IPC direct-read -> scrcpy -> ADB screenshot.

    Priority order:
      1. MuMu IPC (external_renderer_ipc.dll) -- zero-copy frames from the renderer,
         works while MuMu is covered or minimised, no ADB overhead for screencap.
      2. scrcpy stream -- low-latency video over ADB, including covered windows.
      3. ADB exec-out screencap -- recovery fallback; slow but always available.
    """
    import cv2
    import numpy as np
    if scrcpy and stream is None:
        from scripts.analyze_readonly import live_frames
        stream = live_frames
    runtime = MuMuRuntime(manager)
    adb = runtime.adb
    if not adb:
        raise FileNotFoundError("ADB executable not found beside MuMuManager.exe.")
    start = fine_clock.now()
    last_frame = start
    sequence = 0
    verified = None

    # Try MuMu IPC for direct renderer frame reads -- no ADB screencap, works minimized.
    ipc = None
    try:
        from royale.mumu_ipc_client import MuMuIpcClient
        ipc = (ipc_factory or MuMuIpcClient.try_connect)(runtime.manager.parent, index)
    except Exception as exc:
        update(f"MuMu IPC unavailable ({exc}); trying video/ADB")

    def adb_run(*args):
        return subprocess.run([adb, *args], capture_output=True, timeout=5, check=True,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout

    def active():
        return not stop.is_set() and (duration is None or fine_clock.now() - start < duration)

    try:
        while active():
            address = None
            try:
                info = runtime.info(index)
                address = adb_address(info) if info.get("is_android_started") else None
                if address is None:
                    raise ConnectionError(f"MuMu instance {index} is not ready. Launch it from Setup.")
                try:
                    connected = adb_run("-s", address, "get-state").strip() == b"device"
                except subprocess.CalledProcessError:
                    connected = False
                if not connected:
                    adb_run("connect", address)
                if adb_run("-s", address, "get-state").strip() != b"device":
                    raise ConnectionError("The selected MuMu ADB device is not ready.")
                if verified != address:
                    if not royale_activity(lambda command: adb_run("-s", address, "shell", command).decode("utf-8", "replace")):
                        raise RuntimeError("The official Clash Royale package is not installed on this MuMu instance.")
                    transport = "IPC" if ipc is not None else ("scrcpy" if scrcpy else "ADB")
                    update(f"MuMu \u00b7 {info.get('name') or index} \u00b7 {address} \u00b7 {transport}")
                    verified = address
            except (ConnectionError, OSError, subprocess.SubprocessError) as exc:
                if fine_clock.now() - last_frame > 15:
                    raise RuntimeError(str(exc)) from exc
                stop.wait(.5)
                continue

            # IPC fast path: direct renderer frame reads -- no ADB screencap, works minimized.
            if ipc is not None:
                try:
                    checked_at = fine_clock.now()
                    owner_pid = info.get("pid")
                    while active():
                        if fine_clock.now() - checked_at >= 1:
                            current = runtime.info(index)
                            if (not current.get("is_android_started") or adb_address(current) != address
                                    or current.get("pid") != owner_pid):
                                raise SelectedInstanceChanged("Selected MuMu instance disconnected or restarted")
                            checked_at = fine_clock.now()
                        received = fine_clock.now()
                        rgb = ipc.capture_rgb()
                        if not active():
                            return
                        if fine_clock.now() - received > .65:
                            raise ConnectionError("IPC capture exceeded the frame freshness limit")
                        if not np.any(rgb > 8):
                            raise ConnectionError("IPC returned a black frame")
                        h, w = rgb.shape[:2]
                        if not portrait_size(w, h):
                            raise RuntimeError("Open Clash Royale in portrait on the selected MuMu instance.")
                        img = rgb[:, :, ::-1]  # RGB -> BGR for cv2 compatibility
                        sequence += 1
                        last_frame = received
                        yield img, sequence, received - start, received
                        elapsed = fine_clock.now() - received
                        if elapsed < interval:
                            stop.wait(interval - elapsed)
                    return
                except SelectedInstanceChanged:
                    raise
                except Exception as ipc_err:
                    update(f"MuMu IPC lost ({ipc_err}) -- falling back to scrcpy")
                    ipc.close()
                    ipc = None
                    verified = None
                    continue

            if scrcpy:
                remaining = None if duration is None else max(0, duration - (fine_clock.now() - start))
                try:
                    first = True
                    for img, _sequence, _elapsed, received in stream(address, max_size, interval, stop, update, remaining):
                        if not active():
                            return
                        h, w = img.shape[:2]
                        if not portrait_size(w, h):
                            raise RuntimeError("Open Clash Royale in portrait on the selected MuMu instance.")
                        if first and not screenshots:
                            update(f"MuMu - {info.get('name') or index} - {address}")
                            first = False
                        sequence += 1
                        last_frame = received
                        yield img, sequence, received - start, received
                    if not active():
                        return
                    update("MuMu stream ended; trying the configured recovery source")
                except (OSError, RuntimeError, subprocess.SubprocessError) as error:
                    if not active():
                        return
                    if not screenshots:
                        update(f"MuMu - reconnecting - {error}")
                    else:
                        update("MuMu - using read-only ADB screenshots until the stream recovers")
                if not screenshots:
                    stop.wait(.5)
                    continue
            retry_at = fine_clock.now() + 5.0
            while active() and fine_clock.now() < retry_at:
                try:
                    received = fine_clock.now()
                    png = adb_run("-s", address, "exec-out", "screencap", "-p")
                    img = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
                    if img is None:
                        raise ConnectionError("MuMu did not return a screenshot.")
                    h, w = img.shape[:2]
                    if not portrait_size(w, h):
                        raise RuntimeError("Open Clash Royale in portrait on the selected MuMu instance.")
                    if not active():
                        return
                    if fine_clock.now() - received > .65:
                        raise ConnectionError("ADB screenshot exceeded the frame freshness limit")
                    if not np.any(img > 8):
                        raise ConnectionError("ADB returned a black frame")
                    sequence += 1
                    last_frame = received
                    yield img, sequence, received - start, received
                    stop.wait(max(0, interval - (fine_clock.now() - received)))
                except (OSError, subprocess.SubprocessError) as exc:
                    if fine_clock.now() - last_frame > 15:
                        raise RuntimeError("Could not recover the selected MuMu capture.") from exc
                    verified = None
                    stop.wait(.5)
                    break
    finally:
        if ipc is not None:
            ipc.close()


def scrcpy_executable():
    configured = Path(os.environ.get("CLASH_FARMER_SCRCPY", "C:/AI/scrcpy-4.1/scrcpy-win64-v4.1"))
    paths = [configured / "scrcpy.exe"]
    if local := os.environ.get("LOCALAPPDATA"):
        packages = Path(local) / "Microsoft/WinGet/Packages"
        paths.extend(packages.glob("Genymobile.scrcpy_*/*/scrcpy.exe"))
    return next((str(path) for path in paths if path.is_file()), None) or shutil.which("scrcpy")


def scrcpy_frames(executable, adb, address, max_size, interval, stop, update, duration, *, max_fps=30):
    """Use the existing scrcpy packet decoder on a private socket scoped to this device."""
    from stream_capture import Stream

    server = Path(executable).with_name("scrcpy-server")
    if not server.is_file():
        raise FileNotFoundError(f"scrcpy 4.1 server missing: {server}")
    adb = adb or str(Path(executable).with_name("adb.exe"))
    capture = Stream(None, bitrate=4_000_000 if max_fps == 30 else 8_000_000, max_fps=max_fps)
    try:
        capture.start_mumu(server, adb, address, stop, max_size=max_size)
        start = last_seen = time.monotonic()
        last_seq = 0
        while not stop.is_set() and (duration is None or time.monotonic() - start < duration):
            sample = capture.sample
            if sample and sample[0] != last_seq:
                last_seq, picture, last_seen = sample
                yield picture.to_ndarray(format="bgr24"), last_seq, last_seen - start, last_seen
            elif not capture.alive or time.monotonic() - last_seen > 3:
                raise ConnectionError(capture.error or "No fresh scrcpy video")
            else:
                stop.wait(.008)
    finally:
        capture.close_mumu()
