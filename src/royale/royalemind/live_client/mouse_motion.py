"""Bounded, endpoint-pinned cursor trajectories. No OS input is emitted here.

The learned planner runs in a separate CPU process. The input thread only takes
an already generated shape; an empty queue always falls back immediately.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import queue
import random
import subprocess
import sys
import threading


@dataclass(frozen=True)
class HandStyle:
    skew: float
    bend: float
    tremor: float
    overshoot: float
    cadence: float
    dwell: float

    @classmethod
    def sample(cls, rng):
        return cls(rng.uniform(.68, .88), rng.uniform(-1, 1),
                   rng.uniform(.12, .45), rng.uniform(.10, .25),
                   rng.uniform(110, 170), rng.uniform(.85, 1.15))


@dataclass(frozen=True)
class SafeBox:
    left: int
    top: int
    right: int
    bottom: int

    def clamp(self, x, y):
        return (max(self.left, min(self.right, int(round(x)))),
                max(self.top, min(self.bottom, int(round(y)))))

    def contains(self, point):
        return self.left <= point[0] <= self.right and self.top <= point[1] <= self.bottom


def lognorm_clamped(rng, median, low, high, sigma=.30):
    return max(low, min(high, rng.lognormvariate(math.log(median), sigma)))


def valid_shape(raw):
    """Validate even helper output: bounded size, finite coordinates, exact ends."""
    if not isinstance(raw, list) or not 8 <= len(raw) <= 2048:
        raise ValueError('Invalid motion shape size')
    points = []
    previous = -1.0
    for row in raw:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            raise ValueError('Invalid motion point')
        t, x, y = map(float, row)
        if not all(math.isfinite(v) for v in (t, x, y)) or not previous < t <= 1 or abs(x) > 2 or abs(y) > .5:
            raise ValueError('Invalid motion coordinate')
        previous = t
        points.append((t, x, y))
    if points[0] != (0., 0., 0.) or points[-1] != (1., 1., 0.):
        raise ValueError('Motion endpoints must be pinned')
    return points


class LearnedShapes:
    def __init__(self, config, rng):
        self.config = config
        self.rng = rng
        self.ready = queue.Queue(maxsize=8)
        self.stop = threading.Event()
        self.process = None
        self.thread = None
        self.start_lock = threading.Lock()
        self.cached = []
        self.error = None
        self.live_used = self.cached_used = 0
        try:
            bank = Path(config['bank'])
            if bank.stat().st_size > 4_000_000:
                raise ValueError('Motion bank is too large')
            data = json.loads(bank.read_text(encoding='utf-8'))
            if data.get('format') != 1 or not 1 <= len(data['shapes']) <= 256:
                raise ValueError('Invalid motion bank')
            self.cached = [valid_shape(shape) for shape in data['shapes']]
        except (OSError, ValueError, KeyError, TypeError) as exc:
            self.error = str(exc)

    def start(self):
        # Readiness checks construct controllers too. Start inference only when
        # a gesture actually requests a shape, so checks cannot leak helpers.
        with self.start_lock:
            helper = self.config.get('command') or self.config.get('python')
            if not self.stop.is_set() and self.thread is None and helper and self.config.get('repo'):
                self.thread = threading.Thread(target=self._pump, daemon=True, name='mouse-motion-model')
                self.thread.start()

    def _pump(self):
        try:
            env = dict({k:v for k,v in os.environ.items() if not k.upper().startswith('ABCURVES_')}, CUDA_VISIBLE_DEVICES='', OMP_NUM_THREADS='1',
                       NUMBA_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', PYTHONUTF8='1',
                       PYINSTALLER_RESET_ENVIRONMENT='1')
            script = self.config.get('worker', str(Path(__file__).with_name('motion_worker.py')))
            prefix = self.config.get('command') or [str(self.config['python']), '-B', str(script)]
            command = list(prefix) + ['--repo', str(self.config['repo']), '--seed', str(self.rng.randrange(2**30))]
            flags = (0x08000000 | 0x00004000) if os.name == 'nt' else 0
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       stdin=subprocess.DEVNULL, env=env, creationflags=flags)
            self.process = process
            if self.stop.is_set():
                process.terminate()
                return
            while not self.stop.is_set():
                line = process.stdout.readline(200_001)
                if not line:
                    raise RuntimeError('Motion helper stopped')
                if len(line) > 200_000:
                    raise ValueError('Motion helper output is too large')
                message = json.loads(line)
                if 'error' in message:
                    raise RuntimeError(message['error'])
                shape = valid_shape(message['shape'])
                while not self.stop.is_set():
                    try:
                        self.ready.put(shape, timeout=.1)
                        break
                    except queue.Full:
                        pass
        except Exception as exc:
            self.error = str(exc)
        finally:
            process = self.process
            if process is not None:
                if process.poll() is None:
                    process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
                if process.stdout:
                    process.stdout.close()

    def take(self):
        self.start()
        try:
            shape = self.ready.get_nowait()
            self.live_used += 1
            return shape
        except queue.Empty:
            if self.cached:
                self.cached_used += 1
                return self.rng.choice(self.cached)
            return None

    def close(self):
        self.stop.set()
        process = self.process
        if process is not None and process.poll() is None:
            process.terminate()
        if self.thread is not None:
            self.thread.join(timeout=.5)


def load_config(mode_override=None):
    from .install_config import ROOT
    try:
        path = ROOT / 'runtime/mouse-motion.json'
        config = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(config, dict):
            raise ValueError('Motion settings must be an object')
        for key in ('bank', 'repo', 'python'):
            if key in config:
                config[key] = str((ROOT / config[key]).resolve())
        config.pop('command', None)
        if getattr(sys, 'frozen', False):
            config.pop('python', None)
            config['repo'] = str((ROOT / 'runtime/mouse-motion/ABCurves').resolve())
            config['bank'] = str((ROOT / 'runtime/mouse-motion/frozen-shapes.json').resolve())
        config['worker'] = str(ROOT / 'live_client/motion_worker.py')
        if config.get('helper') == 'bundled':
            config['command'] = ([sys.executable, '--motion-worker'] if getattr(sys, 'frozen', False)
                                 else [sys.executable, '-B', config['worker']])
    except (OSError, ValueError, TypeError):
        config = {}
    mode = str(mode_override if mode_override is not None else os.environ.get('ROYALMIND_MOUSE_MOTION', config.get('mode', 'classic'))).lower()
    if mode not in ('classic', 'math', 'ml'):
        mode = 'classic'
    return mode, config


class MotionPlanner:
    def __init__(self, rng=None, mode='math', config=None):
        self.rng = rng or random.Random()
        self.style = HandStyle.sample(self.rng)
        self.mode = mode
        self.learned = LearnedShapes(config or {}, random.Random(self.rng.randrange(2**30))) if mode == 'ml' else None
        self.fallbacks = 0

    def dwell(self, kind, urgent=False):
        median, low, high = {
            'settle': (.030, .015, .060), 'hold': (.052, .025, .095),
            'battle_settle': (.006, .003, .012), 'battle_hold': (.033, .018, .060),
            'grab': (.022, .010, .040), 'release': (.013, .006, .025),
        }[kind]
        if urgent:
            median, low, high = ((.006, .004, .009) if 'settle' in kind else
                                 (.011, .008, .016) if kind == 'release' else (.014, .010, .018))
        return lognorm_clamped(self.rng, median * self.style.dwell, low, high)

    def waypoints(self, start, end, cap, *, minimum=.020, speed=9000., scale=1.,
                  viewport=None, landing=None, urgent=False, fixed_duration=None, learned=True):
        sx, sy = start
        ex, ey = end
        dx, dy = ex - sx, ey - sy
        distance = math.hypot(dx, dy)
        if cap <= 0 or distance < 3:
            return [(ex, ey, 0.)]
        base = distance / max(1., speed)
        nominal = max(minimum, min(cap, base))
        duration = (fixed_duration if fixed_duration is not None else self.rng.uniform(
            max(minimum, nominal*.85), min(cap, max(minimum*1.30, nominal*1.15))))
        duration = min(cap, max(min(minimum, cap), duration))
        shape = self.learned.take() if self.learned is not None and learned and not urgent else None
        if self.mode == 'ml' and learned and not urgent and shape is None:
            self.fallbacks += 1
        times = []
        elapsed = 0.
        while True:
            dt = lognorm_clamped(self.rng, 1 / self.style.cadence, .002, .018, .45)
            elapsed += dt
            if elapsed >= duration or len(times) >= 1022:
                break
            times.append(elapsed / duration)
        times.append(1.)
        skew = self.style.skew * self.rng.uniform(.95, 1.05)
        bend = min(24 * scale, distance * .055) * max(-1., min(1., self.style.bend + self.rng.gauss(0, .4)))
        noise = 0.
        overshoot = (not urgent and landing is not None and self.rng.random() < self.style.overshoot)
        extra = self.rng.uniform(2.5, 7.) * scale if overshoot else 0.
        index = 1
        result = []
        for f in times:
            if f == 1.:
                result.append((ex, ey, duration))
                break
            if shape is not None:
                while index < len(shape) - 1 and shape[index][0] < f:
                    index += 1
                a, b = shape[index - 1], shape[index]
                mix = (f - a[0]) / (b[0] - a[0])
                progress = a[1] + (b[1] - a[1]) * mix
                lateral = a[2] + (b[2] - a[2]) * mix
                # Bound transformed model excursions before passing them to Windows.
                progress = max(0., min(1., progress))
                side = max(-24 * scale, min(24 * scale, lateral * distance))
            else:
                u = f ** skew
                progress = u*u*u*(u*(6*u-15)+10)
                noise = .78 * noise + self.rng.gauss(0, self.style.tremor * scale)
                side = math.sin(math.pi * f) ** 2 * (bend + noise)
            along_extra = extra * math.sin(math.pi * (f - .65) / .35) if f > .65 else 0.
            px = sx + dx * progress + dx / distance * along_extra - dy / distance * side
            py = sy + dy * progress + dy / distance * along_extra + dx / distance * side
            # Once past the target, every point remains inside that same reviewed hit area.
            beyond = ((px-sx)*dx + (py-sy)*dy) > distance*distance
            if (progress >= .95 or beyond) and landing is not None:
                px, py = landing.clamp(px, py)
            if viewport is not None:
                px, py = viewport.clamp(px, py)
            result.append((int(round(px)), int(round(py)), duration * f))
        return result

    def release(self, point, landing, enabled=True):
        if not enabled or landing is None or self.rng.random() >= .25:
            return point
        dx, dy = self.rng.choice(((1, 0), (-1, 0), (0, 1), (0, -1)))
        return landing.clamp(point[0] + dx, point[1] + dy)

    def status(self):
        result = dict(mode=self.mode, fallbacks=self.fallbacks)
        if self.learned:
            result.update(buffered=self.learned.ready.qsize(), cached=len(self.learned.cached),
                          live_used=self.learned.live_used, cached_used=self.learned.cached_used,
                          helper_error=self.learned.error)
        return result

    def close(self):
        if self.learned:
            self.learned.close()
