"""MuMu Player 12 IPC client via NetEase's external_renderer_ipc.dll.

Injects Android touch events and reads display frames directly from MuMu's
renderer process over local IPC — independent of Win32 mouse messages and
ADB. Works when MuMu is covered or minimized. No game-process access.

Adapted from RoyaleMind backend-resources/payload/live_client/mumu_ipc.py.
"""
from __future__ import annotations

import ctypes
from dataclasses import dataclass, field
import os
from pathlib import Path
import threading

import numpy as np


@dataclass
class _SharedHandle:
    handle: int
    dll_key: int
    root: Path
    target_keys: set[tuple[int, str, int]] = field(default_factory=set)
    refcount: int = 0
    lock: threading.Lock = field(default_factory=threading.Lock)


_HANDLE_LOCK = threading.Lock()
_DLL_CACHE: dict[str, object] = {}
_SHARED_HANDLES: dict[tuple[int, int], _SharedHandle] = {}
_SHARED_BY_TARGET: dict[tuple[int, str, int], _SharedHandle] = {}


def _dll_key(dll) -> int:
    hmod = getattr(dll, '_handle', None)
    return int(hmod) if isinstance(hmod, int) and hmod else id(dll)


def find_mumu_ipc_dll(mumu_dir: Path | str | None) -> Path | None:
    """Locate MuMu 12's external_renderer_ipc.dll relative to MuMuManager.exe's folder."""
    if not mumu_dir:
        return None
    base = Path(mumu_dir)
    parent = base.parent
    candidates = (
        base / 'sdk' / 'external_renderer_ipc.dll',
        parent / 'nx_main' / 'sdk' / 'external_renderer_ipc.dll',
        parent / 'nx_device' / '12.0' / 'shell' / 'sdk' / 'external_renderer_ipc.dll',
        parent / 'nx_device' / '15.0' / 'shell' / 'sdk' / 'external_renderer_ipc.dll',
        parent / 'shell' / 'sdk' / 'external_renderer_ipc.dll',
        base / 'external_renderer_ipc.dll',
    )
    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def candidate_install_roots(mumu_dir: Path | str) -> list[Path]:
    base = Path(mumu_dir)
    roots: list[Path] = []
    if base.name.lower() in ('nx_main', 'shell'):
        roots.append(base.parent)
    roots.append(base)
    if base.parent not in roots:
        roots.append(base.parent)
    seen: set[str] = set()
    unique: list[Path] = []
    for root in roots:
        key = str(root).lower()
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def _configure_dll(dll) -> None:
    dll.nemu_connect.argtypes = [ctypes.c_wchar_p, ctypes.c_int]
    dll.nemu_connect.restype = ctypes.c_int
    dll.nemu_disconnect.argtypes = [ctypes.c_int]
    dll.nemu_disconnect.restype = None
    dll.nemu_capture_display.argtypes = [
        ctypes.c_int, ctypes.c_uint, ctypes.c_int,
        ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int), ctypes.c_void_p,
    ]
    dll.nemu_capture_display.restype = ctypes.c_int
    dll.nemu_input_event_touch_down.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
    dll.nemu_input_event_touch_down.restype = ctypes.c_int
    dll.nemu_input_event_touch_up.argtypes = [ctypes.c_int, ctypes.c_int]
    dll.nemu_input_event_touch_up.restype = ctypes.c_int


