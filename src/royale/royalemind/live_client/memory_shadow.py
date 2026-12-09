"""Mac memory shadow: read the game from memory during battles while the tester plays by hand. It never acts.

On an Apple-silicon Mac whose game file matches a verified arm64 table (game_build.abi_calibrated), the desktop
service of a Mac test build runs this beside whatever else the app is doing. It attaches through the in-guest reader
(memory_state.Reader over inguest_reader.InGuestStream, never the one-off helpers), finds each battle, reads it about
20 times a second and writes a compact comparison log per battle:

* entity counts (own / enemy, troops and buildings, projectiles), own hand, next card and elixir, tower HP for each
  side, the read rate and read latency, and why reads were refused;
* where screen vision can run (a known deck, the vision assets present, no app session using the screen), the
  same fields as vision sees them, every few seconds.

A session log, written from app start, records every connection result and battle search (its outcome, reason,
in-guest time and the in-guest reader's last error), so a test that never finds a battle still returns data.

The logs never hold player names, tags, clan, chat, device names, file paths or memory addresses: only the numbers
above, game card ids and the game build. The shadow runs only in Mac test builds (shadow_enabled). Autoplay from
memory is AUTOPLAY_FROM_MEMORY (on since 2026-12-04; the shadow is then off); autoplay_readiness() names what is unverified.
"""
from __future__ import annotations

import json
import os
import re
import statistics
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from .game_build import abi_calibrated, field_verified, layout, normalize_abi
from .tower_types import ARENA_TOWERS, KING_TOWERS

# Build switch for autoplay from memory on a Mac. On since the supervised play-test (2026-12-04): a Mac player may pick
# Root memory, and Setup installs the in-guest reader. Each game build still needs its arm64 table's autoplay_validated
# (Reader.verify_build); Root memory is the Mac default (mac_default_observer); unverified fields stay closed.
AUTOPLAY_FROM_MEMORY = True

FORMAT = 'royalemind-memory-shadow/2'
SESSION_FORMAT = 'royalemind-memory-session/1'
ARM64 = 'arm64-v8a'
SHADOW_ENV = 'ROYALEMIND_MEMORY_SHADOW'
DEFAULT_HZ = 20                 # reads a second during a battle (estimate: ~1-2% of one guest core, from 1,506 reads/s at 98%)
# Battle searches while Clash Royale is in front and no battle is found: every 4 s, every 8 s after 3 empty
# searches, every 15 s after 6. A search is a full heap scan in the guest (estimate: a few hundred ms of one core,
# from tester2's in-battle scan 175 ms + worldstate 250 ms, n=1); the session log records each one's in-guest time.
SEARCH_BACKOFF = ((3, 4.0), (6, 8.0), (None, 15.0))
BACKGROUND_CHECK_S = 5.0        # Clash Royale not in front: only a cheap focus check, no scan
VISION_EVERY_S = 3.0            # between vision comparisons
STALL_AFTER_FAILED = 40         # consecutive failed reads (about 2 s): check whether the battle is still there
# Each check is a full heap scan, so later checks wait longer: the 2nd at least 10 s after the 1st, then 30 s apart.
# After MAX_STALLS checks that find the battle still there but unreadable, the battle ends as 'stalled' and is not
# searched for again (one scan per STALLED_SEARCH_S at most) until a search finds no battle or the game leaves the
# front. 200 good reads in a row (about 10 s) reset the count.
STALL_RECHECK_S = (10.0, 30.0)
MAX_STALLS = 4
STALL_RESET_AFTER_OK = 200
STALLED_SEARCH_S = 30.0
KEEP_LOGS = 40
KEEP_SESSIONS = 10
SESSION_MAX_BYTES = 2 * 1024 * 1024
CARD_LEVELS = tuple(range(1, 17))
FLAG_LABELS = (
    ('monk_deflect', 'Monk deflect'),
    ('valk_whirlwind', 'Valkyrie whirlwind'),
    ('bowler_hero', 'Bowler hero ability'),
)


