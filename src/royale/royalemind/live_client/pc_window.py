"""Direct Windows PC target for Official Clash Royale (Google Play Games on PC).

Discovers the official Clash Royale window on Windows without MuMu or ADB,
auto-detects the centered 9:16 game viewport inside pillarboxed/windowed
surfaces, and provides drop-in PCGameWindow and PCDevice adapters compatible
with WindowCapture, MouseController, Navigator, and memory_play.Run.
"""
from __future__ import annotations

import argparse
import ctypes
from dataclasses import dataclass
import json
import os
from pathlib import Path
import time

if os.name == 'nt':
    from ctypes import wintypes

import numpy as np

from .device import PACKAGE
from .mouse_input import (
    ASPECT_TOLERANCE,
    EXPECTED_ASPECT,
    HAND_X,
    HAND_Y,
    LOGICAL_HEIGHT,
    LOGICAL_WIDTH,
    MIN_VIEWPORT_HEIGHT,
    MIN_VIEWPORT_WIDTH,
    Win32MouseDriver,
    WindowRect,
)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

# Processes that must never be mistaken for the live Clash Royale PC game window.
EXCLUDED_PROCESSES = frozenset({
    'royalemind.exe',
    'royalemind-backend.exe',
    'chrome.exe',
    'msedge.exe',
    'firefox.exe',
    'brave.exe',
    'opera.exe',
    'vivaldi.exe',
    'code.exe',
    'cursor.exe',
    't3.exe',
    't3-code.exe',
    'discord.exe',
    'slack.exe',
    'explorer.exe',
    'windowsterminal.exe',
    'powershell.exe',
    'pwsh.exe',
    'cmd.exe',
    'conhost.exe',
    'python.exe',
    'pythonw.exe',
    'notepad.exe',
    'obs64.exe',
    'mumunxdevice.exe',
    'mumunxmain.exe',
    'mumuplayer.exe',
})

# Official Google Play Games on PC process names hosting the Clash Royale window.
PLAY_GAMES_PROCESSES = frozenset({
    'crosvm.exe',
    'service.exe',
    'client.exe',
})

PLAY_GAMES_PATH_MARKERS = (
    'google\\play games',
    'google/play games',
)


@dataclass(frozen=True)
class PCWindowCandidate:
    hwnd: int
    pid: int
    title: str
    class_name: str
    process_name: str
    process_path: str
    minimized: bool
    visible: bool
    client_rect: WindowRect | None = None


@dataclass(frozen=True)
class PCWindowMatch:
    main_wnd: int
    render_wnd: int
    pid: int
    title: str
    class_name: str
    process_name: str
    process_path: str
    minimized: bool
    is_play_games: bool

    def as_dict(self) -> dict:
        return dict(
            main_wnd=f'0x{self.main_wnd:08X}',
            render_wnd=f'0x{self.render_wnd:08X}',
            pid=self.pid,
            title=self.title,
            class_name=self.class_name,
            process_name=self.process_name,
            is_play_games=self.is_play_games,
            minimized=self.minimized,
        )


def _title_matches_clash_royale(title: str, preferred_title: str | None = None) -> int:
    """Return title match strength (0 = no match, higher = stronger match)."""
    clean = (title or '').strip()
    if not clean:
        return 0
    low = clean.lower()
    if 'royalemind' in low or 'royalmind' in low:
        return 0
    if preferred_title:
        pref = preferred_title.strip().lower()
        if pref and low == pref:
            return 100
        if pref and pref in low:
            return 80
    if low == 'clash royale':
        return 95
    if low.startswith('clash royale -') or low.startswith('clash royale ('):
        return 85
    if 'clash royale' in low:
        return 60
    return 0


def _is_play_games_candidate(candidate: PCWindowCandidate) -> bool:
    proc = (candidate.process_name or '').strip().lower()
    path = (candidate.process_path or '').strip().lower()
    if proc == 'crosvm.exe':
        return True
    if any(marker in path for marker in PLAY_GAMES_PATH_MARKERS):
        return True
    return False