class MuMuIpcClient:
    """Thread-safe IPC session for one MuMu 12 instance: frame capture + touch injection."""

    def __init__(self, mumu_dir: Path | str, index: int, *,
                 display_id: int = 0, dll_path: Path | str | None = None, dll=None):
        self.mumu_dir = Path(mumu_dir)
        self.index = int(index)
        self.display_id = int(display_id)
        self.dll_path = Path(dll_path) if dll_path is not None else find_mumu_ipc_dll(self.mumu_dir)
        self._dll = dll
        self._handle: int = 0
        self._shared: _SharedHandle | None = None
        self._closed: bool = False
        self._lock = threading.Lock()
        self._buf = None
        self._buf_len = 0
        self.connected_root: Path | None = None

    @classmethod
    def try_connect(cls, mumu_dir: Path | str | None, index: int | None) -> MuMuIpcClient | None:
        """Best-effort connect; returns None if the DLL is absent or connection fails."""
        if os.name != 'nt' or not mumu_dir or index is None:
            return None
        dll_path = find_mumu_ipc_dll(mumu_dir)
        if dll_path is None:
            return None
        client = cls(mumu_dir, int(index), dll_path=dll_path)
        try:
            client.connect()
            return client
        except Exception:
            client.close()
            return None

    def _ensure_dll(self):
        if self._dll is not None:
            return self._dll
        if self.dll_path is None or not self.dll_path.is_file():
            raise RuntimeError('MuMu external_renderer_ipc.dll not found.')
        cache_key = str(self.dll_path.resolve()).lower()
        with _HANDLE_LOCK:
            dll = _DLL_CACHE.get(cache_key)
            if dll is None:
                dll = ctypes.CDLL(str(self.dll_path))
                _configure_dll(dll)
                _DLL_CACHE[cache_key] = dll
        self._dll = dll
        return dll

    def _connect_locked(self) -> int:
        if self._closed:
            raise RuntimeError('MuMu IPC session is closed.')
        if self._handle > 0:
            return self._handle
        dll = self._ensure_dll()
        dkey = _dll_key(dll)
        roots = candidate_install_roots(self.mumu_dir)
        with _HANDLE_LOCK:
            for root in roots:
                tkey = (dkey, str(root).lower(), self.index)
                existing = _SHARED_BY_TARGET.get(tkey)
                if existing is not None and existing.refcount > 0:
                    existing.refcount += 1
                    self._handle = existing.handle
                    self._shared = existing
                    self.connected_root = existing.root
                    return existing.handle
                handle = int(dll.nemu_connect(str(root), self.index))
                if handle > 0:
                    hkey = (dkey, handle)
                    existing = _SHARED_HANDLES.get(hkey)
                    if existing is not None:
                        existing.refcount += 1
                        existing.target_keys.add(tkey)
                        _SHARED_BY_TARGET[tkey] = existing
                        self._shared = existing
                    else:
                        entry = _SharedHandle(handle=handle, dll_key=dkey, root=root,
                                              target_keys={tkey}, refcount=1)
                        _SHARED_HANDLES[hkey] = entry
                        _SHARED_BY_TARGET[tkey] = entry
                        self._shared = entry
                    self._handle = handle
                    self.connected_root = root
                    return handle
        raise RuntimeError(f'nemu_connect failed for MuMu instance {self.index}.')

    def connect(self) -> int:
        with self._lock:
            return self._connect_locked()

    def _require_handle_locked(self):
        if self._closed:
            raise RuntimeError('MuMu IPC session is closed.')
        if self._handle <= 0:
            self._connect_locked()
        if self._handle <= 0 or self._dll is None or self._shared is None:
            raise RuntimeError('MuMu IPC session is not connected.')
        return self._dll, self._handle, self._shared

    def display_size(self) -> tuple[int, int]:
        with self._lock:
            dll, handle, shared = self._require_handle_locked()
            with shared.lock:
                w, h = ctypes.c_int(0), ctypes.c_int(0)
                rc = int(dll.nemu_capture_display(handle, self.display_id, 0,
                                                   ctypes.byref(w), ctypes.byref(h), None))
                if rc != 0 or w.value <= 0 or h.value <= 0:
                    raise RuntimeError(f'MuMu IPC display probe failed (rc={rc}).')
                return int(w.value), int(h.value)

    def capture_rgb(self) -> np.ndarray:
        """Capture the current display as an RGB ndarray (H, W, 3), right-side up."""
        with self._lock:
            dll, handle, shared = self._require_handle_locked()
            with shared.lock:
                for _attempt in range(2):
                    w, h = ctypes.c_int(0), ctypes.c_int(0)
                    rc = int(dll.nemu_capture_display(handle, self.display_id, 0,
                                                       ctypes.byref(w), ctypes.byref(h), None))
                    if rc != 0 or w.value <= 0 or h.value <= 0:
                        raise RuntimeError(f'MuMu IPC display probe failed (rc={rc}).')
                    pw, ph = int(w.value), int(h.value)
                    needed = pw * ph * 4
                    if self._buf is None or self._buf_len != needed:
                        self._buf = (ctypes.c_ubyte * needed)()
                        self._buf_len = needed
                    out_w, out_h = ctypes.c_int(pw), ctypes.c_int(ph)
                    rc = int(dll.nemu_capture_display(handle, self.display_id, needed,
                                                       ctypes.byref(out_w), ctypes.byref(out_h), self._buf))
                    if rc != 0:
                        raise RuntimeError(f'MuMu IPC capture failed (rc={rc}).')
                    if int(out_w.value) != pw or int(out_h.value) != ph:
                        self._buf = None
                        self._buf_len = 0
                        continue
                    # MuMu returns bottom-up RGBA; flip to top-down RGB.
                    rgba = np.frombuffer(self._buf, dtype=np.uint8).reshape((ph, pw, 4))
                    return np.ascontiguousarray(rgba[::-1, :, :3])
                raise RuntimeError('MuMu IPC display dimensions changed during capture.')

    def touch_down(self, x: int, y: int) -> None:
        with self._lock:
            dll, handle, shared = self._require_handle_locked()
            with shared.lock:
                rc = int(dll.nemu_input_event_touch_down(handle, self.display_id, int(x), int(y)))
                if rc != 0:
                    raise RuntimeError(f'MuMu IPC touch_down failed (rc={rc}).')

    def touch_up(self) -> None:
        with self._lock:
            dll, handle, shared = self._require_handle_locked()
            with shared.lock:
                rc = int(dll.nemu_input_event_touch_up(handle, self.display_id))
                if rc != 0:
                    raise RuntimeError(f'MuMu IPC touch_up failed (rc={rc}).')

    def tap(self, x: int, y: int) -> None:
        """Single-point tap: down then up with no intermediate move."""
        import time
        self.touch_down(x, y)
        time.sleep(0.05)
        self.touch_up()

    def close(self) -> None:
        with self._lock:
            self._closed = True
            handle = self._handle
            dll = self._dll
            shared = self._shared
            self._handle = 0
            self._shared = None
            self._buf = None
            self._buf_len = 0
        if handle > 0 and dll is not None:
            with _HANDLE_LOCK:
                if shared is not None:
                    shared.refcount -= 1
                    if shared.refcount > 0:
                        return
                    hkey = (shared.dll_key, shared.handle)
                    if _SHARED_HANDLES.get(hkey) is shared:
                        _SHARED_HANDLES.pop(hkey, None)
                    for tk in tuple(shared.target_keys):
                        if _SHARED_BY_TARGET.get(tk) is shared:
                            _SHARED_BY_TARGET.pop(tk, None)
                    with shared.lock:
                        try:
                            dll.nemu_disconnect(handle)
                        except Exception:
                            pass
                else:
                    try:
                        dll.nemu_disconnect(handle)
                    except Exception:
                        pass

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *_):
        self.close()