def autoplay_readiness(version, abi) -> dict:
    """What autoplay from memory still lacks on (game version, ABI). Never allows it while the switch is off."""
    missing = []
    try:
        profile = layout(version, abi=abi)
    except ValueError:
        return dict(switch=AUTOPLAY_FROM_MEMORY, allowed=False, missing=['a table for this game version'])
    if not abi_calibrated(version, abi):
        missing.append('memory layout')
    if not profile.get('combat_states_verified', normalize_abi(abi) == 'x86_64'):
        missing.append('combat states')
    if not profile.get('abilities_validated'):
        missing.append('champion and hero abilities')
    missing += [label for flag, label in FLAG_LABELS if not field_verified(version, abi, flag)]
    if not profile.get('autoplay_validated'):
        missing.append('a live play-test sign-off')
    return dict(switch=AUTOPLAY_FROM_MEMORY, allowed=AUTOPLAY_FROM_MEMORY and not missing, missing=missing)


def shadow_enabled(app_version, environ=None) -> bool:
    """On only in Mac memory test builds ('-mactest' versions); ROYALEMIND_MEMORY_SHADOW=0 turns it off there. A public
    build never runs it, whatever the switch says: only test builds stop it cleanly before quitting."""
    if '-mactest' not in (app_version or '') or AUTOPLAY_FROM_MEMORY:
        return False      # with play from memory on, sessions read memory themselves; the shadow would share the reader
    return (os.environ if environ is None else environ).get(SHADOW_ENV) != '0'


def search_interval(empty_searches: int) -> float:
    for below, seconds in SEARCH_BACKOFF:
        if below is None or empty_searches < below:
            return seconds
    return SEARCH_BACKOFF[-1][1]


def mac_default_observer() -> str:
    """The Mac's default observer: Root memory, as in the app's prefs (Screen vision is no longer a customer choice)."""
    return 'memory' if AUTOPLAY_FROM_MEMORY else 'vision'


_HEX = re.compile(r'0x[0-9a-fA-F]+')
_DIGITS = re.compile(r'\d{4,}')
# Home folders on macOS, Linux and Windows and any path below them become "~": no user names reach a log.
_HOME = re.compile(r'(?:/Users/|/home/|/private/var/folders/|/var/folders/|[A-Za-z]:[\\/]+Users[\\/]+)[^\s\'"]*',
                   re.IGNORECASE)


def short_reason(error, limit=90) -> str:
    """A refusal reason without file paths, addresses, long numbers or helper output (Command failed (6): <rows>)."""
    text = str(error) or type(error).__name__
    text = text.split(': {', 1)[0].split('\n', 1)[0]
    home = str(Path.home())
    if len(home) > 3:
        text = text.replace(home, '~')
    text = _HOME.sub('~', text)
    text = _DIGITS.sub('N', _HEX.sub('0x?', text))
    return text[:limit]


def _pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, int(q / 100 * len(ordered)))], 2)


def towers(state: dict, own: int) -> dict:
    """Tower HP by side: king, then the arena towers sorted (left/right flip with the seat, so they are not named)."""
    out = {}
    for label, mine in (('mine', True), ('enemy', False)):
        rows = [e for e in state.get('entities', ()) if e.get('name') in ARENA_TOWERS and (e.get('owner') == own) == mine]
        king = [int(e.get('hp', 0)) for e in rows if e.get('name') in KING_TOWERS]
        others = sorted(int(e.get('hp', 0)) for e in rows if e.get('name') not in KING_TOWERS)
        out[label] = dict(king=king[0] if len(king) == 1 else None, towers=others)
    return out


def summarize(state: dict, own: int) -> dict:
    """The compact, anonymised fields of one parsed snapshot (memory_policy.parse_snapshot) or vision snapshot."""
    deck = state.get('deck') or []
    hand_slots = state.get('hand_slots') or []
    queue = state.get('queue_slots') or []
    hand = [int(deck[i]['card_id']) for i in hand_slots if 0 <= i < len(deck)]
    units = [e for e in state.get('entities', ()) if e.get('name') not in ARENA_TOWERS]
    alive = [e for e in units if e.get('hp', 1) > 0]
    elixir = state.get('elixir')
    return dict(
        tick=int(state.get('tick', 0)),
        objects=len(alive) + len(state.get('projectiles', ())),
        units_mine=sum(1 for e in alive if e.get('owner') == own),
        units_enemy=sum(1 for e in alive if e.get('owner') != own),
        projectiles=len(state.get('projectiles', ())),
        hand=hand,
        next=int(deck[queue[0]]['card_id']) if queue and 0 <= queue[0] < len(deck) else None,
        elixir=round(elixir / 10000.0, 2) if isinstance(elixir, (int, float)) else None,
        towers=towers(state, own),
    )


