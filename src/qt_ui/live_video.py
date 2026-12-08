"""
The app's own copy of the game screen (5.91): the emulator's compressed video, relayed by the bot as it arrives
(stream_capture, 127.0.0.1:27199), decoded HERE on its own thread — on the graphics card when PyAV can (D3D11 /
CUDA) — so the picture runs at the emulator's own rate (up to 120 a second) and never waits for the bot's work.

Only the newest picture is turned into an image (a slow moment skips pictures instead of falling behind).
"""
import socket, struct, subprocess, sys, threading, time
from collections import deque

from royale import fine_clock

PORT = 27199


class LiveVideo:
    def __init__(self):
        self.img = None              # newest QImage
        self.seq = 0
        self.size = None
        self.hw = False
        self.fps = 0.0
        self.error = ""
        self._want = False
        self._thread = None
        self._taken = 0
        self.arr, self.arr_seq, self.arr_t, self._arr_taken = None, 0, 0.0, 0
        # 6.9.17: the last ~0.6 s of decoded pictures with the time each arrived — the screen can show the picture the
        # bot's eyes looked at, so every box sits on its unit (take_at)
        self.buf = deque(maxlen=90)
        self._buf_lock = threading.Lock()
        self._bseq = 0

    def start(self):
        self._want = True
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, daemon=True, name="live-video")
            self._thread.start()

    def stop(self):
        self._want = False

    def is_fresh(self):
        return fine_clock.now() - self.arr_t < 0.75

    def take(self, last_seq):
        """(seq, QImage) when newer than last_seq, else None."""
        seq = self.seq
        self._taken = seq
        if seq == last_seq or self.img is None or not self.is_fresh(): return None
        return seq, self.img

    def take_at(self, t, last_key):
        """The newest picture that arrived at or before wall-clock time t -> (key, QImage, its time) or None when it is
        the one already shown / none is buffered (hardware decoding keeps no buffer: take() is used then)."""
        self._taken = self.seq
        with self._buf_lock:
            pick = None
            for item in reversed(self.buf):
                if item[0] <= t:
                    pick = item; break
        if pick is None: return None
        ts, key, qimg = pick
        if key == last_key: return None
        return key, qimg, ts

    def latest_array(self):
        """(seq, RGB array, monotonic time it was decoded) of the newest picture — for the screen's own eyes."""
        if self.arr is None: return None
        self._arr_taken = self.arr_seq
        return self.arr_seq, self.arr, self.arr_t

    def _codec(self):
        import av
        try:
            from av.codec.hwaccel import HWAccel
            for dev in (("d3d11va", "cuda") if sys.platform == "win32" else ("cuda", "vaapi")):
                try:
                    c = av.CodecContext.create("h264", "r", hwaccel=HWAccel(device_type=dev, allow_software_fallback=True))
                    self.hw = dev
                    return c
                except Exception:
                    pass
        except Exception:
            pass
        c = av.CodecContext.create("h264", "r")
        try: c.thread_type = "SLICE"
        except Exception: pass
        self.hw = False
        return c

    def _run(self):
        from PySide6.QtGui import QImage
        while self._want:
            sock = None
            try:
                import av
                sock = socket.create_connection(("127.0.0.1", PORT), timeout=2.0)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8 << 20)
                sock.settimeout(3.0)
                codec = self._codec()
                config, n, t0 = b"", 0, fine_clock.now()

                def recv(k):
                    buf = bytearray()
                    while len(buf) < k:
                        ch = sock.recv(k - len(buf))
                        if not ch: raise ConnectionError("closed")
                        buf += ch
                    return bytes(buf)
                while self._want:
                    pts, size = struct.unpack(">QI", recv(12))
                    data = recv(size)
                    if pts & (1 << 63):
                        config = data
                        continue
                    if config: data, config = config + data, b""
                    try:
                        frames = codec.decode(av.Packet(data))
                        bad = 0
                    except Exception:
                        # joined in the middle of the video: pictures before the next key picture (at most 1 s)
                        # cannot be decoded — skipped, not a reason to drop the connection (5.94)
                        bad = locals().get("bad", 0) + 1
                        if bad > 400: raise
                        if self.hw and bad > 200:
                            codec = av.CodecContext.create("h264", "r"); self.hw = False
                        continue
                    for fr in frames:
                        n += 1
                        need_show = self._taken == self.seq or self.img is None
                        if not need_show and self.hw:
                            continue                # hardware frame skipped cleanly when GUI already holds unshown image
                        tc = time.perf_counter()
                        arr = fr.to_ndarray(format="rgb24")
                        if self.hw:              # bringing a picture back from the card can cost more than
                            ms = (time.perf_counter() - tc) * 1000          # decoding it here (720p is light):
                            self._ema = 0.9 * getattr(self, "_ema", ms) + 0.1 * ms      # measured, then chosen
                            self._hw_n = getattr(self, "_hw_n", 0) + 1
                            if self._hw_n > 60 and self._ema > 4.0:
                                codec = av.CodecContext.create("h264", "r")
                                try: codec.thread_type = "SLICE"
                                except Exception: pass
                                self.hw = False
                        h, w = arr.shape[:2]
                        qimg = QImage(arr.data, w, h, 3 * w, QImage.Format_RGB888).copy()
                        if not self.hw:                     # pre-converted on decoder thread so GUI thread never stalls
                            now_w = time.time()
                            with self._buf_lock:
                                self._bseq += 1
                                self.buf.append((now_w, self._bseq, qimg))
                                while self.buf and now_w - self.buf[0][0] > 0.6: self.buf.popleft()
                        if need_show:
                            self.arr, self.arr_t = arr, fine_clock.now()
                            self.arr_seq += 1
                            self.img = qimg
                            self.size = (w, h)
                            self.seq += 1
                    if fine_clock.now() - t0 >= 1.0:
                        self.fps, n, t0 = n / (fine_clock.now() - t0), 0, fine_clock.now()
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"[:120]
                time.sleep(1.0)
            finally:
                if sock is not None:
                    try: sock.close()
                    except Exception: pass


