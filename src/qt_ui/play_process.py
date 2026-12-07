"""The model's process, fed and answered away from the window.

It has the part of QProcess's interface the model manager uses, but its pipes are threads of their own: each line the
model writes is given to line_hook the moment it arrives (that is where a play is checked and sent), and only then to the
window, which shows it when it has time. A window busy drawing delays no play.
"""
import queue
import subprocess
import threading

from PySide6.QtCore import QObject, QProcess, Signal


class PlayProcess(QObject):
    readyReadStandardOutput = Signal()
    readyReadStandardError = Signal()
    finished = Signal(int, object)
    errorOccurred = Signal(object)

    def __init__(self, parent=None, line_hook=None):
        super().__init__(parent)
        self.line_hook = line_hook or (lambda line: None)
        self.process, self._environment, self._error = None, None, ""
        self._lock, self._out, self._err = threading.Lock(), b"", b""
        self._queue, self._waiting = queue.SimpleQueue(), 0
        self.finished.connect(self._ended)

    # ------------------------------------------------------------------ QProcess's interface
    def state(self):
        return QProcess.Running if self.process is not None else QProcess.NotRunning

    def setProcessEnvironment(self, environment):
        self._environment = {name: environment.value(name) for name in environment.keys()}

    def start(self, program, arguments):
        if self.process is not None:
            return
        self._out = self._err = b""
        self._queue, self._waiting = queue.SimpleQueue(), 0
        try:
            p = subprocess.Popen([str(program), *map(str, arguments)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, env=self._environment,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as error:
            self._error = str(error)
            self.errorOccurred.emit(QProcess.FailedToStart)
            return
        self.process = p
        out = threading.Thread(target=self._read_out, args=(p,), daemon=True, name="model-out")
        err = threading.Thread(target=self._read_err, args=(p,), daemon=True, name="model-err")
        for t in (out, err, threading.Thread(target=self._write_in, args=(p, self._queue), daemon=True,
                                             name="model-in"),
                  threading.Thread(target=self._wait, args=(p, out, err), daemon=True, name="model-wait")):
            t.start()

    def errorString(self):
        return self._error

    def write(self, data):
        with self._lock:
            self._waiting += len(data)
        self._queue.put(bytes(data))

    def bytesToWrite(self):
        return self._waiting

    def closeWriteChannel(self):
        self._queue.put(None)

    def readAllStandardOutput(self):
        with self._lock:
            data, self._out = self._out, b""
        return data

    def readAllStandardError(self):
        with self._lock:
            data, self._err = self._err, b""
        return data

    def kill(self):
        if self.process is not None:
            self.process.kill()

    def waitForFinished(self, ms):
        p = self.process
        if p is None:
            return True
        try:
            p.wait(ms / 1000)
        except subprocess.TimeoutExpired:
            return False
        return True

    # ------------------------------------------------------------------ its threads
    def _say(self, signal, *values):
        try:
            signal.emit(*values)
        except RuntimeError:                              # the window is gone
            pass

    def _read_out(self, p):
        for line in p.stdout:
            self.line_hook(line)
            with self._lock:
                self._out += line
            self._say(self.readyReadStandardOutput)

    def _read_err(self, p):
        for line in p.stderr:
            with self._lock:
                self._err = (self._err + line)[-65536:]
            self._say(self.readyReadStandardError)

    def _write_in(self, p, waiting):
        try:
            while (data := waiting.get()) is not None:
                p.stdin.write(data)
                p.stdin.flush()
                with self._lock:
                    self._waiting -= len(data)
        except (OSError, ValueError):                     # the process ended
            pass
        finally:
            try:
                p.stdin.close()
            except OSError:
                pass

    def _wait(self, p, *readers):
        code = p.wait()
        for t in readers:
            t.join(2)
        self._queue.put(None)
        for pipe in (p.stdout, p.stderr):
            pipe.close()
        self._say(self.finished, code, p)

    def _ended(self, _code, p):
        if p is self.process:
            self.process = None
