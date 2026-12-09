"""Direct Windows capture of MuMu's render viewport without ADB screencap.

Uses Win32 PrintWindow (PW_RENDERFULLCONTENT) with BitBlt fallback to capture
MuMu's calibrated 9:16 render_wnd directly into a 1080x1920 RGB image in ~5-20ms,
while reusing MuMuWindow's PID, handle, visibility, and aspect-ratio checks.
"""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import io
import json
import os
from pathlib import Path
import time

if os.name == 'nt':
    from ctypes import wintypes

import numpy as np
from PIL import Image

from .mouse_input import LOGICAL_HEIGHT, LOGICAL_WIDTH, MuMuWindow, WindowRect

PW_CLIENTONLY = 0x00000001
PW_RENDERFULLCONTENT = 0x00000002
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0
BI_RGB = 0


if os.name == 'nt':
    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ('biSize', wintypes.DWORD),
            ('biWidth', wintypes.LONG),
            ('biHeight', wintypes.LONG),
            ('biPlanes', wintypes.WORD),
            ('biBitCount', wintypes.WORD),
            ('biCompression', wintypes.DWORD),
            ('biSizeImage', wintypes.DWORD),
            ('biXPelsPerMeter', wintypes.LONG),
            ('biYPelsPerMeter', wintypes.LONG),
            ('biClrUsed', wintypes.DWORD),
            ('biClrImportant', wintypes.DWORD),
        ]

    class _BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ('bmiHeader', _BITMAPINFOHEADER),
            ('bmiColors', wintypes.DWORD * 3),
        ]