def compare(mem: dict, vis: dict) -> dict:
    """Memory against vision on the same fields (vision's own seat is always the bottom: owner 1)."""
    hand_matches = sum(1 for a, b in zip(mem['hand'], vis['hand']) if a == b)

    def tower_err(side):
        a, b = mem['towers'][side], vis['towers'][side]
        diffs = []
        if a['king'] is not None and b['king'] is not None:
            diffs.append(abs(a['king'] - b['king']))
        diffs += [abs(x - y) for x, y in zip(a['towers'], b['towers'])]
        return max(diffs) if diffs else None

    return dict(
        elixir_err=None if mem['elixir'] is None or vis['elixir'] is None else round(abs(mem['elixir'] - vis['elixir']), 2),
        hand_matches=hand_matches, hand_len=len(mem['hand']),
        units_mem=mem['units_mine'] + mem['units_enemy'], units_vis=vis['units_mine'] + vis['units_enemy'],
        projectiles_mem=mem['projectiles'], projectiles_vis=vis['projectiles'],
        tower_hp_err_mine=tower_err('mine'), tower_hp_err_enemy=tower_err('enemy'),
    )


FOCUS_COMMAND = 'dumpsys window displays | grep -E "mCurrentFocus|mFocusedApp"'


class NoBattle(Exception):
    """A complete search found no battle (the usual result in the menus)."""


class ReaderSource:
    """The real memory path: memory_state.Reader over the in-guest stream, as autoplay on a Mac would use it."""

    def __init__(self, device, install=None, *, schema=None):
        from .memory_state import Reader
        self.device = device
        self.schema = schema
        self.reader = Reader(own=1, early_deployments=False, combat_fields=True, device=device)
        self.pid = self.reader.pid
        # The game file first (libg digest, no helper needed), so an unverified build leaves nothing on the device.
        self.build = self.reader.verify_build(allow_unvalidated=True, verify_helpers=False)
        self.version, self.abi = self.build['version'], self.build['abi']
        if not abi_calibrated(self.version, self.abi):
            raise ShadowOff(f'game build {self.version} is not verified for Mac memory reading')
        if install is not None:
            install(device)
        self.build = self.reader.verify_build(allow_unvalidated=True)
        self.guest_ms = {}
        command = self.reader.command

        def timed(mode, *args, **kwargs):
            self.guest_ms.pop(mode, None)
            try:
                return command(mode, *args, **kwargs)
            finally:
                stream = getattr(self.reader, 'stream', None)
                if stream is not None and stream.last_elapsed_us is not None:
                    self.guest_ms[mode] = round(stream.last_elapsed_us / 1000.0, 1)
        self.reader.command = timed

    def alive(self) -> bool:
        from .device import PACKAGE
        try:
            return self.device.call('shell', 'pidof', PACKAGE).strip() == self.pid
        except Exception:
            return False

    def in_front(self) -> bool:
        """Clash Royale has the focus. One `dumpsys window displays` filtered in the guest (measured on Android 12
        x86_64 MuMu, 2026-12-03: 9 ms in the guest, n=10, about 190 bytes back; a full `dumpsys window` is 13 ms and
        31 KB). No memory scan. Unknown counts as in front."""
        from .device import PACKAGE
        try:
            text = self.device.call('shell', FOCUS_COMMAND)
        except Exception:
            return True   # unknown: search anyway rather than never
        lines = [line for line in text.splitlines() if 'mCurrentFocus' in line or 'mFocusedApp' in line]
        return not lines or any(PACKAGE + '/' in line for line in lines)

    def discover(self):
        """The battle's state address, or NoBattle; self.last_search holds what the search cost and saw."""
        self.last_search = {}
        try:
            return self.reader.discover(deadline=time.monotonic() + 8)['address']
        except ValueError as error:
            if 'current kings' in str(error):
                raise NoBattle(short_reason(error)) from None
            raise
        finally:
            report = getattr(self.reader, 'discovery_report', None) or {}
            scan = report.get('scan') or {}
            summary = next((r for r in scan.get('rows', ()) if r.get('kind') == 'search_summary'), {})
            self.last_search = dict(scan_guest_ms=self.guest_ms.get('scan'), worldstate_guest_ms=self.guest_ms.get('worldstate'),
                                    scanned_mb=round(summary['scanned_bytes'] / 1048576, 1) if 'scanned_bytes' in summary else None,
                                    complete=summary.get('complete'), search_reason=summary.get('reason'))

    def read(self, root, own):
        from .memory_policy import parse_snapshot
        from .schema_tables import BASE_SCHEMA, infer_snapshot_schema, normalize_schema
        self.reader.own = own
        snap = self.reader.command('state', root)
        schema = normalize_schema(self.schema) if self.schema is not None else infer_snapshot_schema(snap)
        schema_kw = {'schema': schema} if schema != BASE_SCHEMA else {}
        return parse_snapshot(snap, own, CARD_LEVELS, allow_any_deck=True, **schema_kw)

    def transport(self) -> str:
        stream = getattr(self.reader, 'stream', None)
        return 'stream' if stream is not None and not stream.closed else 'down'

    def stream_error(self):
        error = getattr(self.reader, 'stream_error', None)
        return short_reason(error) if error else None

    def close(self):
        try:
            self.reader.close_stream()
        except Exception:
            pass


