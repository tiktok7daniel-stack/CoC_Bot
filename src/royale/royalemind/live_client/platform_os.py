"""Cross-platform OS primitives (Windows + macOS) so live_client and desktop_backend stay portable."""
from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import sys

IS_WINDOWS = os.name == 'nt'
IS_MACOS = sys.platform == 'darwin'
_MACOS_CA_BUNDLES = ('/etc/ssl/cert.pem', '/private/etc/ssl/cert.pem')


def ensure_macos_ca_bundle() -> str | None:
    """Ensure OpenSSL finds trusted root CAs on macOS when bundled Homebrew OpenSSL's compiled-in
    cert.pem is absent. Never weakens TLS verification or overrides an explicit SSL_CERT_FILE."""
    if not IS_MACOS:
        return None
    import ssl
    paths = ssl.get_default_verify_paths()
    if paths.cafile:
        return paths.cafile
    env_name = paths.openssl_cafile_env or 'SSL_CERT_FILE'
    if os.environ.get(env_name):
        return None
    candidates = list(_MACOS_CA_BUNDLES)
    try:
        import certifi
        where = certifi.where()
        if where:
            candidates.append(where)
    except Exception:
        pass
    for candidate in candidates:
        if os.path.isfile(candidate):
            os.environ[env_name] = candidate
            return candidate
    return None


def app_data_dir() -> Path:
    """Per-user writable application data directory (credentials, exports, caches)."""
    if IS_WINDOWS:
        base = os.environ.get('LOCALAPPDATA')
        return (Path(base) if base else Path.home() / 'AppData/Local') / 'RoyalMind'
    if IS_MACOS:
        return Path.home() / 'Library/Application Support/RoyalMind'
    xdg = os.environ.get('XDG_DATA_HOME')
    return (Path(xdg) if xdg else Path.home() / '.local/share') / 'RoyalMind'


def subprocess_flags() -> int:
    """Win32 CREATE_NO_WINDOW on Windows; 0 elsewhere."""
    return getattr(subprocess, 'CREATE_NO_WINDOW', 0) if IS_WINDOWS else 0


def lock_file(handle) -> None:
    """Acquire an exclusive non-blocking lock on an open file handle. Raises OSError if already held."""
    if IS_WINDOWS:
        import msvcrt
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def unlock_file(handle) -> None:
    """Release a lock acquired by lock_file (best-effort)."""
    try:
        if IS_WINDOWS:
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def parent_pid_alive(pid: int) -> bool:
    """Return True if the parent process with PID `pid` is still running."""
    if pid <= 0:
        return False
    if IS_WINDOWS:
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        handle = kernel.OpenProcess(0x100000, False, int(pid))
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 258
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def kill_process_tree(process) -> None:
    """Terminate a child subprocess and any descendants it spawned."""
    if process is None:
        return
    if IS_WINDOWS:
        subprocess.run(
            ['taskkill', '/PID', str(process.pid), '/T', '/F'],
            capture_output=True,
            timeout=8,
            creationflags=subprocess_flags(),
        )
        return
    try:
        pgid = os.getpgid(process.pid)
        if pgid == process.pid:
            os.killpg(pgid, signal.SIGKILL)
        else:
            process.kill()
    except OSError:
        try:
            process.kill()
        except OSError:
            pass


def beep_attention() -> None:
    """Play an audible attention cue even if the emulator covers the window."""
    if IS_WINDOWS:
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except (ImportError, RuntimeError):
            pass
    elif IS_MACOS:
        try:
            subprocess.Popen(
                ['/usr/bin/afplay', '/System/Library/Sounds/Basso.aiff'],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass


def open_path(target) -> None:
    """Open a file, folder, or URI with the OS default handler."""
    if IS_WINDOWS and hasattr(os, 'startfile'):
        os.startfile(str(target))
    elif IS_MACOS:
        subprocess.Popen(
            ['/usr/bin/open', str(target)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        import webbrowser
        webbrowser.open(str(target))
