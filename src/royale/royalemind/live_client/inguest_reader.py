"""Persistent in-guest memory observer for arm64 MuMu Player Pro on Apple-silicon Macs.

macOS (SIP on) refuses to read MuMu's memory from the host, so on a Mac the observer runs inside MuMu's
Android device, where the adb shell is already root: ``royalmind_inguest_reader PID serve`` keeps the game's
/proc/PID/mem and its parsed maps open and answers one command per line with exactly the rows the rooted-ADB
helpers print, then one ``{"kind":"end","status":N}`` line. That removes a process start, a ``su`` and a
4,000-line maps parse from every read. Windows is unchanged: this module is used only for arm64-v8a devices
with direct root (memory_state.Reader decides). Read-only, like the helpers.
"""
from __future__ import annotations

import json
import queue
import subprocess
import threading
import time

from .platform_os import IS_WINDOWS

HELPER = 'royalmind_inguest_reader'
REMOTE = '/data/local/tmp/' + HELPER
ARM64_ONLY_HELPERS = (HELPER,)


def setup_helpers(abi) -> tuple:
    """What Setup installs and verifies besides the shared helpers: the in-guest reader only on arm64 and only once a
    build plays from memory (memory_shadow.AUTOPLAY_FROM_MEMORY). The test builds' memory shadow pushes it itself."""
    if abi != 'arm64-v8a':
        return ()
    from . import memory_shadow
    return ARM64_ONLY_HELPERS if memory_shadow.AUTOPLAY_FROM_MEMORY else ()
END_PREFIX = '{"kind":"end"'
REOPEN_AFTER_S = 30.0
# arm64 has no one-off fallback (the old probes misread tagged pointers), so a dead stream is reopened quickly:
# at most one adb shell start per second while it keeps failing.
ARM64_REOPEN_AFTER_S = 1.0


class InGuestStream:
    """One ``adb shell`` running the in-guest reader for one game process.

    ``run(args, timeout)`` returns (status, text) like PersistentShell.run, where status is the helper's
    exit status for that command (0 ok, 6 incomplete read, 3 the game process changed, 2 bad command).
    A timeout or a dead stream closes it; the caller reopens it (arm64 has no one-off fallback)."""

    def __init__(self, adb, serial, pid, build=None, timeout=5.0, popen=None):
        if not str(pid).isdecimal():
            raise ValueError('Bad game PID')
        kwargs = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        if IS_WINDOWS or popen is not None:
            kwargs['creationflags'] = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        self.proc = (popen or subprocess.Popen)([str(adb), '-s', serial, 'shell'], **kwargs)
        self.lines: queue.Queue = queue.Queue()
        self.lock = threading.Lock()
        self.closed = False
        self.last_elapsed_us = None
        threading.Thread(target=self._read, daemon=True, name='inguest-reader').start()
        env = f'ROYALMIND_CR_BUILD={int(build)} ' if build else ''
        # exec: the shell is replaced, so the reader's stdin is this pipe and EOF ends it. '|| exit 1': if exec fails
        # (reader missing), the shell must not stay and run the requests that follow as shell commands.
        self._write(f'{env}exec {REMOTE} {int(pid)} serve || exit 1\n')
        status, _ = self.run('ping', timeout)
        if status != 0:
            self.close()
            raise RuntimeError(f'in-guest reader not available (status {status})')

    def _read(self):
        try:
            for raw in iter(self.proc.stdout.readline, b''):
                self.lines.put(raw.decode('utf-8', errors='replace').rstrip('\r\n'))
        finally:
            self.lines.put(None)

    def _write(self, text):
        if self.closed or self.proc.poll() is not None:
            self.closed = True
            raise RuntimeError('in-guest reader closed')
        self.proc.stdin.write(text.encode())
        self.proc.stdin.flush()

    def run(self, args: str, timeout: float = 2.0, abort=None):
        if '\n' in args or len(args) > 400:
            raise ValueError('Bad in-guest command')
        with self.lock:
            self._write(args + '\n')
            out = []
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                try:
                    # With an abort check the wait is cut into 0.2 s slices so Stop is noticed at once.
                    line = self.lines.get(timeout=max(left, 0.001) if abort is None else max(0.001, min(left, 0.2)))
                except queue.Empty:
                    stop = abort is not None and bool(abort())
                    if not stop and abort is not None and deadline - time.monotonic() > 0:
                        continue
                    self.close()          # a late answer would be read as the next command's: never reuse
                    if stop:              # Stop wins over a timeout that ran out at the same moment
                        from .device import CommandAborted
                        raise CommandAborted('The command was stopped.') from None
                    raise subprocess.TimeoutExpired(args, timeout) from None
                if line is None:
                    self.closed = True
                    raise RuntimeError('in-guest reader closed')
                if line.startswith(END_PREFIX):
                    end = json.loads(line)
                    self.last_elapsed_us = end.get('elapsed_us')
                    status = int(end.get('status', 1))
                    if status == 3:
                        self.closed = True   # the reader exits for a new game process
                    return status, '\n'.join(out)
                out.append(line)

    def close(self):
        self.closed = True
        try:
            self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.kill()
        except Exception:
            pass


def stream_supported(device, abi) -> bool:
    """Only arm64 devices whose adb shell is already root (MuMu Player Pro on Mac). Never on Windows x86_64."""
    return abi == 'arm64-v8a' and bool(getattr(device, '_direct_root', False))