def _is_excluded_candidate(candidate: PCWindowCandidate, *, allow_mumu: bool = False) -> bool:
    proc = (candidate.process_name or '').strip().lower()
    if not allow_mumu and proc in EXCLUDED_PROCESSES:
        return True
    if allow_mumu and proc in EXCLUDED_PROCESSES and not proc.startswith('mumu'):
        return True
    if candidate.pid and candidate.pid == os.getpid():
        return True
    return False


def centered_portrait_rect(client_rect: WindowRect) -> WindowRect:
    """Compute the largest centered 9:16 WindowRect inside client_rect."""
    if client_rect.width <= 0 or client_rect.height <= 0:
        raise ValueError('Game window client area is empty or hidden.')
    if abs(client_rect.aspect - EXPECTED_ASPECT) <= ASPECT_TOLERANCE:
        return client_rect
    if client_rect.aspect > EXPECTED_ASPECT:
        game_h = client_rect.height
        game_w = int(round(game_h * EXPECTED_ASPECT))
        game_w = min(game_w, client_rect.width)
        left = client_rect.left + (client_rect.width - game_w) // 2
        return WindowRect(left=left, top=client_rect.top, width=game_w, height=game_h)
    game_w = client_rect.width
    game_h = int(round(game_w / EXPECTED_ASPECT))
    game_h = min(game_h, client_rect.height)
    top = client_rect.top + (client_rect.height - game_h) // 2
    return WindowRect(left=client_rect.left, top=top, width=game_w, height=game_h)


def detect_game_viewport(
    client_rect: WindowRect,
    raw_rgb: np.ndarray | None = None,
    *,
    dark_threshold: int = 16,
    active_fraction: float = 0.05,
) -> WindowRect:
    """Find the exact 9:16 Clash Royale viewport inside a PC window's client rect.

    - Native 9:16 portrait windows return client_rect directly.
    - Pillarboxed/letterboxed windows (e.g. Google Play Games on PC running 9:16
      inside a 16:9 fullscreen or resizable window, optionally with a thin top
      title bar) inspect the middle 60% band of raw_rgb to locate the exact
      non-black 9:16 playfield, falling back cleanly to centered 9:16 when the
      frame is unavailable or momentarily black (loading transition).
    """
    if client_rect.width < MIN_VIEWPORT_WIDTH or client_rect.height < MIN_VIEWPORT_HEIGHT:
        raise ValueError(
            f'Clash Royale PC window is too small or hidden ({client_rect.width}x{client_rect.height}); '
            'restore or enlarge the window.'
        )
    if abs(client_rect.aspect - EXPECTED_ASPECT) <= ASPECT_TOLERANCE:
        return client_rect

    if isinstance(raw_rgb, np.ndarray) and raw_rgb.ndim == 3 and raw_rgb.shape[2] == 3:
        h, w = raw_rgb.shape[:2]
        if w == client_rect.width and h == client_rect.height and int(raw_rgb.max()) > dark_threshold:
            # Try pure-black pillarboxes first, then dark charcoal (#121212-#1C1C1C) used by Google Play Games PC.
            thresholds = (dark_threshold,) if dark_threshold >= 28 else (dark_threshold, 28)
            for thresh in thresholds:
                # Inspect the middle 60% vertically so a top title bar or bottom hint bar
                # never contaminates left/right pillarbox edge detection.
                band_y0 = int(h * 0.20)
                band_y1 = max(band_y0 + 1, int(h * 0.80))
                mid_band = raw_rgb[band_y0:band_y1]
                col_active = (mid_band.max(axis=2) > thresh).mean(axis=0) > active_fraction
                xs = np.flatnonzero(col_active)
                if xs.size < MIN_VIEWPORT_WIDTH:
                    continue
                x0 = int(xs[0])
                x1 = int(xs[-1]) + 1
                gw = x1 - x0
                # If left/right pillarbox margins exist, detect any top/bottom full-width chrome
                # (like a custom window title bar) where the side margins are NOT dark.
                chrome_y0 = 0
                chrome_y1 = h
                if x0 >= 8 or (w - x1) >= 8:
                    left_m = raw_rgb[:, :x0] if x0 >= 8 else None
                    right_m = raw_rgb[:, x1:] if (w - x1) >= 8 else None
                    dark_rows = np.ones(h, dtype=bool)
                    if left_m is not None:
                        dark_rows &= (left_m.max(axis=2) <= thresh).mean(axis=1) >= 0.85
                    if right_m is not None:
                        dark_rows &= (right_m.max(axis=2) <= thresh).mean(axis=1) >= 0.85
                    p_ys = np.flatnonzero(dark_rows)
                    if p_ys.size >= MIN_VIEWPORT_HEIGHT:
                        chrome_y0 = int(p_ys[0])
                        chrome_y1 = int(p_ys[-1]) + 1
                # Now inspect vertical active content bounds inside [chrome_y0:chrome_y1, x0:x1].
                col_slice = raw_rgb[chrome_y0:chrome_y1, x0:x1]
                row_active = (col_slice.max(axis=2) > thresh).mean(axis=1) > active_fraction
                ys = np.flatnonzero(row_active)
                if ys.size >= MIN_VIEWPORT_HEIGHT:
                    y0 = chrome_y0 + int(ys[0])
                    y1 = chrome_y0 + int(ys[-1]) + 1
                    gh = y1 - y0
                    detected_aspect = gw / gh if gh > 0 else 0.0
                    if abs(detected_aspect - EXPECTED_ASPECT) <= ASPECT_TOLERANCE + 0.01:
                        return WindowRect(
                            left=client_rect.left + x0,
                            top=client_rect.top + y0,
                            width=gw,
                            height=gh,
                        )
                    # Handle a thin non-black custom title bar above a bottom-aligned 9:16 game.
                    expected_h = int(round(gw / EXPECTED_ASPECT))
                    top_chrome = h - expected_h
                    if 0 < top_chrome <= max(96, int(h * 0.12)) and expected_h >= MIN_VIEWPORT_HEIGHT:
                        bottom_slice = raw_rgb[top_chrome:h, x0:x1]
                        if float((bottom_slice.max(axis=2) > thresh).mean()) > 0.10:
                            return WindowRect(
                                left=client_rect.left + x0,
                                top=client_rect.top + top_chrome,
                                width=gw,
                                height=expected_h,
                            )

    return centered_portrait_rect(client_rect)