def install_helpers(device) -> None:
    """Push the in-guest reader (the only file the Mac path uses), verified by digest, only when it differs."""
    import hashlib
    from .inguest_reader import ARM64_ONLY_HELPERS
    from .setup_actions import helper_source
    from .setup_check import _push_observer_helper
    for name in ARM64_ONLY_HELPERS:
        source = helper_source(name, ARM64)
        if not source.is_file():
            raise ValueError('the app is missing its memory reader files')
        expected = hashlib.sha256(source.read_bytes()).hexdigest()
        try:
            current = device.call('shell', 'sha256sum', '/data/local/tmp/' + name).split()[:1]
        except Exception:
            current = []
        if current != [expected]:
            _push_observer_helper(device, source, '/data/local/tmp/' + name, expected=expected)


def remove_helpers(device) -> None:
    """Remove what install_helpers pushed (best effort: the device may already be stopped)."""
    from .inguest_reader import ARM64_ONLY_HELPERS
    try:
        device.call('shell', 'rm', '-f', *('/data/local/tmp/' + name for name in ARM64_ONLY_HELPERS))
    except Exception:
        pass


def connect_device():
    """The selected MuMu device, if it is an arm64 device whose adb shell is already root. Never runs `adb root`."""
    from .device import Device
    device = Device(require_adb=True)
    abi = device.abi()
    if abi != ARM64:
        raise ShadowOff('this device is not an Apple-silicon MuMu device')
    ident = device.call('shell', 'id').strip()
    if not re.search(r'\buid=0\b', ident):
        raise ShadowOff("MuMu's Android shell is not root")
    device._direct_root = True
    return device


class ShadowOff(Exception):
    """Memory reading cannot run here; the message is shown to the tester."""


class SessionLog:
    """One JSON-lines log per app run: connection results and every battle search, written as they happen."""

    def __init__(self, folder: Path, clock, app_version, hz):
        self.folder, self.clock = folder, clock
        self.started = clock()
        self.path = None
        self.file = None
        self.bytes = 0
        self.dropped = 0
        self.lock = threading.Lock()
        self.header = dict(kind='session', format=SESSION_FORMAT, app_version=app_version, hz=hz,
                           utc=datetime.now(timezone.utc).isoformat(timespec='seconds'))

    def write(self, kind, **fields):
        with self.lock:
            try:
                if self.file is None:
                    self.folder.mkdir(parents=True, exist_ok=True)
                    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
                    self.path = self.folder / f'session-{stamp}.jsonl'
                    self.file = self.path.open('a', encoding='utf-8', buffering=1)
                    self._line(self.header)
                    sessions = sorted(self.folder.glob('session-*.jsonl'))
                    for old in sessions[:-KEEP_SESSIONS]:
                        old.unlink()
                if self.bytes >= SESSION_MAX_BYTES and kind == 'search':
                    self.dropped += 1   # past the cap: searches are only counted (state changes are still written)
                    return
                row = dict(kind=kind, t=round(self.clock() - self.started, 1), **fields)
                if self.dropped:
                    row['searches_not_written'] = self.dropped
                self._line(row)
            except OSError:
                pass

    def _line(self, row):
        text = json.dumps(row, separators=(',', ':')) + '\n'
        self.file.write(text)
        self.bytes += len(text)

    def close(self):
        with self.lock:
            if self.file is not None:
                self.file.close()
                self.file = None