class Win32CaptureDriver:
    """Thin Win32 GDI/PrintWindow wrapper for capturing a client HWND (or sub-rect) to RGB."""

    def __init__(self):
        if os.name != 'nt':
            raise RuntimeError('Windows window capture is supported on Windows only')
        self.user32 = ctypes.WinDLL('user32', use_last_error=True)
        self.gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)
        self._configure_prototypes()
        # Remember HWNDs whose Vulkan/ANGLE surface returns all-black from PrintWindow,
        # so subsequent frames go straight to ~2-5ms screen-DC BitBlt.
        self._screen_blt_hwnds: set[int] = set()

    def _configure_prototypes(self):
        u, g = self.user32, self.gdi32
        u.GetDC.argtypes = [wintypes.HWND]
        u.GetDC.restype = wintypes.HDC
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        u.ReleaseDC.restype = ctypes.c_int
        u.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
        u.PrintWindow.restype = wintypes.BOOL

        g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g.CreateCompatibleDC.restype = wintypes.HDC
        g.DeleteDC.argtypes = [wintypes.HDC]
        g.DeleteDC.restype = wintypes.BOOL
        g.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
        g.CreateCompatibleBitmap.restype = wintypes.HBITMAP
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.SelectObject.restype = wintypes.HGDIOBJ
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteObject.restype = wintypes.BOOL
        g.BitBlt.argtypes = [
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
        ]
        g.BitBlt.restype = wintypes.BOOL
        g.GetDIBits.argtypes = [
            wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
            ctypes.c_void_p, ctypes.POINTER(_BITMAPINFO), wintypes.UINT,
        ]
        g.GetDIBits.restype = ctypes.c_int

    def _grab_screen_blt(self, rect: WindowRect) -> np.ndarray | None:
        width, height = rect.width, rect.height
        screen_dc = self.user32.GetDC(None)
        if not screen_dc:
            return None
        mem_dc = None
        bmp = None
        old_obj = None
        try:
            mem_dc = self.gdi32.CreateCompatibleDC(screen_dc)
            if not mem_dc:
                return None
            bmp = self.gdi32.CreateCompatibleBitmap(screen_dc, width, height)
            if not bmp:
                return None
            old_obj = self.gdi32.SelectObject(mem_dc, bmp)
            if not self.gdi32.BitBlt(mem_dc, 0, 0, width, height, screen_dc, rect.left, rect.top, SRCCOPY):
                return None
            return self._extract_rgb(mem_dc, bmp, width, height)
        finally:
            if mem_dc and old_obj:
                self.gdi32.SelectObject(mem_dc, old_obj)
            if bmp:
                self.gdi32.DeleteObject(bmp)
            if mem_dc:
                self.gdi32.DeleteDC(mem_dc)
            self.user32.ReleaseDC(None, screen_dc)

    def grab_rgb(
        self,
        hwnd: int,
        rect: WindowRect,
        *,
        crop_rect: WindowRect | None = None,
        prefer_screen_blt: bool = False,
        screen_fallback: bool = True,
    ) -> np.ndarray:
        """Capture hwnd client area (or crop_rect sub-region) into a contiguous uint8 RGB array.

        screen_fallback=False never reads the screen (cursor-free input, where MuMu may sit behind another app whose
        pixels the screen would show): the window's own pixels or an error."""
        target = crop_rect if crop_rect is not None else rect
        width, height = rect.width, rect.height
        if width <= 0 or height <= 0 or target.width <= 0 or target.height <= 0:
            raise ValueError('Invalid capture dimensions')

        if screen_fallback and (prefer_screen_blt or hwnd in self._screen_blt_hwnds):
            arr = self._grab_screen_blt(target)
            if arr is not None and int(arr.max()) > 0:
                return arr

        src_dc = None
        mem_dc = None
        bmp = None
        old_obj = None
        try:
            src_dc = self.user32.GetDC(wintypes.HWND(hwnd))
            if not src_dc:
                raise RuntimeError('GetDC failed for game render window')
            mem_dc = self.gdi32.CreateCompatibleDC(src_dc)
            if not mem_dc:
                raise RuntimeError('CreateCompatibleDC failed')
            bmp = self.gdi32.CreateCompatibleBitmap(src_dc, width, height)
            if not bmp:
                raise RuntimeError('CreateCompatibleBitmap failed')
            old_obj = self.gdi32.SelectObject(mem_dc, bmp)

            # PW_CLIENTONLY | PW_RENDERFULLCONTENT captures DWM/GPU-accelerated child surfaces.
            ok = bool(self.user32.PrintWindow(wintypes.HWND(hwnd), mem_dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT))
            arr = self._extract_rgb(mem_dc, bmp, width, height) if ok else None

            if arr is not None and crop_rect is not None:
                dx = max(0, crop_rect.left - rect.left)
                dy = max(0, crop_rect.top - rect.top)
                arr = np.ascontiguousarray(arr[dy:dy + crop_rect.height, dx:dx + crop_rect.width])

            # Fallback to BitBlt from screen DC if PrintWindow failed or returned an all-black frame.
            if screen_fallback and (arr is None or int(arr.max()) == 0):
                blt = self._grab_screen_blt(target)
                if blt is not None:
                    arr = blt
                    if int(blt.max()) > 0:
                        self._screen_blt_hwnds.add(hwnd)
            if arr is None:
                raise RuntimeError('Windows window capture returned no pixels')
            return arr
        finally:
            if mem_dc and old_obj:
                self.gdi32.SelectObject(mem_dc, old_obj)
            if bmp:
                self.gdi32.DeleteObject(bmp)
            if mem_dc:
                self.gdi32.DeleteDC(mem_dc)
            if src_dc:
                self.user32.ReleaseDC(wintypes.HWND(hwnd), src_dc)

    def _extract_rgb(self, hdc, bmp, width: int, height: int) -> np.ndarray:
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB
        buf = (ctypes.c_ubyte * (width * height * 4))()
        lines = int(self.gdi32.GetDIBits(hdc, bmp, 0, height, buf, ctypes.byref(bmi), DIB_RGB_COLORS))
        if lines != height:
            raise RuntimeError(f'GetDIBits returned {lines} of {height} scanlines')
        bgra = np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 4))
        return np.ascontiguousarray(bgra[:, :, 2::-1])


def normalize_frame(rgb: np.ndarray) -> np.ndarray:
    """Resize a captured 9:16 RGB frame to exact (1920, 1080, 3) uint8."""
    if not isinstance(rgb, np.ndarray) or rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError('Captured frame must be an HxWx3 RGB array')
    h, w = rgb.shape[:2]
    WindowRect(0, 0, w, h).validate()
    if (w, h) == (LOGICAL_WIDTH, LOGICAL_HEIGHT):
        return np.ascontiguousarray(rgb, dtype=np.uint8)
    img = Image.fromarray(rgb).resize((LOGICAL_WIDTH, LOGICAL_HEIGHT), Image.Resampling.BILINEAR)
    return np.ascontiguousarray(np.asarray(img, dtype=np.uint8))


