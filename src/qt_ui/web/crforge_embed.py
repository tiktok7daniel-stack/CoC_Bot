"""CRForge's own visualizer, inside Crownlab's CRForge section.

The window is CRForge's own (its libGDX desktop app, unchanged look: the arena, playing both sides by hand, replays,
stepping, overlays, its speed keys). It is not drawn again by the page: its process is started here, its window is
found by its process id and made a CHILD window of Crownlab's (Win32 SetParent + WS_CHILD, ChildHost): it is part of
Crownlab's window, moves, minimizes and is clipped with it, has no frame and no taskbar button of its own. The page
says where its place is and whether it is shown; switching page or tab hides it, it does not close it.

Three ways to open it:
  plain   CRForge's visualizer exactly as CRForge starts it (its own defaults, by hand)
  battle  the same window with a model (or a hand) on each seat: royale/crforge_view.py answers its decisions
  replay  a CRForge replay file in its replay viewer
"""
import ctypes
import json
import sys
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QRect, Qt, QTimer, Signal

from PySide6.QtWidgets import QWidget

from qt_ui.components.native_dock import _user32, window_of

SRC = Path(__file__).resolve().parents[2]
LOGS = Path.home() / ".CoC_Bot/crownlab_jobs"
FIND_TRIES = 600                                     # x 100 ms: the first start compiles and loads CRForge's tables
SEATS = ("human", "board", "random", "wait")         # and every released FirstLight model
GWL_STYLE, GWL_EXSTYLE = -16, -20
WS_CHILD, WS_POPUP, WS_VISIBLE, WS_CLIPSIBLINGS = 0x40000000, 0x80000000, 0x10000000, 0x04000000
TOP_LEVEL_LOOK = 0x00CF0000                          # caption, frame, system menu, min / max buttons
WS_EX_APPWINDOW, WS_EX_TOOLWINDOW = 0x00040000, 0x00000080
WM_CLOSE = 0x10
SWP_FRAMECHANGED, SWP_NOZORDER, SWP_SHOWWINDOW = 0x20, 0x4, 0x40