class MuMuLiveVideo(LiveVideo):
    """One selected-instance capture shared by the embedded picture and its pop-out."""

    def __init__(self):
        super().__init__()
        self.key = None
        self.stop_event = None
        self.frames = deque(maxlen=18)
        self.sample = None
        self.phone_info = {}
        self.source_identity = None
        self.phone_capture = False

    def start(self, app, account):
        emulator = app.get("royale_emulator") or "mumu"
        from settings import emulator_links_for
        links = emulator_links_for({**app, "royale_emulator": emulator}, True)
        transport = app.get("royale_live_source")
        phone = transport in {"usb", "wifi"}
        key = (account, transport, app.get(f"royale_{transport}_serial"),
               app.get("royale_phone_quality"), app.get("royale_phone_fps")) if phone else (
            account, emulator, app.get(f"{emulator}_path"), links.get(account))
        changed = key != self.key
        if changed:
            self.stop()
            self.key = key
            self.phone_info = {}
            self.source_identity = None
            self.error = ""
            self.phone_capture = phone
        if (account or phone) and (self._thread is None or not self._thread.is_alive()):
            self.stop_event = threading.Event()
            self._thread = threading.Thread(target=self._capture, args=(dict(app), account, self.stop_event),
                                            daemon=True, name="mumu-live-video")
            self._thread.start()
        return changed

    def stop(self):
        if self.stop_event is not None:
            self.stop_event.set()
        with self._buf_lock:
            self.frames.clear()
            self.sample = None

    def is_fresh(self):
        sample = self.sample
        return sample is not None and fine_clock.now() - sample[2] <= .65

    def latest_array(self):
        return self.sample if self.is_fresh() else None

    def picture(self, last_seq, delay):
        now = fine_clock.now()
        if not self.is_fresh():
            return None
        with self._buf_lock:
            for seq, image, received in reversed(self.frames):
                age = now - received
                if delay <= age <= .65:
                    return (seq, image, age) if seq != last_seq else None
        return None

    def _capture(self, app, account, stop):
        import cv2
        from PySide6.QtGui import QImage

        count, started = 0, fine_clock.now()
        while not stop.is_set():
            try:
                for bgr, received, phone in self._source(app, account, stop):
                    if stop.is_set():
                        return
                    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                    height, width = rgb.shape[:2]
                    image = QImage(rgb.data, width, height, rgb.strides[0], QImage.Format_RGB888)
                    image.pixels = rgb                   # the image shows these very pixels: they live as long as it
                    with self._buf_lock:
                        if stop.is_set():
                            return
                        self.seq += 1
                        self.source_identity = phone.get("identity")
                        self.phone_info = phone if self.phone_capture else {}
                        self.sample = self.seq, rgb, received
                        self.frames.append((self.seq, image, received))
                    if phone:
                        label = {"usb": "USB", "wifi": "Wi-Fi", "mumu": "MuMu"}.get(phone.get("transport"), "Android")
                        self.error = f"{label} - {phone['model']} - {width}x{height}"
                    count += 1
                    now = fine_clock.now()
                    if now - started >= 1:
                        self.fps, count, started = count / (now - started), 0, now
            except (OSError, RuntimeError, ImportError, subprocess.SubprocessError) as error:
                self._status(str(error))
            stop.wait(1)

    def _source(self, app, account, stop):
        transport = app.get("royale_live_source")
        if transport in {"usb", "wifi"}:
            from royale.android_phone import capture_phone

            selected = app.get(f"royale_{transport}_serial") or ""
            max_size = {"reduced": 1600, "native": 0}.get(app.get("royale_phone_quality"), 2688)
            max_fps = 60 if app.get("royale_phone_fps") == 60 else 30
            for bgr, received, info, orientation in capture_phone(
                transport, selected, stop, self._status, max_size=max_size, max_fps=max_fps,
            ):
                yield bgr, received, {**info, "orientation": orientation}
            return

        if app.get("royale_emulator") in ("ldplayer", "bluestacks"):
            yield from self._emulator_source(app, account, stop)
            return
        from functools import partial
        from mumu_runtime import MuMuRuntime, choose_instance, find_manager
        from royale.mumu_capture import capture_mumu, scrcpy_executable, scrcpy_frames

        manager = find_manager(app.get("mumu_path"))
        links = (app.get("royale_emulator_links") or {}).get("mumu") or {}
        index = links.get(account)
        if manager and not str(index).isdecimal():
            copy = choose_instance(MuMuRuntime(manager).instances(), account, index)
            index = copy["index"] if copy else None
        if not manager or not str(index).isdecimal():
            raise RuntimeError("Link the Royale account to its MuMu instance in Setup.")
        executable = scrcpy_executable()
        if not executable:
            raise RuntimeError("The configured scrcpy 4.1 installation was not found.")
        runtime = MuMuRuntime(manager)
        adb = runtime.adb
        if not adb:
            raise RuntimeError("ADB executable not found for the selected MuMu installation.")
        stream = partial(scrcpy_frames, executable, adb)
        for bgr, _, _, received in capture_mumu(
            manager, index, stop, self._status, None, 1 / 30, max_size=1280, stream=stream, screenshots=False,
        ):
            yield bgr, received, {"identity": ("mumu", str(manager), str(index)),
                                  "transport": "mumu", "model": str(index)}

    def _emulator_source(self, app, account, stop):
        """6.9.63: LDPlayer / BlueStacks - the same scrcpy stream on the copy linked to the account."""
        from royale.crbot_play import emulator_device
        from royale.mumu_capture import scrcpy_executable, scrcpy_frames
        from gui_server.emu_setup import adb_state

        adb, address, identity = emulator_device(app, account)
        if adb_state(adb, address) != "device":
            raise RuntimeError(f"{identity[0]} copy {identity[2]} is not running ({address})")
        executable = scrcpy_executable()
        if not executable:
            raise RuntimeError("The configured scrcpy 4.1 installation was not found.")
        for bgr, _, _, received in scrcpy_frames(executable, adb, address, 1280, 1 / 60, stop, self._status, None,
                                               max_fps=60):
            yield bgr, received, {"identity": identity, "transport": identity[0], "model": identity[2]}

    def _status(self, message):
        self.error = message
