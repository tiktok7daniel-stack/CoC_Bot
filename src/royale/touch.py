"""Touches through scrcpy's control channel, kept open for the session.

`adb shell input tap` starts a program inside Android for every touch: two took ~230 ms. The same scrcpy server that sends
the picture takes touches over a socket that stays open, and gives them to Android the way `input tap` does. The menus,
the deck link and everything else stay with AdbTaps, which is also what is used when this channel does not open.
"""
import secrets
import socket
import struct
import subprocess
import threading
import time
from pathlib import Path

from royale.crbot_play import AdbTaps

DOWN, UP, CANCEL = 0, 1, 3
TOUCH = struct.Struct(">BBqiiHHHii")                      # scrcpy 4.1: type 2, inject a touch
HOLD, BETWEEN = 0.02, 0.045                               # s a touch lasts; s from the card's touch to the target's
OPEN_SECONDS = 8


def touch(action, x, y, w, h):
    return TOUCH.pack(2, action, 0, x, y, w, h, 0 if action == UP else 0xFFFF, 0, 0)


class ScrcpyTouch:
    """One control-only scrcpy server on one device. send(points) presses each in turn."""

    def __init__(self, adb, serial, server):
        self.base = [str(adb), "-s", str(serial)]
        self.flags = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        self.sock = self.process = self.port = None
        scid = f"{secrets.randbelow(0x7fffffff) + 1:08x}"
        remote = f"/data/local/tmp/cf-touch-{scid}.jar"
        try:
            self._call("push", str(server), remote)
            self.port = self._call("forward", "--no-rebind", "tcp:0", f"localabstract:scrcpy_{scid}")
            self.process = subprocess.Popen(
                self.base + ["shell", f"CLASSPATH={remote}", "app_process", "/", "com.genymobile.scrcpy.Server", "4.1",
                             f"scid={scid}", "log_level=warn", "tunnel_forward=true", "video=false", "audio=false",
                             "control=true", "send_device_meta=false", "send_dummy_byte=true", "stay_awake=false",
                             "clipboard_autosync=false", "power_on=false", "cleanup=true"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **self.flags)
            self._connect()
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            self.close()
            raise
        threading.Thread(target=self._drain, daemon=True, name="scrcpy-touch").start()

    def _call(self, *args):
        return subprocess.check_output(self.base + list(args), timeout=8, stdin=subprocess.DEVNULL,
                                       stderr=subprocess.STDOUT, **self.flags).decode().strip()

    def _connect(self):
        deadline = time.monotonic() + OPEN_SECONDS
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("the touch channel's server did not start")
            sock = None
            try:
                sock = socket.create_connection(("127.0.0.1", int(self.port)), timeout=.5)
                if sock.recv(1) == b"\x00":
                    sock.settimeout(1)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    self.sock = sock
                    return
            except OSError:
                pass
            if sock is not None:
                sock.close()
            time.sleep(.1)
        raise RuntimeError("the touch channel did not open")

    def _drain(self):
        """Whatever the device says (its clipboard) is read and dropped; its silence at the end says it is closed."""
        sock = self.sock
        while sock is not None and self.sock is sock:
            try:
                if not sock.recv(4096):
                    break
            except TimeoutError:
                continue
            except OSError:
                break
        self.sock = None

    @property
    def open(self):
        return self.sock is not None

    def send(self, points, size, sleep=time.sleep):
        sock = self.sock
        if sock is None:
            raise ConnectionError("the touch channel is closed")
        for i, (x, y) in enumerate(points):
            if i:
                sleep(BETWEEN)
            sock.sendall(touch(DOWN, x, y, *size))
            sleep(HOLD)
            sock.sendall(touch(UP, x, y, *size))

    def close(self):
        sock, self.sock = self.sock, None
        if sock is not None:
            sock.close()
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
        if self.port:
            try:
                self._call("forward", "--remove", f"tcp:{self.port}")
            except (OSError, subprocess.SubprocessError):
                pass
            self.port = None


class FastTaps(AdbTaps):
    """AdbTaps whose plays go through the open channel. A channel that is not open (yet, or any more) is never waited
    for: the play goes the old way."""

    def __init__(self, adb, serial, opener=None):
        super().__init__(adb, serial)
        self.channel, self.problem, self._opening = None, "", None
        self._opener = opener or self._open_channel
        self._closed = False

    def _open_channel(self):
        from royale.mumu_capture import scrcpy_executable
        found = scrcpy_executable()
        server = Path(found).with_name("scrcpy-server") if found else None
        if server is None or not server.is_file():
            raise FileNotFoundError("scrcpy 4.1 is not on this PC")
        return ScrcpyTouch(self.adb, self.serial, server)

    def warm(self):
        """Opens the channel in the background."""
        if self._closed or self._opening is not None and self._opening.is_alive():
            return
        if self.channel is not None and self.channel.open:
            return

        def work():
            try:
                channel = self._opener()
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                self.problem = str(error)[:160]
                return
            if self._closed:
                channel.close()
            else:
                self.channel, self.problem = channel, ""
        self._opening = threading.Thread(target=work, daemon=True, name="touch-channel")
        self._opening.start()

    def __call__(self, card_at, target):
        channel = self.channel
        if channel is None or not channel.open:
            super().__call__(card_at, target)
            self.warm()
            return
        w, h = self.display_size()
        channel.send([(round(x * (w - 1)), round(y * (h - 1))) for x, y in (card_at, target)], (w, h))

    def tap(self, point):
        """One touch: a card selected, a target, a card let go, or a menu."""
        channel = self.channel
        if channel is None or not channel.open:
            super().tap(point)
            self.warm()
            return
        w, h = self.display_size()
        channel.send([(round(point[0] * (w - 1)), round(point[1] * (h - 1)))], (w, h))

    def close(self):
        self._closed = True
        channel, self.channel = self.channel, None
        if channel is not None:
            threading.Thread(target=channel.close, daemon=True, name="touch-close").start()