class ChildHost(QWidget):
    """A native area of Crownlab's window; the program window given to take() becomes its child window."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NativeWindow)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors)
        self.setStyleSheet("background: transparent")
        self.hwnd, self.u = 0, (_user32() if sys.platform == "win32" else None)
        self.inner = None                               # (x, y, w, h) of CRForge's window in this area; None: all of it
        if self.u is not None:
            from ctypes import wintypes as w
            self.u.SetParent.restype, self.u.SetParent.argtypes = w.HWND, [w.HWND, w.HWND]
            self.u.MoveWindow.restype, self.u.MoveWindow.argtypes = w.BOOL, [w.HWND] + [ctypes.c_int] * 4 + [w.BOOL]
            self.u.SetFocus.restype, self.u.SetFocus.argtypes = w.HWND, [w.HWND]
        self.watch = QTimer(self)
        self.watch.setInterval(300)
        self.watch.timeout.connect(self._alive)
        self.gone = None                                 # called when the program's window is no more

    def take(self, hwnd):
        if self.u is None or not hwnd:
            return False
        u = self.u
        style = u.GetWindowLongPtrW(hwnd, GWL_STYLE)
        u.SetWindowLongPtrW(hwnd, GWL_STYLE, (style & ~(TOP_LEVEL_LOOK | WS_POPUP)) | WS_CHILD | WS_CLIPSIBLINGS)
        ex = u.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        u.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex & ~(WS_EX_APPWINDOW | WS_EX_TOOLWINDOW))
        u.SetParent(hwnd, int(self.winId()))
        self.hwnd, self._at = hwnd, None
        u.SetWindowPos(hwnd, None, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_NOZORDER | 0x1 | 0x2)
        self.fit()
        u.ShowWindow(hwnd, 5)
        self.watch.start()
        return True

    def fit(self):
        if self.hwnd and self.u is not None:
            s = self.devicePixelRatioF()
            x, y, w, h = self.inner or (0, 0, self.width(), self.height())
            at = (round(x * s), round(y * s), max(1, round(w * s)), max(1, round(h * s)))
            if at != getattr(self, "_at", None):
                self._at = at
                self.u.MoveWindow(self.hwnd, *at, True)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.fit()

    def showEvent(self, e):
        super().showEvent(e)
        self.fit()

    def mousePressEvent(self, e):                       # a click on its border gives it the keyboard
        if self.hwnd and self.u is not None:
            self.u.SetFocus(self.hwnd)
        super().mousePressEvent(e)

    def _alive(self):
        if self.hwnd and not self.u.IsWindow(self.hwnd):
            self.hwnd = 0
            self.watch.stop()
            if self.gone:
                self.gone()

    def close_window(self):
        """Asks the program to close, as its own X would."""
        if self.hwnd and self.u is not None and self.u.IsWindow(self.hwnd):
            self.u.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)


class CRForgeEmbed(QObject):
    changed = Signal()

    def __init__(self, window):
        super().__init__(window)
        self.w = window
        self.dock = ChildHost(window.view)
        self.dock.hide()
        self.dock.gone = self._window_gone
        self.processes, self._buffer = [], {}
        self.server = self.viewer = None
        self.slot, self.clip, self.shown = None, None, False
        self.tries = 0
        self._reset("idle", "")

    # ------------------------------------------------------------------ what the page reads
    def _reset(self, state, note, mode=None, asked=None):
        self.st = {"state": state, "note": note, "mode": mode, "asked": asked or {}, "opened_at": None,
                   "battles": 0, "score": [0, 0, 0], "results": [], "halted": None, "pid": None}
        self.decisions = deque(maxlen=200)

    def status(self):
        return {**self.st, "decisions": list(self.decisions)[-30:], "decision_count": len(self.decisions),
                "window": bool(self.dock.hwnd), "problem": self.problem()}

    @staticmethod
    def problem():
        from royale import crforge_view
        try:
            return crforge_view.problem()
        except Exception as e:                       # CRForge not on this PC in some other way: said, not raised
            return str(e)

    def _say(self, state=None, note=None):
        if state:
            self.st["state"] = state
        if note is not None:
            self.st["note"] = note
        self.changed.emit()

    # ------------------------------------------------------------------ opening
    def open(self, options):
        """options: {"mode": "plain"|"battle"|"replay", seats/decks/checkpoints, "path"}. Replaces an open window."""
        from royale import crforge_view, simulation
        why = self.problem()
        if why:
            raise RuntimeError(why)
        mode = (options or {}).get("mode", "plain")
        self.close()
        self._reset("starting", "Starting CRForge…", mode, options)
        if mode == "plain":
            program, *rest = crforge_view.command([])
            self._open_window(program, rest)
        elif mode == "replay":
            path = Path(str(options.get("path", "")))
            if not path.is_file():
                raise FileNotFoundError(f"no replay at {path}")
            program, *rest = crforge_view.command(["--replay", str(path)])
            self._open_window(program, rest)
        elif mode == "battle":
            from royale import firstlight_sim
            allowed = set(SEATS) | set(firstlight_sim.RELEASED)
            arguments = ["-u", str(SRC / "royale/crforge_view.py"), "--seed", str(int(time.time()) % 1_000_000)]
            for seat in (0, 1):
                who = str(options.get(f"seat{seat}", "human"))
                if who not in allowed:
                    raise ValueError(f"unknown player '{who}'")
                deck = options.get(f"deck{seat}")
                if not isinstance(deck, list) or not 1 <= len(deck) <= 8 or not all(isinstance(c, str) for c in deck):
                    raise ValueError(f"seat {seat}: a deck is a list of up to 8 cards")
                arguments += [f"--seat{seat}", who, f"--deck{seat}", json.dumps(deck)]
                if options.get(f"checkpoint{seat}"):
                    arguments += [f"--checkpoint{seat}", str(options[f"checkpoint{seat}"])]
            self.server = self._launch(simulation.CRFORGE_PYTHON, arguments, clean=True, log="crforge-view-models.log")
            self._say(note="Starting the models' process…")
        else:
            raise ValueError(f"unknown mode '{mode}'")
        return self.status()

    def _open_window(self, program, arguments):
        self.viewer = self._launch(program, arguments, log="crforge-view-window.log")
        self.st["opened_at"] = time.time()
        self.tries = 0
        self._say("opening", "Opening CRForge's window…")
        QTimer.singleShot(200, lambda p=self.viewer: self._find(p))

    def _find(self, p):
        """Its window appears some seconds after its program starts."""
        if p is not self.viewer or p not in self.processes:
            return
        hwnd = window_of(int(p.processId())) if sys.platform == "win32" else 0
        self.tries += 1
        if hwnd:
            self.st["pid"] = int(p.processId())
            self.dock.take(hwnd)
            self._place()
            self._say("open", "")
        elif self.tries < FIND_TRIES:
            QTimer.singleShot(100, lambda: self._find(p))
        else:
            self._say("error", "CRForge's window did not appear within a minute: see crforge-view-window.log")

    def _launch(self, program, arguments, *, clean=False, log):
        from royale.simulation import OTHER_PYTHON
        p = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        if clean:
            for name in OTHER_PYTHON:
                env.remove(name)
        env.insert("PYTHONUTF8", "1")
        p.setProcessEnvironment(env)
        LOGS.mkdir(parents=True, exist_ok=True)
        p.setStandardErrorFile(str(LOGS / log))
        self._buffer[p] = b""
        self.processes.append(p)
        p.readyReadStandardOutput.connect(lambda: self._read(p))
        p.finished.connect(lambda code, _s: self._finished(p, code))
        p.errorOccurred.connect(lambda error: self._failed(p, error))
        p.start(str(program), [str(a) for a in arguments])
        return p

    def _read(self, p):
        if p not in self._buffer:
            return
        try:
            got = bytes(p.readAllStandardOutput())
        except RuntimeError:                             # its Qt object is already gone (Crownlab is closing)
            return
        *lines, self._buffer[p] = (self._buffer[p] + got).split(b"\n")
        for line in lines:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if isinstance(e, dict):
                self._event(e)

    def _event(self, e):
        kind = e.get("event")
        if kind == "ready":
            program, *arguments = e["command"]
            self._open_window(program, arguments)
        elif kind == "decision":
            self.decisions.append({k: e.get(k) for k in ("seat", "tick", "card")})
            self.changed.emit()
        elif kind == "battle":
            self.st["battles"] += 1
            self.st["halted"] = None
            self.changed.emit()
        elif kind == "result":
            blue, red = e["crowns"]
            self.st["score"][0 if blue > red else 1 if red > blue else 2] += 1
            self.st["results"] = (self.st["results"] + [{"crowns": [blue, red], "time": time.strftime("%H:%M:%S")}])[-20:]
            self.changed.emit()
        elif kind == "halted":
            self.st["halted"] = e.get("text")
            self.changed.emit()
        elif kind == "error":
            self._say("error", str(e.get("text")))

    def _failed(self, p, error):
        if error == QProcess.FailedToStart and p in self.processes:
            self._drop(p)
            self._say("error", p.errorString())

    def _finished(self, p, code):
        if p not in self.processes:
            return
        self._read(p)
        self._drop(p)
        if p is self.viewer:
            self.viewer = None
            self._end_server()
            if self.st["state"] != "error":
                self._say("closed", "CRForge's window was closed")
        elif p is self.server:
            self.server = None
            if code and self.st["state"] in ("starting", "opening"):
                self._say("error", self.st["note"] if self.st["state"] == "error" else
                          f"the models' process stopped (code {code}): see crforge-view-models.log")

    def _drop(self, p):
        if p in self.processes:
            self.processes.remove(p)
        self._buffer.pop(p, None)
        p.deleteLater()

    def _end_server(self):
        if self.server is not None and self.server in self.processes:
            self.server.kill()

    def _window_gone(self):
        self.dock.hide()

    # ------------------------------------------------------------------ where it is shown
    def place(self, rect, shown):
        """rect: {x, y, w, h, clip: {x, y, w, h}} in the page's CSS pixels (the view is not zoomed: they are the
        view's). The area shown is the clip (the part inside the scrolling page); CRForge keeps its full size in it."""
        def box(r):
            return QRect(round(float(r["x"])), round(float(r["y"])), max(0, round(float(r["w"]))), max(0, round(float(r["h"]))))
        if not rect:
            self.shown = False
            self._place()
            return {"ok": True, "shown": False}
        try:
            self.slot = box(rect)
            self.clip = box(rect.get("clip") or rect)
        except (KeyError, TypeError, ValueError):
            self.slot = self.clip = None
        self.shown = bool(shown) and self.slot is not None and not self.clip.isEmpty()
        self._place()
        return {"ok": True, "shown": self.shown}

    def _place(self):
        if self.shown and self.slot is not None and self.dock.hwnd:
            self.dock.inner = (self.slot.x() - self.clip.x(), self.slot.y() - self.clip.y(), self.slot.width(), self.slot.height())
            if self.dock.geometry() != self.clip:
                self.dock.setGeometry(self.clip)
            self.dock.fit()
            if not self.dock.isVisible():
                self.dock.show()
            self.dock.raise_()
        elif self.dock.isVisible():
            self.dock.hide()

    # ------------------------------------------------------------------ while it is open
    def command(self, text):
        """restart / pause / resume / speed N: what a model battle's window takes on its standard input."""
        words = str(text).split()
        if not words or words[0] not in ("restart", "pause", "resume", "speed") or \
                (words[0] == "speed" and (len(words) != 2 or not words[1].replace(".", "", 1).isdigit())):
            raise ValueError(f"unknown command '{text}'")
        if self.viewer is None or self.st["mode"] != "battle":
            raise RuntimeError("commands go to a battle with models: open one first")
        self.viewer.write((" ".join(words) + "\n").encode())
        return {"ok": True}

    def close(self):
        """Its window and the models' process: ours, and only ours."""
        if self.dock.hwnd:
            self.dock.close_window()
        for p in list(self.processes):
            self._drop(p)
            p.kill()
            p.waitForFinished(2000)
        self.viewer = self.server = None
        self.dock.hwnd = 0
        self.dock.hide()
        if self.st["state"] not in ("idle",):
            self._say("closed", "CRForge's window was closed")
        return self.status()
