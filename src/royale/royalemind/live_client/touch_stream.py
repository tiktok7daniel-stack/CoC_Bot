"""Acknowledged, shell-owned touch stream. One downTime per gesture; cancel on EOF/stall.

No game-process code or memory access. Optional input transport; callers must enforce
the usual game/foreground/hand/licence guards before beginning or releasing a touch.
"""
import hashlib
import queue
import subprocess
import threading
import time
from collections import deque
from .install_config import ROOT


class TouchCancelled(ValueError):
    """The helper positively acknowledged cancellation; no card was released."""


class TouchStream:
    def __init__(self, device):
        local = ROOT/'runtime/helpers/royalemind_touch.jar'
        if not local.is_file():raise ValueError('Continuous touch helper is not bundled')
        remote = '/data/local/tmp/royalemind_touch.jar'
        expected = hashlib.sha256(local.read_bytes()).hexdigest()
        device.call('push', str(local), remote)
        if device.call('shell', 'sha256sum', remote).split()[0] != expected:
            raise ValueError('Continuous touch helper fingerprint differs')
        command = f'CLASSPATH={remote} app_process / RoyaleMindTouch'
        self.proc = subprocess.Popen([str(device.adb), '-s', device.serial, 'shell', command],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), bufsize=0)
        self.lines = queue.Queue();self.lock=threading.Lock();self.sequence=0;self.active=False;self.closed=False
        self.errors=deque(maxlen=12)
        threading.Thread(target=self._read, daemon=True, name='touch-stream-reader').start()
        threading.Thread(target=self._read_errors, daemon=True, name='touch-stream-stderr').start()
        try:
            if self.lines.get(timeout=3) != 'READY RoyaleMindTouch/2':raise ValueError('Continuous touch helper did not start with safe hand-return cancellation')
        except Exception:
            self.close();raise

    def _read(self):
        try:
            for line in iter(self.proc.stdout.readline, b''):
                self.lines.put(line.decode('utf-8', errors='replace').strip())
        finally:self.lines.put(None)

    def _read_errors(self):
        try:
            for line in iter(self.proc.stderr.readline,b''):self.errors.append(line.decode('utf-8',errors='replace').strip())
        except (OSError,ValueError):pass

    def motion(self, kind, point):
        if kind not in ('DOWN','MOVE','UP','CANCEL','PING','STATUS'):raise ValueError('Unknown touch operation')
        x,y=point
        if any(type(v) is not int for v in point) or not 0<=x<1080 or not 0<=y<1920:raise ValueError('Invalid touch coordinate')
        with self.lock:
            if self.closed or self.proc.poll() is not None:raise ValueError('Continuous touch stream closed: '+str(self.proc.poll())+' '+str(list(self.errors))[:400])
            if kind=='DOWN' and self.active:raise ValueError('A touch is already held')
            if kind in ('MOVE','UP','PING') and not self.active:raise ValueError('No held touch')
            self.sequence+=1;sequence=self.sequence
            # Mark uncertainty before writing. Never retry or fall back to a tap.
            if kind=='DOWN':self.active=True
            try:
                self.proc.stdin.write(f'{sequence} {kind} {x} {y}\n'.encode());self.proc.stdin.flush()
            except OSError as error:
                raise ValueError('Continuous touch write failed: '+str(error)+'; '+str(list(self.errors))[:400]) from error
            deadline=time.monotonic()+.5
            while True:
                try:line=self.lines.get(timeout=max(.001,deadline-time.monotonic()))
                except queue.Empty:raise ValueError('Continuous touch acknowledgement timed out') from None
                if line is None:raise ValueError('Continuous touch stream ended')
                if line.startswith('CANCELLED '):
                    self.active=False
                    if kind=='CANCEL':continue  # Safe, already cancelled; still consume this command's acknowledgement.
                    raise TouchCancelled('Held card was cancelled by the touch watchdog')
                if line.startswith(f'OK {sequence} {kind} '):break
                if time.monotonic()>=deadline:raise ValueError('Continuous touch acknowledgement unavailable')
            if kind in ('UP','CANCEL'):self.active=False
            return 'continuous-touch'

    def tap(self, point, hold_ms=25, *, sleep=time.sleep):
        """One acknowledged press with no movement: DOWN, hold, UP on this already-running helper, so a tap pays no
        `app_process` start. On any failure a still-held touch is CANCELled (it returns to the hand and lifts off the
        arena, so nothing is placed) and the error is raised: the caller decides whether to send the tap another way.
        TouchCancelled means the helper positively cancelled it (no tap happened)."""
        hold=max(0.0,float(hold_ms))/1000
        try:
            self.motion('DOWN',point)
            if hold>0:sleep(hold)
            self.motion('UP',point)
        except BaseException:
            try:self.cancel()
            except Exception:pass  # the original error says what happened; the caller stops using this stream
            raise
        return 'touch-tap'

    def usable(self):
        """True while the helper is running and no touch is held (a tap can start now)."""
        return not self.closed and not self.active and self.proc.poll() is None

    def cancel(self):
        if self.active:return self.motion('CANCEL',(0,0))

    def poll_cancelled(self):
        cancelled=False
        while True:
            try:line=self.lines.get_nowait()
            except queue.Empty:return cancelled
            if isinstance(line,str) and line.startswith('CANCELLED '):
                self.active=False;cancelled=True
            else:raise ValueError('Unexpected continuous touch state')

    def close(self):
        if getattr(self,'closed',False):return
        try:
            if self.active:self.cancel()
        finally:
            self.closed=True
            try:self.proc.stdin.close()  # EOF runs the Android helper's cancellation finally block.
            except OSError:pass
            try:self.proc.wait(timeout=1)
            except subprocess.TimeoutExpired:self.proc.kill()
            for pipe in (self.proc.stdout,self.proc.stderr):pipe.close()
