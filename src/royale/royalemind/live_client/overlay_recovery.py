"""The bounded unknown-screen recovery ladder, used between matches only (after a match, before the Battle press, at
session start and at a challenge run end).

Each step looks at two settled frames, classifies them (live_client.screen_kind) with OCR words, and then:
  * lobby_ready: done;
  * shop_or_spend_danger: stops at once, with nothing pressed (no button, no neutral tap, no Back key);
  * known_reward_claim / known_dismiss: presses only the proved target (the reveal or celebration itself, the road's
    OK, the event pop-up's red X, the result OK, the tooltip's empty background, or one free OK / Collect word);
  * unknown_overlay: a tap on a checked-empty neutral point, then the Android Back key (MuMu over ADB only), in turn;
  * the game's own main screen without the selected lobby (another tab, another mode, a paid event button): nothing,
    so the caller keeps its own message;
  * two frames that disagree, or a battle on screen: nothing, wait.
After LADDER_ATTEMPTS steps or LADDER_SECONDS it stops with a clear message and saves the frame (overlay-stop.png and
overlay-stop.json beside the session's other captures). Every step is reported through nav.on_screen for telemetry.
Words read on screen stay in the local diagnostic file only; telemetry carries kinds and counts, never OCR text."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import time

from . import screen_kind as sk

LADDER_ATTEMPTS = 6           # recovery steps per ladder (each looks at two settled frames first)
LADDER_SECONDS = 60.          # no new step starts after this long from the first step
SETTLE_SECONDS = .6           # between the two frames of one step
AFTER_TAP_SECONDS = 1.0       # let the screen animate after a tap or a Back key
UNKNOWN_SETTLE_SECONDS = 2.5  # an unrecognised screen must persist this long before the first step
SPEND_MESSAGE = ('Autoplay stopped on a shop or purchase screen and pressed nothing there. Close it in Clash Royale, '
                 'then start autoplay again. A picture was saved in Diagnostics.')
UNKNOWN_MESSAGE = ("Autoplay stopped: a screen it doesn't recognise stayed up after several safe tries. Close it in "
                   "Clash Royale, then start autoplay again. A picture was saved in Diagnostics.")
DIAGNOSTIC_NAME = 'overlay-stop'


class OverlayStopError(ValueError):
    """The ladder stopped. str() is the customer message; kind / attempts / reason ride along for the log only."""
    def __init__(self, message, *, kind=sk.UNKNOWN_OVERLAY, attempts=0, reason=None):
        super().__init__(message)
        self.kind = kind; self.attempts = attempts; self.reason = reason


def blank_frame(image):
    """True for a missing, dark or flat frame (loading, a transition, a black capture): nothing there to dismiss."""
    if image is None:
        return True
    import numpy as np
    grey = np.asarray(image.convert('L'), dtype=np.float32)
    return float(grey.mean()) < 30 or float(grey.std()) < 12


def unknown_message(attempts=None):
    """The customer message (one fixed text, so the app can translate it); attempts is for the log only."""
    return UNKNOWN_MESSAGE


_PATHLIKE = re.compile(r'([A-Za-z]:[\\/]|[\\/](users|home|var|tmp|private|library)[\\/]|\\\\)', re.I)


def safe_reason(text, limit=200):
    """A stop reason for telemetry: our own message, shortened; anything that looks like a file path is dropped."""
    text = str(text or '').strip()
    if _PATHLIKE.search(text):
        return 'error (details kept on this PC)'
    # Free text from an exception can carry a device address, a serial, an instance name or other quoted detail:
    # quoted text is dropped and every number becomes '#'. Our own messages keep their wording.
    text = re.sub(r'"[^"]*"|(?<!\w)\'[^\']{2,}\'(?!\w)|`[^`]*`', '"..."', text)
    text = re.sub(r'\d+', '#', text)
    return text[:limit]


def _platform(nav):
    device = getattr(nav, 'device', None)
    if type(device).__name__ == 'PCDevice' or getattr(device, 'target_mode', None) == 'pc':
        return 'pc-client'
    return 'mumu'


def _app_version():
    try:
        from .app_version import app_version
        return app_version()
    except Exception:
        return None


def back_key_available(nav):
    """The Android Back key is sent only to MuMu over ADB (the official PC client gets none)."""
    device = getattr(nav, 'device', None)
    if device is None or _platform(nav) == 'pc-client':
        return False
    return bool(getattr(device, 'require_adb', True)) and callable(getattr(device, 'call', None))


RESOURCE_BAR_BOX = (0, 0, 1080, 110)
RESOURCE_GEM_MIN = .004             # the green gem icon at full brightness (share of the bar's pixels)
RESOURCE_COIN_MIN = .008            # the gold coin icon at full brightness


def resource_bar_bright(image):
    """The game's resource bar (gold coin and green gem) at full brightness along the top: shown on every main tab
    (Battle, Cards, Shop, Clan, Events) and dimmed or hidden under pop-ups, rewards and celebrations."""
    import numpy as np
    if image is None or image.size != sk.FRAME_SIZE:
        return False
    top = np.asarray(image.convert('RGB').crop(RESOURCE_BAR_BOX)).astype(np.int16)
    r, g, b = top[..., 0], top[..., 1], top[..., 2]
    gem = float(((g >= 190) & (g - r >= 60) & (g - b >= 60)).mean())
    coin = float(((r >= 220) & (g >= 170) & (b <= 90)).mean())
    return gem >= RESOURCE_GEM_MIN and coin >= RESOURCE_COIN_MIN


def game_main_screen(path):
    """True on the game's own main screens, any tab: the Battle lobby's menu at full brightness, or the resource bar at
    full brightness. Nothing is ever pressed there by the ladder. Any doubt is False."""
    try:
        from .navigation import lobby_unobstructed
        if lobby_unobstructed(path):
            return True
        from PIL import Image
        with Image.open(path) as opened:
            return resource_bar_bright(opened.convert('RGB'))
    except Exception:
        return False


# Right before a press, one more capture is checked by pixels only (no OCR, so no delay): the press is sent only when
# the screen is still the one that was read. Word-based and unknown screens must look the same as the read frame.
FRESH_MAX_DIFF = 12.0               # mean absolute grey difference on a 108x192 thumbnail (0-255)
PIXEL_SUB_KINDS = ('celebration', 'reveal', 'chest', 'chest_reveal', 'road', 'event', 'result', 'tooltip')


def frames_match(a, b):
    """Two captures show the same still screen (small differences from glow or particles allowed). Any doubt is False."""
    try:
        import numpy as np
        from PIL import Image
        thumbs = []
        for path in (a, b):
            with Image.open(path) as opened:
                thumbs.append(np.asarray(opened.convert('L').resize((108, 192)), dtype=np.float32))
        return float(np.abs(thumbs[0] - thumbs[1]).mean()) <= FRESH_MAX_DIFF
    except Exception:
        return False


def words_enough(tokens):
    """Enough was read to allow a press: a word of three letters or more, or two readable tokens. A partial read (one
    stray digit or price) still feeds the shop check, but never allows a press."""
    good = [t for t in (tokens or []) if len(t) >= 3 and float(t[2] or 0) >= sk.SPEND_WORD_MIN_SCORE and str(t[1]).strip()]
    return len(good) >= 2 or any(sum(c.isalpha() for c in str(t[1])) >= 3 for t in good)


def _agree(a, b):
    """Two settled frames show the same screen: same kind and sub-kind, and the same target within 16 px."""
    if (a.kind, a.sub_kind) != (b.kind, b.sub_kind):
        return False
    if a.kind == sk.UNKNOWN_OVERLAY:
        return True
    if a.target is None or b.target is None:
        return a.target is b.target
    return abs(a.target[0] - b.target[0]) <= 16 and abs(a.target[1] - b.target[1]) <= 16


class OverlayLadder:
    def __init__(self, nav, phase, *, entry_allowed=False, allow_back=True, ocr=None):
        self.nav = nav; self.phase = phase; self.entry_allowed = entry_allowed
        self.allow_back = allow_back
        self._ocr = ocr
        self.attempts = 0; self.started = None; self.unknown_steps = 0
        self.last_kind = None; self.acted = False; self.finished = False
        self.version = None
        self.read = False             # at least one frame was read with OCR (without OCR the ladder never acts)
        self.ocr_failed = False       # the reader failed to start

    # -- helpers --
    def ocr(self):
        if self._ocr is None and not self.ocr_failed:
            getter = getattr(self.nav, '_get_ocr_reader', None)
            try:
                self._ocr = getter() if callable(getter) else None
            except Exception:
                # The reader could not start: no words can be read, so nothing is pressed (never a raw error stop).
                self.ocr_failed = True
                self._ocr = None
        return self._ocr

    def tokens(self, path):
        reader = self.ocr()
        if reader is None:
            return None
        try:
            import numpy as np
            from PIL import Image
            with Image.open(path) as opened:
                found, _ = reader(np.asarray(opened.convert('RGB')), use_cls=False)
        except Exception:
            return None
        # An empty or faint read is no read: without words there is no spend guard, so nothing may be pressed.
        found = list(found or [])
        if not any(len(t) >= 3 and float(t[2] or 0) >= sk.SPEND_WORD_MIN_SCORE and str(t[1]).strip() for t in found):
            return None
        return found

    def classify(self, path, tokens):
        def lobby(frame):
            try:
                self.nav.check_lobby(frame)
                return True
            except ValueError:
                if self.nav.stop():
                    raise
                return False
        kind = sk.classify(path, getattr(self.nav, 'mode', None), lobby=lobby, tokens=tokens, nav=self.nav,
                           entry_allowed=self.entry_allowed)
        if self.nav.stop():
            raise ValueError('Stop now requested')
        return kind

    def elapsed(self):
        return 0. if self.started is None else round(time.monotonic() - self.started, 1)

    def emit(self, kind, action, outcome, **extra):
        if self.version is None:
            self.version = _app_version() or ''
        fields = dict(screen_kind=kind.kind if kind else None, sub_kind=kind.sub_kind if kind else None,
                      action_taken=action, outcome=outcome, attempt=self.attempts, elapsed_s=self.elapsed(),
                      mode=getattr(self.nav, 'mode', None), app_version=self.version or None,
                      platform=_platform(self.nav), phase=self.phase)
        fields.update(extra)
        hook = getattr(self.nav, 'on_screen', None)
        if callable(hook):
            try:
                hook(**fields)
            except Exception:
                pass

    def save_diagnostic(self, path, kind, tokens, reason):
        """The full frame and what was seen, beside the session's other captures (kept by the app's cleanup)."""
        try:
            folder = Path(self.nav.folder)
            if path is not None and Path(path).is_file():
                shutil.copyfile(path, folder / (DIAGNOSTIC_NAME + '.png'))
            words = []
            for box, text, score in (tokens or [])[:60]:
                x, y = sk._centre(box)
                words.append([round(x), round(y), str(text), round(float(score), 3)])
            note = dict(kind=kind.kind if kind else None, sub_kind=kind.sub_kind if kind else None, reason=reason,
                        phase=self.phase, attempts=self.attempts, seconds=self.elapsed(),
                        mode=getattr(self.nav, 'mode', None), words=words, at=time.time())
            (folder / (DIAGNOSTIC_NAME + '.json')).write_text(json.dumps(note), encoding='utf-8')
        except Exception:
            pass

    def stop(self, path, kind, tokens, message, reason):
        self.finished = True
        self.save_diagnostic(path, kind, tokens, reason)
        self.emit(kind, 'none', 'stopped', stop_reason=reason)
        raise OverlayStopError(message, kind=kind.kind if kind else sk.UNKNOWN_OVERLAY, attempts=self.attempts,
                               reason=reason)

    def spent(self):
        return self.attempts >= LADDER_ATTEMPTS or (self.started is not None and time.monotonic() - self.started >= LADDER_SECONDS)

    def give_up(self, path=None):
        """Called by the owner when its own wait runs out while the ladder has been working: stop with the frame.
        When the ladder never pressed anything (frames it could not read, blank or system screens, no safe point), the
        frame is still saved and reported, and None is returned: the owner keeps its own message."""
        if self.finished:
            return None
        tokens = self.tokens(path) if path is not None else None
        kind = self.classify(path, tokens) if path is not None else self.last_kind
        if kind is not None and kind.kind == sk.SPEND_DANGER and not (path is not None and self._main_screen(path)):
            self.stop(path, kind, tokens, SPEND_MESSAGE, 'spend:' + str(kind.sub_kind))
        if not self.acted:
            self.finished = True
            self.save_diagnostic(path, kind, tokens, 'no_safe_step')
            self.emit(kind, 'none', 'stopped', stop_reason='no_safe_step')
            return None
        self.stop(path, kind, tokens, unknown_message(self.attempts), 'attempts')

    def cleared(self):
        """The owner verified the lobby after this ladder acted: report the recovery."""
        if self.attempts and not self.finished:
            self.finished = True
            self.emit(sk.ScreenKind(sk.LOBBY_READY, 'lobby'), 'none', 'cleared')

    def still_there(self, checked, kind, name):
        """One more capture right before a press, checked by pixels only (fast): not the lobby or another main screen,
        not a battle, not blank, and still the same screen as the read frame (the same pixel kind for a recognised
        screen; the same picture for a word-based or unknown one). False sends nothing."""
        fresh = self.nav.capture(name + '-press')
        if self._main_screen(fresh) or self._battle(fresh) or self._dark(fresh):
            return False
        now = self.classify(fresh, None)
        if now.kind == sk.LOBBY_READY:
            return False
        if kind.sub_kind in PIXEL_SUB_KINDS:
            return _agree(kind, now)
        return frames_match(checked, fresh)

    def _tap(self, point):
        self.nav.tap(str(int(point[0])), str(int(point[1])))

    def _back(self):
        self.nav.device.call('shell', 'input', 'keyevent', '4')

    def _sleep(self, seconds):
        sleeper = getattr(self.nav, '_sleep_interruptible', None)
        if callable(sleeper):
            sleeper(seconds)
        else:
            time.sleep(seconds)

    def _battle(self, path):
        try:
            from .attachment_watch import battle_hud
            return bool(battle_hud(path))
        except Exception:
            return False

    def _main_screen(self, path):
        return game_main_screen(path)

    # -- one step --
    def step(self, path, name='overlay-check'):
        """One bounded step on a frame the owner did not recognise. Returns 'lobby', 'acted', 'waited',
        'main_screen' or 'spent' (no step left: the owner stops, through give_up() unless it has a better message).
        Raises OverlayStopError on a spend screen."""
        if self.nav.stop():
            raise ValueError('Stop now requested')
        if self.started is None:
            self.started = time.monotonic()
        tokens_a = self.tokens(path)
        kind_a = self.classify(path, tokens_a)
        # The game's own main screen (its menu bar at full brightness: another tab or mode, a paid event button) is
        # never an overlay: nothing is pressed on it and its owner keeps its own stop (no shop stop either).
        if kind_a.kind == sk.SPEND_DANGER and not self._main_screen(path):
            self.attempts += 1
            self.stop(path, kind_a, tokens_a, SPEND_MESSAGE, 'spend:' + str(kind_a.sub_kind))
        if self.spent():
            return 'spent'            # the owner ends its wait and calls give_up() after its own messages
        self.attempts += 1
        self._sleep(SETTLE_SECONDS)
        second = self.nav.capture(name)
        tokens_b = self.tokens(second)
        kind_b = self.classify(second, tokens_b)
        if tokens_a is not None and tokens_b is not None:
            self.read = True
        outcome = 'seen' if self.last_kind is None else (
            'same' if (self.last_kind.kind, self.last_kind.sub_kind) == (kind_b.kind, kind_b.sub_kind) else 'changed')
        self.last_kind = kind_b
        if kind_b.kind == sk.LOBBY_READY:
            self.emit(kind_b, 'none', 'cleared' if self.acted else outcome)
            if self.acted:
                self.finished = True
            return 'lobby'
        if self._main_screen(second):
            # Checked before any tap: loose matches (a white shape in the challenge badge area, a price-like number on a
            # button) are common on the main screens, and nothing is ever pressed there.
            self.emit(kind_b, 'none', outcome, evidence='main_screen')
            return 'main_screen'
        if kind_b.kind == sk.SPEND_DANGER:
            self.stop(second, kind_b, tokens_b, SPEND_MESSAGE, 'spend:' + str(kind_b.sub_kind))
        if not _agree(kind_a, kind_b):
            self.emit(kind_b, 'wait', 'changed')
            return 'waited'
        if self._battle(second):
            self.emit(kind_b, 'wait', outcome, evidence='battle')
            return 'waited'
        if tokens_a is None or tokens_b is None or not words_enough(tokens_b):
            # No OCR words (or only a stray digit), so no real spend guard: nothing is pressed.
            self.emit(kind_b, 'wait', outcome, evidence='no_ocr')
            return 'waited'
        if kind_b.sub_kind == 'system':
            # Loading, connection or update screens: the game is busy; waiting is the only safe step.
            self.emit(kind_b, 'wait', outcome, evidence='system')
            return 'waited'
        if self._dark(second):
            # A blank, loading or transition frame: nothing to dismiss.
            self.emit(kind_b, 'wait', outcome, evidence='dark')
            return 'waited'
        if kind_b.kind in (sk.KNOWN_REWARD_CLAIM, sk.KNOWN_DISMISS) and kind_b.target is not None:
            action = 'tap_center' if kind_b.target in (sk.CENTRE, (540, 960)) else 'tap_button'
            if not self.still_there(second, kind_b, name):
                self.emit(kind_b, 'wait', 'changed')
                return 'waited'
            self._tap(kind_b.target)
            self.acted = True
            self.emit(kind_b, action, outcome)
            self._sleep(AFTER_TAP_SECONDS)
            return 'acted'
        self.unknown_steps += 1
        point = sk.neutral_point(self._image(second), tokens_b) if tokens_b is not None else None
        back = self.allow_back and back_key_available(self.nav)
        prefer_back = self.unknown_steps % 2 == 0
        if (prefer_back or point is None) and back:
            # The screen must still be the same unknown one right before the key (never Back on the lobby).
            third = self.nav.capture(name + '-back')
            tokens_c = self.tokens(third)
            kind_c = self.classify(third, tokens_c)
            if kind_c.kind == sk.SPEND_DANGER and not self._main_screen(third):
                self.stop(third, kind_c, tokens_c, SPEND_MESSAGE, 'spend:' + str(kind_c.sub_kind))
            if (not words_enough(tokens_c) or kind_c.kind != sk.UNKNOWN_OVERLAY or kind_c.sub_kind != kind_b.sub_kind
                    or self._main_screen(third) or self._battle(third) or self._dark(third)):
                self.emit(kind_c, 'wait', 'changed')
                return 'waited'
            if not self.still_there(third, kind_c, name):
                self.emit(kind_c, 'wait', 'changed')
                return 'waited'
            self._back()
            self.acted = True
            self.emit(kind_b, 'back_key', outcome)
            self._sleep(AFTER_TAP_SECONDS)
            return 'acted'
        if point is not None:
            if not self.still_there(second, kind_b, name):
                self.emit(kind_b, 'wait', 'changed')
                return 'waited'
            self._tap(point)
            self.acted = True
            self.emit(kind_b, 'tap_neutral', outcome)
            self._sleep(AFTER_TAP_SECONDS)
            return 'acted'
        self.emit(kind_b, 'wait', outcome, evidence='no_safe_point')
        return 'waited'

    def _dark(self, path):
        return blank_frame(self._image(path))

    def _image(self, path):
        try:
            from PIL import Image
            with Image.open(path) as opened:
                image = opened.convert('RGB')
            return image if image.size == sk.FRAME_SIZE else None
        except Exception:
            return None

    def run(self, path, name='overlay-check'):
        """Steps until the lobby shows or the ladder stops. Returns 'lobby' or 'main_screen'."""
        current = path
        while True:
            result = self.step(current, name=name)
            if result in ('lobby', 'main_screen'):
                return result
            if result == 'spent':
                self.give_up(current)
                return 'spent'
            current = self.nav.capture(name)
