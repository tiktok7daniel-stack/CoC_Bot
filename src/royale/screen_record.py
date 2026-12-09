"""Selected-device recording without loading a model or constructing an input driver."""
import io
import json
import subprocess
import threading
import time

from royale import fine_clock
from royale.live_session import SESSION
from royale.session_log import SessionLog


class ScreenRecorder:
    def __init__(self):
        self.running = False
        self.stop_event = threading.Event()
        self.thread = None
        self.reason = ""
        self.folder = None

    def start(self, app, account, context, deck):
        if self.running:
            raise ValueError("A recording is already running")
        self.stop_event = threading.Event()
        self.running = True
        self.reason = "Connecting to the selected device"
        SESSION.begin(context, "Just record", "record", deck, record_only=True)
        self.thread = threading.Thread(target=self._run, args=(dict(app), account, context), daemon=True,
                                       name="crownlab-recorder")
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.running:
            SESSION.stop("Recording stopped")

    def _run(self, app, account, context):
        log = None
        frames = None
        try:
            from PIL import Image
            import numpy as np
            from royale.crbot_play import emulator_device
            from royale.setup_check import GAME, game_focused
            if context[1] in ("usb", "wifi"):
                from royale.android_phone import adb_executable, selected_phone
                adb = adb_executable()
                serial, _ = selected_phone(adb, context[1], context[2])
            else:
                adb, serial, _ = emulator_device(app, account)
            def command(*args):
                return subprocess.run([str(adb), '-s', str(serial), *args], check=True, capture_output=True,
                                      timeout=5, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
            def shell(cmd, timeout=5):
                return command('shell', cmd).decode('utf-8', errors='replace')
            if not game_focused(shell):
                raise ValueError("Clash Royale is not in the foreground on the selected device")
            pid = shell('pidof ' + GAME).strip()
            if not pid:
                raise ValueError("Clash Royale is not running")
            log = SessionLog("Just record", SESSION.deck, str(context))
            if log.folder is None:
                raise OSError("Could not create the recording folder")
            self.folder = str(log.folder)
            from royale.memory_runtime import RUNTIME
            RUNTIME.start(context)
            seq = 0
            source = "ADB screenshot"
            def adb_frames():
                while not self.stop_event.is_set():
                    received = fine_clock.now()
                    data = command('exec-out', 'screencap', '-p')
                    yield np.asarray(Image.open(io.BytesIO(data)).convert('RGB')), received, data
                    self.stop_event.wait(.2)
            if context[1] == 'mumu':
                from functools import partial
                from royale.mumu_capture import capture_mumu, scrcpy_executable, scrcpy_frames
                executable = scrcpy_executable()
                def status(message):
                    nonlocal source
                    source = message
                    self.reason = message
                def mumu_frames():
                    stream = partial(scrcpy_frames, executable, adb) if executable else None
                    for bgr, _, _, received in capture_mumu(
                            context[2], context[3], self.stop_event, status, None, .2,
                            scrcpy=bool(executable), stream=stream):
                        yield bgr[:, :, ::-1], received, None
                frames = mumu_frames()
            else:
                frames = adb_frames()
            for rgb, received, data in frames:
                if shell('pidof ' + GAME).strip() != pid or not game_focused(shell):
                    raise ValueError("Selected game stopped, restarted, or lost focus")
                if self.stop_event.is_set():
                    break
                seq += 1
                with SESSION.lock:
                    accepted = SESSION.capture(seq, received, rgb, context, source)
                    metadata = SESSION.snapshot()['frame'] if accepted else None
                if metadata is not None:
                    name = f'frame-{seq:06}.png'
                    if data is None:
                        Image.fromarray(rgb).save(log.folder / name)
                    else:
                        (log.folder / name).write_bytes(data)
                    log._append('capture.jsonl', json.dumps({**metadata, 'file': name}))
                    self.reason = f'Recording frame {seq}'
                else:
                    self.reason = SESSION.reason
                    log._append('capture.jsonl', json.dumps(dict(id=seq, rejected=self.reason, timestamp=time.time())))
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            self.reason = str(error)
        finally:
            if frames is not None:
                frames.close()
            if self.stop_event.is_set():
                self.reason = "Recording stopped"
            from royale.memory_runtime import RUNTIME
            RUNTIME.stop()
            SESSION.stop(self.reason or "Recording stopped")
            if log:
                log.close()
            self.running = False