class Win32PCDriver(Win32MouseDriver):
    """Win32MouseDriver extended with safe window enumeration and process lookup."""

    def __init__(self):
        super().__init__()
        self.kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        self._configure_pc_prototypes()

    def _configure_pc_prototypes(self):
        u = self.user32
        k = self.kernel32
        self._enum_proc_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        u.EnumWindows.argtypes = [self._enum_proc_type, wintypes.LPARAM]
        u.EnumWindows.restype = wintypes.BOOL
        u.EnumChildWindows.argtypes = [wintypes.HWND, self._enum_proc_type, wintypes.LPARAM]
        u.EnumChildWindows.restype = wintypes.BOOL
        u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        u.GetWindowTextLengthW.restype = ctypes.c_int
        u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetWindowTextW.restype = ctypes.c_int
        u.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        u.GetClassNameW.restype = ctypes.c_int

        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k.OpenProcess.restype = wintypes.HANDLE
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        k.CloseHandle.restype = wintypes.BOOL
        k.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        k.QueryFullProcessImageNameW.restype = wintypes.BOOL

    def window_text(self, hwnd: int) -> str:
        length = int(self.user32.GetWindowTextLengthW(wintypes.HWND(hwnd)))
        if length <= 0:
            return ''
        buf = ctypes.create_unicode_buffer(length + 1)
        self.user32.GetWindowTextW(wintypes.HWND(hwnd), buf, length + 1)
        return buf.value

    def class_name(self, hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        self.user32.GetClassNameW(wintypes.HWND(hwnd), buf, 256)
        return buf.value

    def process_path(self, pid: int) -> str:
        if not pid:
            return ''
        handle = self.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return ''
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(1024)
            if self.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return buf.value
            return ''
        finally:
            self.kernel32.CloseHandle(handle)

    def enum_windows(self) -> list[PCWindowCandidate]:
        candidates: list[PCWindowCandidate] = []

        def callback(hwnd, _lparam):
            ihwnd = int(hwnd)
            visible = self.is_visible(ihwnd)
            minimized = self.is_minimized(ihwnd)
            if not visible and not minimized:
                return True
            title = self.window_text(ihwnd)
            if not title:
                return True
            pid = self.window_pid(ihwnd)
            proc_path = self.process_path(pid)
            proc_name = Path(proc_path).name if proc_path else ''
            cls = self.class_name(ihwnd)
            rect = None
            if not minimized:
                try:
                    rect = self.client_screen_rect(ihwnd)
                except Exception:
                    rect = None
            candidates.append(
                PCWindowCandidate(
                    hwnd=ihwnd,
                    pid=pid,
                    title=title,
                    class_name=cls,
                    process_name=proc_name,
                    process_path=proc_path,
                    minimized=minimized,
                    visible=visible,
                    client_rect=rect,
                )
            )
            return True

        self.user32.EnumWindows(self._enum_proc_type(callback), 0)
        return candidates

    def enum_child_windows(self, parent_hwnd: int) -> list[int]:
        children: list[int] = []

        def callback(hwnd, _lparam):
            children.append(int(hwnd))
            return True

        self.user32.EnumChildWindows(wintypes.HWND(parent_hwnd), self._enum_proc_type(callback), 0)
        return children


def _choose_render_child(driver, main_wnd: int, main_rect: WindowRect | None) -> int:
    """Pick a dedicated render child HWND if one fills the game surface, else main_wnd."""
    if main_rect is None or not hasattr(driver, 'enum_child_windows'):
        return main_wnd
    best_hwnd = main_wnd
    best_score = -1
    for child in driver.enum_child_windows(main_wnd):
        if not driver.is_visible(child):
            continue
        try:
            crect = driver.client_screen_rect(child)
        except Exception:
            continue
        if crect.width < MIN_VIEWPORT_WIDTH or crect.height < MIN_VIEWPORT_HEIGHT:
            continue
        # Prefer a child whose client rect is already exact 9:16 portrait, or covers >=85% of main_rect.
        exact_portrait = abs(crect.aspect - EXPECTED_ASPECT) <= ASPECT_TOLERANCE
        area_ratio = (crect.width * crect.height) / max(1, main_rect.width * main_rect.height)
        if exact_portrait and crect.height >= int(main_rect.height * 0.70):
            score = 1000 + crect.width * crect.height
        elif area_ratio >= 0.85:
            score = int(area_ratio * 500)
        else:
            continue
        if score > best_score:
            best_score = score
            best_hwnd = child
    return best_hwnd


def find_clash_royale_window(
    driver=None,
    *,
    preferred_title: str | None = None,
    include_minimized: bool = True,
) -> PCWindowMatch | None:
    """Locate the live Official Clash Royale PC window on Windows."""
    drv = driver if driver is not None else Win32PCDriver()
    ranked: list[tuple[tuple[int, int, int, int], PCWindowCandidate]] = []
    for cand in drv.enum_windows():
        if not include_minimized and cand.minimized:
            continue
        if _is_excluded_candidate(cand):
            continue
        title_score = _title_matches_clash_royale(cand.title, preferred_title=preferred_title)
        if title_score <= 0:
            continue
        play_games = _is_play_games_candidate(cand)
        if not cand.minimized and cand.client_rect is not None:
            if cand.client_rect.width < MIN_VIEWPORT_WIDTH or cand.client_rect.height < MIN_VIEWPORT_HEIGHT:
                continue
        area = (cand.client_rect.width * cand.client_rect.height) if cand.client_rect else 0
        key = (
            1 if play_games else 0,
            0 if cand.minimized else 1,
            title_score,
            area,
        )
        ranked.append((key, cand))
    if not ranked:
        return None
    ranked.sort(key=lambda item: item[0], reverse=True)
    _, best = ranked[0]
    render_wnd = best.hwnd if best.minimized else _choose_render_child(drv, best.hwnd, best.client_rect)
    return PCWindowMatch(
        main_wnd=best.hwnd,
        render_wnd=render_wnd,
        pid=best.pid,
        title=best.title,
        class_name=best.class_name,
        process_name=best.process_name,
        process_path=best.process_path,
        minimized=best.minimized,
        is_play_games=_is_play_games_candidate(best),
    )


class PCGameWindow:
    """Drop-in MuMuWindow replacement bound directly to the Clash Royale PC window."""

    def __init__(self, driver=None, *, preferred_title: str | None = None, finder=None):
        self.driver = driver if driver is not None else Win32PCDriver()
        self.preferred_title = preferred_title
        self._finder = finder or find_clash_royale_window
        self.main_wnd = 0
        self.render_wnd = 0
        self.pid = 0
        self.render_pid = 0
        self.title = ''
        self.process_name = ''
        self.is_play_games = False
        # Cached inner 9:16 offset relative to client_rect: (client_w, client_h) -> (dx, dy, gw, gh)
        self._calibrated_key: tuple[int, int] | None = None
        self._calibrated_offset: tuple[int, int, int, int] | None = None

    def refresh(self) -> PCWindowMatch:
        match = self._finder(self.driver, preferred_title=self.preferred_title, include_minimized=True)
        if match is None:
            raise ValueError(
                'Clash Royale PC window was not found. Open Clash Royale on your PC (Google Play Games) and keep it visible.'
            )
        if match.minimized:
            raise ValueError(
                'Clash Royale PC window is minimized. Restore it on screen so RoyaleMind can read and control it.'
            )
        self.main_wnd = match.main_wnd
        self.render_wnd = match.render_wnd
        self.pid = match.pid
        # Google Play Games can host a crosvm.exe render child inside a Service.exe top-level window.
        self.render_pid = (self.driver.window_pid(self.render_wnd) if self.render_wnd else 0) or match.pid
        self.title = match.title
        self.process_name = match.process_name
        self.is_play_games = match.is_play_games
        return match

    def _ensure_handles(self) -> None:
        if not self.main_wnd or not self.render_wnd or not self.driver.is_window(self.render_wnd):
            self.refresh()
        if not self.driver.is_window(self.main_wnd) or not self.driver.is_window(self.render_wnd):
            raise ValueError('Clash Royale PC window handle is no longer valid; no mouse input sent.')
        if self.pid:
            main_pid = self.driver.window_pid(self.main_wnd)
            render_pid = self.driver.window_pid(self.render_wnd)
            expected_render_pid = self.render_pid or self.pid
            if main_pid != self.pid or render_pid != expected_render_pid:
                raise ValueError(
                    'Clash Royale PC window process identity changed; refusing to send mouse input to another window.'
                )

    def client_rect(self) -> WindowRect:
        self._ensure_handles()
        if self.driver.is_minimized(self.main_wnd) or not self.driver.is_visible(self.main_wnd) or not self.driver.is_visible(self.render_wnd):
            raise ValueError(
                'Clash Royale PC window is minimized or hidden. Keep Clash Royale visible on screen.'
            )
        return self.driver.client_screen_rect(self.render_wnd)

    def calibrate(self, raw_rgb: np.ndarray | None = None) -> WindowRect:
        """Compute and cache the inner 9:16 game viewport for the current client size."""
        crect = self.client_rect()
        grect = detect_game_viewport(crect, raw_rgb=raw_rgb)
        grect.validate()
        self._calibrated_key = (crect.width, crect.height)
        self._calibrated_offset = (
            grect.left - crect.left,
            grect.top - crect.top,
            grect.width,
            grect.height,
        )
        return grect

    def needs_calibration(self, crect: WindowRect) -> bool:
        if abs(crect.aspect - EXPECTED_ASPECT) <= ASPECT_TOLERANCE:
            return False
        return self._calibrated_key != (crect.width, crect.height) or self._calibrated_offset is None

    def game_rect(self, crect: WindowRect | None = None) -> WindowRect:
        rect = crect if crect is not None else self.client_rect()
        if abs(rect.aspect - EXPECTED_ASPECT) <= ASPECT_TOLERANCE:
            rect.validate()
            return rect
        if self._calibrated_key == (rect.width, rect.height) and self._calibrated_offset is not None:
            dx, dy, gw, gh = self._calibrated_offset
            grect = WindowRect(left=rect.left + dx, top=rect.top + dy, width=gw, height=gh)
            grect.validate()
            return grect
        grect = centered_portrait_rect(rect)
        grect.validate()
        return grect

    def _point_belongs_to_window(self, sx: int, sy: int) -> bool:
        hit = self.driver.window_at_point(sx, sy)
        if not hit:
            return False
        if hit == self.render_wnd or hit == self.main_wnd:
            return True
        if self.driver.is_child_or_same(self.main_wnd, hit):
            return True
        hit_pid = self.driver.window_pid(hit)
        if hit_pid and hit_pid in (self.pid, self.render_pid):
            return True
        return False

    def verify(self, logical_point: tuple[int, int] | None = None) -> tuple[WindowRect, tuple[int, int] | None]:
        crect = self.client_rect()
        grect = self.game_rect(crect)
        if logical_point is None:
            cx, cy = grect.map_logical(LOGICAL_WIDTH // 2, LOGICAL_HEIGHT // 2)
            if not self._point_belongs_to_window(cx, cy):
                raise ValueError(
                    'Clash Royale PC window is covered by another window. Bring Clash Royale into view for mouse control.'
                )
            return grect, None
        sx, sy = grect.map_logical(*logical_point)
        if not self._point_belongs_to_window(sx, sy):
            raise ValueError(
                'Clash Royale target point is covered by another window; refusing to click another app.'
            )
        return grect, (sx, sy)

    def verify_ready(self) -> dict:
        crect = self.client_rect()
        grect, _ = self.verify()
        for pt in ((540, 960), *((hx, HAND_Y) for hx in HAND_X)):
            self.verify(pt)
        return dict(
            main_wnd=f'0x{self.main_wnd:08X}',
            render_wnd=f'0x{self.render_wnd:08X}',
            pid=self.pid,
            title=self.title,
            process_name=self.process_name,
            is_play_games=self.is_play_games,
            client_rect=crect.as_dict(),
            rect=grect.as_dict(),
        )


class PCDevice:
    """Zero-ADB, zero-MuMu device adapter backed by the Clash Royale PC window."""

    kind = 'pc'

    def __init__(self, *, preferred_title: str | None = None, window: PCGameWindow | None = None, capture_driver=None):
        self.index = -1
        self.name = 'Clash Royale (PC)'
        self.require_adb = False
        self.adb = None
        self.serial = None
        self.window = window if window is not None else PCGameWindow(preferred_title=preferred_title)
        self._capture_driver = capture_driver
        self._window_capture = None
        self.identity = self.window.refresh().as_dict()
        self.name = self.window.title or 'Clash Royale (PC)'

    def _capture_obj(self):
        if self._window_capture is None:
            from .window_capture import WindowCapture
            self._window_capture = WindowCapture(self, window=self.window, capture_driver=self._capture_driver)
        return self._window_capture

    def call(self, *args, binary=False):
        raise RuntimeError('ADB is disabled in Official PC mode; all reads and clicks go directly through Windows.')

    def foreground_activity(self):
        return f'{PACKAGE}/pc.MainActivity' if self.foreground_package() == PACKAGE else None

    def foreground_package(self):
        try:
            self.window.verify()
            return PACKAGE
        except Exception:
            return None

    def verify_calibration(self, require_root=False):
        if require_root:
            raise ValueError('Root memory observer is not available in Official PC mode.')
        crect = self.window.client_rect()
        grect = self.window.game_rect(crect)
        return dict(
            target='pc',
            title=self.window.title,
            process_name=self.window.process_name,
            is_play_games=self.window.is_play_games,
            client_size=f'{crect.width}x{crect.height}',
            viewport_size=f'{grect.width}x{grect.height}',
            size=f'{LOGICAL_WIDTH}x{LOGICAL_HEIGHT}',
            root_verified=False,
            adb_verified=False,
        )

    def capture(self, destination: Path):
        return self._capture_obj().save_png(Path(destination), require_unoccluded=False)


def main():
    parser = argparse.ArgumentParser(description='Read-only Official PC Clash Royale window check (sends no clicks).')
    parser.add_argument('--title', default=None, help='Optional preferred window title')
    parser.add_argument('--save', type=Path, default=None, help='Optional normalized 1080x1920 PNG destination')
    args = parser.parse_args()
    dev = PCDevice(preferred_title=args.title)
    cap = dev._capture_obj()
    frame = cap.grab(normalize=True)
    info = dev.window.verify_ready()
    info['capture_ms'] = round(frame['capture_ms'], 2)
    info['mean_luma'] = round(float(frame['rgb'].mean()), 2)
    if args.save:
        info['saved'] = cap.save_png(args.save)
    print(json.dumps(info, indent=2))


if __name__ == '__main__':
    main()