class AdbScreencapDriver:
    """Cross-platform ADB screencap driver (used on macOS MuMuPlayer Pro for Screen vision)."""

    def __init__(self, device):
        self.device = device

    def grab_rgb(self) -> np.ndarray:
        png = self.device.call('exec-out', 'screencap', '-p', binary=True)
        if not png.startswith(b'\x89PNG\r\n\x1a\n') or len(png) < 24:
            raise RuntimeError('Emulator screencap did not return a valid PNG')
        with Image.open(io.BytesIO(png)) as img:
            return np.ascontiguousarray(np.asarray(img.convert('RGB'), dtype=np.uint8))


class WindowCapture:
    """Fast frame grabber bound to a PC Clash Royale window, Windows MuMu render_wnd, or macOS ADB screencap."""

    def __init__(self, device, window=None, capture_driver=None):
        self.device = device
        use_adb_driver = isinstance(capture_driver, AdbScreencapDriver) or (
            capture_driver is None and os.name != 'nt' and getattr(device, 'kind', 'mumu') != 'pc'
        )
        if use_adb_driver:
            self.window = window
            self.capture_driver = capture_driver if capture_driver is not None else AdbScreencapDriver(device)
        else:
            if window is not None:
                self.window = window
            elif getattr(device, 'kind', 'mumu') == 'pc':
                if getattr(device, 'window', None) is not None:
                    self.window = device.window
                else:
                    from .pc_window import PCGameWindow
                    self.window = PCGameWindow()
            else:
                self.window = MuMuWindow(device)
            self.capture_driver = capture_driver if capture_driver is not None else Win32CaptureDriver()
        # Cursor-free input sets this False: MuMu may be covered, so frames come from the window, never the screen.
        self.screen_fallback = True

    def calibrate(self) -> WindowRect | None:
        """Auto-calibrate the inner 9:16 viewport for pillarboxed PC windows."""
        if self.window is None or not hasattr(self.window, 'calibrate'):
            return None
        crect = self.window.client_rect()
        if not self.window.needs_calibration(crect):
            return self.window.game_rect(crect)
        full_rgb = self.capture_driver.grab_rgb(self.window.render_wnd, crect)
        return self.window.calibrate(raw_rgb=full_rgb)

    def grab(self, *, normalize: bool = True, require_unoccluded: bool = False) -> dict:
        started = time.monotonic_ns()
        if isinstance(self.capture_driver, AdbScreencapDriver):
            raw_rgb = self.capture_driver.grab_rgb()
            rect = WindowRect(0, 0, int(raw_rgb.shape[1]), int(raw_rgb.shape[0]))
            source = 'adb-screencap'
            rgb = normalize_frame(raw_rgb) if normalize else raw_rgb
            ended = time.monotonic_ns()
            return dict(
                rgb=rgb,
                raw_width=rect.width,
                raw_height=rect.height,
                width=int(rgb.shape[1]),
                height=int(rgb.shape[0]),
                capture_started_ns=started,
                capture_ended_ns=ended,
                capture_ms=(ended - started) / 1e6,
                source=source,
            )
        is_pc = hasattr(self.window, 'game_rect') and hasattr(self.window, 'client_rect')
        if is_pc:
            crect = self.window.client_rect()
            if self.window.needs_calibration(crect):
                full_rgb = self.capture_driver.grab_rgb(self.window.render_wnd, crect)
                grect = self.window.calibrate(raw_rgb=full_rgb)
                if require_unoccluded:
                    grect, _ = self.window.verify()
                dx = max(0, grect.left - crect.left)
                dy = max(0, grect.top - crect.top)
                raw_rgb = np.ascontiguousarray(full_rgb[dy:dy + grect.height, dx:dx + grect.width])
            else:
                if require_unoccluded:
                    grect, _ = self.window.verify()
                else:
                    grect = self.window.game_rect(crect)
                if grect == crect:
                    raw_rgb = self.capture_driver.grab_rgb(self.window.render_wnd, crect)
                else:
                    raw_rgb = self.capture_driver.grab_rgb(
                        self.window.render_wnd,
                        crect,
                        crop_rect=grect,
                        prefer_screen_blt=require_unoccluded,
                    )
            rect = grect
            source = 'windows-pc-window'
        else:
            ipc = getattr(self.window, '_mumu_ipc', None)
            if ipc is not None and not require_unoccluded:
                try:
                    self.window._ensure_handles()
                    raw_rgb = ipc.capture_rgb()
                    rect = WindowRect(0, 0, int(raw_rgb.shape[1]), int(raw_rgb.shape[0]))
                    rect.validate()
                    source = 'mumu-ipc'
                except Exception:
                    ipc = None
            if ipc is None or require_unoccluded:
                if require_unoccluded:
                    rect, _ = self.window.verify()
                else:
                    # PrintWindow works even if another window overlaps, as long as MuMu isn't minimized.
                    self.window._ensure_handles()
                    if self.window.driver.is_minimized(self.window.main_wnd) or not self.window.driver.is_visible(self.window.render_wnd):
                        raise ValueError('MuMu window is minimized or hidden; restore RoyalMind-Official to capture frames.')
                    rect = self.window.driver.client_screen_rect(self.window.render_wnd)
                    rect.validate()
                if self.screen_fallback:
                    raw_rgb = self.capture_driver.grab_rgb(self.window.render_wnd, rect)
                else:
                    raw_rgb = self.capture_driver.grab_rgb(self.window.render_wnd, rect, screen_fallback=False)
                source = 'windows-render-wnd'
        rgb = normalize_frame(raw_rgb) if normalize else raw_rgb
        ended = time.monotonic_ns()
        return dict(
            rgb=rgb,
            raw_width=rect.width,
            raw_height=rect.height,
            width=int(rgb.shape[1]),
            height=int(rgb.shape[0]),
            capture_started_ns=started,
            capture_ended_ns=ended,
            capture_ms=(ended - started) / 1e6,
            source=source,
        )

    def grab_rgb(self, *, normalize: bool = True, require_unoccluded: bool = False) -> np.ndarray:
        """Convenience wrapper returning the captured RGB uint8 array directly."""
        return self.grab(normalize=normalize, require_unoccluded=require_unoccluded)['rgb']

    def save_png(self, destination: Path, *, require_unoccluded: bool = False, compress_level: int | None = None,
                 keep_rgb: bool = False) -> dict:
        """compress_level: PNG zlib level (None: PIL's default). keep_rgb: also return the pixels as 'rgb'
        (not written to the JSON record)."""
        frame = self.grab(normalize=True, require_unoccluded=require_unoccluded)
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        options = {} if compress_level is None else {'compress_level': compress_level}
        Image.fromarray(frame['rgb']).save(destination, format='PNG', **options)
        raw_bytes = destination.read_bytes()
        record = dict(
            path=str(destination),
            sha256=hashlib.sha256(raw_bytes).hexdigest(),
            width=frame['width'],
            height=frame['height'],
            raw_width=frame['raw_width'],
            raw_height=frame['raw_height'],
            capture_started_ns=frame['capture_started_ns'],
            capture_ended_ns=frame['capture_ended_ns'],
            capture_ms=frame['capture_ms'],
            source=frame['source'],
        )
        destination.with_suffix('.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
        if keep_rgb:
            record['rgb'] = frame['rgb']
        return record


def main():
    parser = argparse.ArgumentParser(description='Benchmark direct Windows capture of MuMu render_wnd (read-only).')
    parser.add_argument('--frames', type=int, default=5, help='Number of frames to capture')
    parser.add_argument('--save', type=Path, help='Optional PNG destination for the last frame')
    args = parser.parse_args()
    from .device import Device
    cap = WindowCapture(Device())
    times = []
    last = None
    for _ in range(max(1, args.frames)):
        last = cap.grab(normalize=True)
        times.append(last['capture_ms'])
    out = dict(
        frames=len(times),
        raw_size=[last['raw_width'], last['raw_height']],
        normalized_size=[last['width'], last['height']],
        min_ms=round(min(times), 2),
        median_ms=round(sorted(times)[len(times) // 2], 2),
        max_ms=round(max(times), 2),
        mean_luma=round(float(last['rgb'].mean()), 2),
    )
    if args.save:
        out['saved'] = cap.save_png(args.save)
    print(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
