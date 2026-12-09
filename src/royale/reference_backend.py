"""The supplied desktop backend, reused through its original inherited-pipe RPC.

This process retains the original setup, deck and access checks. Its mutable data
and credentials are separate from the other application's installation.
"""
import atexit
from collections import deque
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import uuid

from royale.memory_runtime import ROOT


class ReferenceBackend:
    def __init__(self):
        self.proc = None
        self.lock = threading.RLock()
        self.pending = {}
        self.events = deque(maxlen=200)
        self.errors = deque(maxlen=20)

    def start(self):
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                return
            exe = ROOT / 'worker/royalemind-backend.exe'
            if not exe.is_file():
                raise FileNotFoundError(f'Original desktop backend missing: {exe}')
            local = Path.home() / '.CoC_Bot/royalemind-local'
            local.mkdir(parents=True, exist_ok=True)
            env = dict(os.environ, ROYALMIND_APP_ROOT=str(ROOT.resolve()), LOCALAPPDATA=str(local),
                       ROYALMIND_APP_VERSION='0.5.0-crownlab-local')
            env.pop('PYTHONHOME', None)
            env.pop('PYTHONPATH', None)
            self.proc = subprocess.Popen([str(exe), '--stdio'], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, env=env, cwd=str(ROOT),
                                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            proc = self.proc
            threading.Thread(target=self._read, args=(proc,), daemon=True, name='reference-rpc').start()
            threading.Thread(target=self._stderr, args=(proc,), daemon=True, name='reference-stderr').start()

    def _stderr(self, proc):
        for line in iter(proc.stderr.readline, b''):
            self.errors.append(line.decode('utf-8', errors='replace')[:1000])

    def _read(self, proc):
        try:
            while line := proc.stdout.readline(4 * 1024 * 1024):
                try:
                    value = json.loads(line)
                except ValueError:
                    self.errors.append('Invalid backend RPC response')
                    continue
                if not isinstance(value, dict):
                    continue
                with self.lock:
                    target = self.pending.get(value.get('id'))
                    if target is not None:
                        target.put(value)
                    else:
                        self.events.append(value)
        finally:
            with self.lock:
                for target in self.pending.values():
                    target.put({'error': {'message': 'Original backend disconnected'}})

    def call(self, method, args=None, timeout=30):
        self.start()
        rid, response = uuid.uuid4().int & ((1 << 52) - 1), queue.Queue()
        with self.lock:
            self.pending[rid] = response
            try:
                self.proc.stdin.write((json.dumps(dict(id=rid, method=method, args=args or {})) + '\n').encode())
                self.proc.stdin.flush()
            except OSError:
                self.pending.pop(rid, None)
                raise
        try:
            value = response.get(timeout=timeout)
            if value.get('error'):
                raise RuntimeError(value['error'].get('message', str(value['error'])))
            return value.get('result')
        except queue.Empty:
            raise TimeoutError(f'Original backend did not answer {method} within {timeout}s') from None
        finally:
            with self.lock:
                self.pending.pop(rid, None)

    def close(self):
        proc, self.proc = self.proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.stdin.close()
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                proc.terminate()


BACKEND = ReferenceBackend()
atexit.register(BACKEND.close)