class MemoryShadow:
    """Background memory reader for the tester's own battles. Thread-safe status(); logs under `folder`."""

    def __init__(self, folder, *, hz=None, connect=None, vision_factory=None, busy=lambda: False,
                 on_status=None, app_version=None, clock=time.monotonic, sleep=None, cleanup=None):
        self.folder = Path(folder)
        env_hz = os.environ.get('ROYALEMIND_MEMORY_SHADOW_HZ')
        self.hz = max(1, min(60, int(hz or (env_hz if env_hz and env_hz.isdigit() else DEFAULT_HZ))))
        self.connect = connect or self._connect
        self.cleanup = cleanup if cleanup is not None else remove_helpers
        self.vision_factory = vision_factory if vision_factory is not None else default_vision
        self.busy = busy
        self.on_status = on_status
        self.app_version = app_version or os.environ.get('ROYALEMIND_APP_VERSION')
        self.clock = clock
        self.stop_event = threading.Event()
        self._sleep = sleep or self.stop_event.wait
        self.lock = threading.Lock()
        self.thread = None
        self.device = None
        self._pushed = False
        self.session = SessionLog(self.folder, clock, self.app_version, self.hz)
        self._last_off = None
        self._status = dict(state='starting', line='Memory reading: starting', objects=None, readsPerSecond=None,
                            battles=0, logFile=None, lastSearch=None, autoplay=None)

    # -- status -------------------------------------------------------------------------------------------------
    def status(self) -> dict:
        with self.lock:
            return dict(self._status)

    def _set(self, **changes):
        with self.lock:
            before = dict(self._status)
            self._status.update(changes)
            after = dict(self._status)
        if after != before and self.on_status is not None:
            try:
                self.on_status(after)
            except Exception:
                pass

    def _off(self, reason):
        if reason != self._last_off:
            self.session.write('off', reason=reason)
            self._last_off = reason
        self._set(state='off', line=f'Memory reading: off ({reason})', objects=None, readsPerSecond=None)

    def _waiting(self, detail=None):
        line = 'Memory reading: on, waiting for a battle' + (f' (last search: {detail})' if detail else '')
        self._set(state='waiting', line=line, objects=None, readsPerSecond=None, lastSearch=detail)

    # -- lifecycle ----------------------------------------------------------------------------------------------
    def start(self):
        if self.thread is None:
            self.session.write('start')
            self.thread = threading.Thread(target=self.run, daemon=True, name='memory-shadow')
            self.thread.start()
        return self

    def stop(self, wait=None):
        """Stop reading; with `wait`, give the thread that long to end its battle log and remove its helper."""
        self.stop_event.set()
        if wait and self.thread is not None:
            self.thread.join(wait)

    def _connect(self):
        from .device import PACKAGE
        device = connect_device()
        self.device = device
        try:
            pid = device.call('shell', 'pidof', PACKAGE).strip()
        except Exception:
            pid = ''
        if not pid.isdecimal():
            raise ShadowOff('Clash Royale is not running')
        def install(device):
            install_helpers(device)
            self._pushed = True
        try:
            return ReaderSource(device, install=install)
        except ValueError as error:
            text = str(error)
            if 'library changed' in text or 'not calibrated' in text or 'Unsupported official client version' in text:
                raise ShadowOff('this Clash Royale version is not verified for Mac memory reading yet') from None
            raise

    def run(self):
        try:
            while not self.stop_event.is_set():
                source = None
                try:
                    source = self.connect()
                    if not abi_calibrated(source.version, source.abi):
                        raise ShadowOff(f'game build {source.version} is not verified for Mac memory reading')
                    self._last_off = None
                    self.session.write('attached', game_version=source.version, abi=source.abi,
                                       libg_sha256=source.build.get('libg_sha256'))
                    self._set(autoplay=autoplay_readiness(source.version, source.abi))
                    self._attached(source)
                except ShadowOff as off:
                    self._off(str(off))
                    self._sleep(15)
                except Exception as error:
                    # Unknown game file, game closed, device stopped...: memory stays off and says why.
                    self._off(short_reason(error))
                    self._sleep(15)
                finally:
                    if source is not None:
                        source.close()
                        self._remove_reader()      # the game closed or the device went away: leave nothing behind
        finally:
            self._remove_reader()
            self.session.write('stop')
            self.session.close()

    def _remove_reader(self):
        if self.device is not None and self._pushed:
            self.cleanup(self.device)
            self._pushed = False

    def _attached(self, source):
        stalled = set()           # roots given up as unreadable: not searched for again until the game moves on
        empty = 0
        detail = None
        front = True
        while not self.stop_event.is_set():
            if not source.alive():
                raise ShadowOff('Clash Royale is not running')
            if not source.in_front():
                if front:
                    self.session.write('background')
                front = False
                stalled.clear()
                self._waiting('Clash Royale is not in front')
                self._sleep(BACKGROUND_CHECK_S)
                continue
            if not front:
                # Back in front: search at once and from the shortest interval again.
                front, empty, detail = True, 0, None
                self.session.write('front')
            self._waiting(detail)
            t0 = self.clock()
            root, result, reason = None, 'battle', None
            try:
                root = source.discover()
            except NoBattle as none:
                result, reason = 'none', str(none)
            except Exception as error:
                result, reason = 'error', short_reason(error)
            search = dict(result=result, reason=reason, host_ms=round((self.clock() - t0) * 1000.0, 1),
                          stream_error=source.stream_error(), **(getattr(source, 'last_search', None) or {}))
            if result == 'none':
                stalled.clear()           # the menus: a later battle may reuse an address
            own = finalized = None
            if root is not None and root in stalled:
                search.update(result='stalled', reason='this battle could not be read')
            elif root is not None:
                # One read decides: a finalized world is a result screen (the last battle's, or one we missed);
                # an unfinalized one is a battle, even at an address a finished battle used before.
                own, finalized = self._probe(source, root)
                if own is None:
                    search.update(result='seat', reason='neither seat reads a full deck')
                elif finalized:
                    search.update(result='finished', reason='a battle\'s result screen')
            if search['result'] != 'battle':
                empty += 1
                detail = search['reason']
                search['next_in_s'] = search_interval(empty)
                if search['result'] == 'stalled':
                    search['next_in_s'] = max(search['next_in_s'], STALLED_SEARCH_S)
                self.session.write('search', **search)
                self._waiting(detail)
                self._sleep(search['next_in_s'])
                continue
            self.session.write('search', own_seat=own, **search)
            empty, detail = 0, None
            end = self._battle(source, root, own)
            if end == 'stalled':
                stalled.add(root)

    @staticmethod
    def _probe(source, root):
        """(own seat, finalized): the seat whose full eight-card deck reads (the enemy's deck is unknown until
        played), seat 1 if both, and whether that read shows a finished battle. (None, None) if neither reads."""
        found = []
        for own in (1, 0):
            try:
                found.append((own, bool(source.read(root, own).get('finalized'))))
            except Exception:
                pass
        return found[0] if found else (None, None)

    def _still_there(self, source, root):
        """After a failure streak: is the same battle still the current one? (True / False)"""
        try:
            return source.discover() == root
        except Exception:
            return False

    # -- one battle ---------------------------------------------------------------------------------------------
    def _battle(self, source, root, own):
        self.folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
        path = self.folder / f'shadow-{stamp}.jsonl'
        started = self.clock()
        period = 1.0 / self.hz
        vision, vision_state = None, None
        sec = dict(ok=0, failed=0, lat=[], reasons={})
        total = dict(ok=0, failed=0, lat=[], reasons={}, vision=0, vision_failed=0, stalls=0)
        consecutive = 0
        ok_run = 0
        stalls = 0
        next_check = None        # earliest time of the next stall check (None: after the next failure streak)
        last = None
        end = 'interrupted'
        next_read = started
        next_second = started + 1.0
        next_vision = started + VISION_EVERY_S
        self.session.write('battle_start', log=path.name, own_seat=own)
        with path.open('w', encoding='utf-8', buffering=1) as log:
            def write(row):
                log.write(json.dumps(row, separators=(',', ':')) + '\n')
            write(dict(kind='header', format=FORMAT, app_version=self.app_version, game_version=source.version,
                       abi=source.abi, libg_sha256=source.build.get('libg_sha256'), hz=self.hz, own_seat=own,
                       utc=datetime.now(timezone.utc).isoformat(timespec='seconds')))
            self._set(state='reading', battles=self.status()['battles'] + 1, logFile=path.name, lastSearch=None,
                      line='Memory reading: battle found, reading')
            while not self.stop_event.is_set():
                t0 = self.clock()
                try:
                    state = source.read(root, own)
                    took = (self.clock() - t0) * 1000.0
                    sec['ok'] += 1; total['ok'] += 1; sec['lat'].append(took); total['lat'].append(took)
                    consecutive = 0
                    ok_run += 1
                    if ok_run >= STALL_RESET_AFTER_OK and stalls:
                        stalls, next_check = 0, None
                    last = summarize(state, own)
                    if state.get('finalized'):
                        end = 'finalized'
                        break
                except Exception as error:
                    reason = short_reason(error)
                    sec['failed'] += 1; total['failed'] += 1
                    sec['reasons'][reason] = sec['reasons'].get(reason, 0) + 1
                    total['reasons'][reason] = total['reasons'].get(reason, 0) + 1
                    consecutive += 1
                    if consecutive >= STALL_AFTER_FAILED and (next_check is None or self.clock() >= next_check):
                        # Keep the same battle while it is still the current one (a stream restart, a long pause);
                        # end when the game no longer shows it, or give up after MAX_STALLS checks.
                        still = self._still_there(source, root)
                        stalls += 1
                        total['stalls'] += 1
                        ok_run = 0            # stalls reset after STALL_RESET_AFTER_OK good reads since the last stall
                        give_up = still and stalls >= MAX_STALLS
                        row = dict(kind='stall', t=round(self.clock() - started, 1), failed_reads=consecutive,
                                   still_there=still, stream_error=source.stream_error())
                        if give_up:
                            row.update(gave_up=True, reason=max(total['reasons'], key=total['reasons'].get))
                        write(row)
                        if not still:
                            end = 'lost'
                            break
                        if give_up:
                            end = 'stalled'
                            break
                        next_check = self.clock() + STALL_RECHECK_S[min(stalls, len(STALL_RECHECK_S)) - 1]
                        consecutive = 0
                now = self.clock()
                if now >= next_second:
                    elapsed = now - (next_second - 1.0)
                    rate = round(sec['ok'] / elapsed, 1) if elapsed > 0 else None
                    write(dict(kind='sample', t=round(now - started, 1), reads_ok=sec['ok'], reads_failed=sec['failed'],
                               reads_per_s=rate, read_ms_p50=_pct(sec['lat'], 50), read_ms_p95=_pct(sec['lat'], 95),
                               refused=sec['reasons'] or None, transport=source.transport(),
                               stream_error=source.stream_error() if sec['failed'] else None, **(last or {})))
                    if sec['ok']:
                        objects = last['objects'] if last else None
                        self._set(state='reading', objects=objects, readsPerSecond=rate,
                                  line=f'Memory reading: OK, {objects} objects, {rate:g} reads/s')
                    else:
                        why = next(iter(sec['reasons']), 'no reads')
                        self._set(state='failing', objects=None, readsPerSecond=0.0,
                                  line=f'Memory reading: reads failing ({why})')
                    sec = dict(ok=0, failed=0, lat=[], reasons={})
                    next_second = now + 1.0
                if last is not None and now >= next_vision:
                    next_vision = now + VISION_EVERY_S
                    if vision is None and vision_state is None:
                        vision, vision_state = self._open_vision(source, root, own, write)
                    if vision is not None and not self.busy():
                        try:
                            vis = vision(last)
                            total['vision'] += 1
                            write(dict(kind='vision', t=round(now - started, 1), tick=last['tick'],
                                       memory={k: last[k] for k in ('hand', 'elixir', 'units_mine', 'units_enemy', 'projectiles', 'towers')},
                                       vision={k: vis[k] for k in ('hand', 'elixir', 'units_mine', 'units_enemy', 'projectiles', 'towers')},
                                       **compare(last, vis)))
                        except Exception as error:
                            total['vision_failed'] += 1
                            if total['vision_failed'] <= 3:
                                write(dict(kind='vision_error', t=round(now - started, 1), reason=short_reason(error)))
                next_read += period
                wait = next_read - self.clock()
                if wait > 0:
                    self._sleep(wait)
                else:
                    next_read = self.clock()
            wall = max(1e-6, self.clock() - started)
            summary = dict(kind='battle_end', end=end, finalized=end == 'finalized', seconds=round(wall, 1),
                           reads_ok=total['ok'], reads_failed=total['failed'], stalls=total['stalls'],
                           reads_per_s=round(total['ok'] / wall, 1), read_ms_p50=_pct(total['lat'], 50),
                           read_ms_p95=_pct(total['lat'], 95), read_ms_p99=_pct(total['lat'], 99),
                           refused=total['reasons'] or None, vision_compared=total['vision'],
                           vision_failed=total['vision_failed'], last=last)
            write(summary)
        self.session.write('battle_end', log=path.name, end=end, seconds=summary['seconds'], reads_ok=total['ok'],
                           reads_failed=total['failed'], stalls=total['stalls'])
        self._prune()
        self._waiting()
        return end

    def _open_vision(self, source, root, own, write):
        try:
            deck_state = source.read(root, own)
            vision = self.vision_factory(source, deck_state)
            if vision is None:
                raise ShadowOff('screen vision is not available here')
            write(dict(kind='vision_on'))
            return vision, 'on'
        except Exception as error:
            write(dict(kind='vision_off', reason=short_reason(error)))
            return None, 'off'

    def _prune(self):
        logs = sorted(self.folder.glob('shadow-*.jsonl'))
        for old in logs[:-KEEP_LOGS]:
            try:
                old.unlink()
            except OSError:
                pass

    # -- export -------------------------------------------------------------------------------------------------
    def export(self, destination_dir) -> dict:
        """Zip the session and battle logs (no names, tags, clan or paths) and the current status into one file.
        Works with no battle at all: the session log then shows why none was found."""
        found = sorted(self.folder.glob('session-*.jsonl')) + sorted(self.folder.glob('shadow-*.jsonl')) \
            if self.folder.is_dir() else []
        destination_dir = Path(destination_dir)
        destination_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
        target = destination_dir / f'RoyaleMind memory check {stamp}.zip'
        with zipfile.ZipFile(target, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
            for log in found:
                bundle.write(log, log.name)
            bundle.writestr('status.json', json.dumps(self.status(), indent=2))
        return dict(path=str(target), files=len(found), battles=sum(1 for f in found if f.name.startswith('shadow-')))


def default_vision(source, deck_state):
    """Screen vision for comparison: the MuMu screen through adb, the HUD for this deck. None when unavailable."""
    from .memory_policy import match_deck
    from .vision_observer import create_vision_observer
    from .window_capture import WindowCapture
    deck = list(deck_state.get('deck', ()))
    forms = [c['slot_words'][1] for c in deck] if all('slot_words' in c for c in deck) else None
    deck_id = match_deck([c['card_id'] for c in deck], forms)
    if deck_id is None:
        raise ShadowOff('screen vision needs one of the app\'s decks')
    observer = create_vision_observer(deck_id, require_detector=False, threads=1)
    capture = WindowCapture(source.device)

    def observe(_mem_summary):
        rgb = capture.grab_rgb()
        return summarize(observer.observe(rgb, read_towers=True), 1)
    return observe


def summary_text(path) -> str:
    """One line per battle for a quick read of an exported log (used by tests and by us on returned logs)."""
    rows = [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]
    end = next((r for r in rows if r['kind'] == 'battle_end'), None)
    samples = [r for r in rows if r['kind'] == 'sample']
    rates = [r['reads_per_s'] for r in samples if r.get('reads_per_s')]
    return json.dumps(dict(samples=len(samples), median_rate=statistics.median(rates) if rates else None,
                           battle_end=end))
