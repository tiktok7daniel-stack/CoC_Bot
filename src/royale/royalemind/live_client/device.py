"""Read-only MuMu doctor and targeted local capture. Never starts/stops an ADB server."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import time
from .install_config import adb_executable, load_profile, mumu_directory
from .platform_os import IS_WINDOWS

MUMU = Path(r"C:\Program Files\Netease\MuMuPlayer\nx_main")
PACKAGE = "com.supercell.clashroyale"


def supported_android_majors() -> tuple[str, ...]:
    """Android major versions verified for MuMu on this OS (12 & 15 on Windows; 12 on macOS)."""
    return ("12", "15") if IS_WINDOWS else ("12",)


def android_major(version) -> str:
    """Major version number ('12', '15', ...) from '12', '12.0', '15.0', or '' when unknown."""
    text = str(version or "").strip()
    return text.split(".", 1)[0] if text else ""


def is_supported_android(version) -> bool:
    return android_major(version) in supported_android_majors()


def expected_android_label() -> str:
    return " or ".join(supported_android_majors())


def _normalize_mumu_record(raw: dict, fallback_index=None) -> dict:
    """Normalize MuMuManager.exe (Windows) and mumutool (macOS) device records to a common dict."""
    record = dict(raw)
    idx = record.get("index")
    if idx is None and fallback_index is not None:
        idx = fallback_index
    if isinstance(idx, str) and idx.isdecimal():
        idx = int(idx)
    if idx is not None:
        record["index"] = idx
    state = str(record.get("state", "")).strip().lower()
    if "is_android_started" not in record:
        running = record.get("running")
        if running is None:
            running = record.get("is_running")
        if running is None:
            running = state in ("running", "started", "booted", "online")
        record["is_android_started"] = bool(running)
    if "is_process_started" not in record:
        record["is_process_started"] = bool(record["is_android_started"] or state in ("starting", "booting"))
    port = record.get("adb_port")
    if port is None:
        port = record.get("adbPort", record.get("port"))
    if isinstance(port, str) and port.isdecimal():
        port = int(port)
    if port is not None:
        record["adb_port"] = port
    if not record.get("adb_host_ip"):
        record["adb_host_ip"] = "127.0.0.1"
    if not record.get("android_version"):
        ver = record.get("androidVersion") or record.get("os_version") or record.get("android")
        record["android_version"] = str(ver) if ver else "12"
    return record


def _looks_like_json_doc_start(stripped: str) -> bool:
    """True when a stripped line clearly begins a JSON object/array document rather than a log tag like [WARN]."""
    core = stripped.strip()
    if core in ("{", "["):
        return True
    if core.startswith(("{", "[")) and len(core) >= 2:
        nxt = core[1:].lstrip(" \t")
        if core[0] == "{":
            return nxt.startswith(('"', "}"))
        return nxt.startswith(("{", "[", '"', "]"))
    return False


def _loads_mumu_json(raw_text: str):
    """Parse a complete top-level JSON document from MuMu CLI output, ignoring surrounding log lines."""
    text = raw_text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError as first_err:
        decoder = json.JSONDecoder()
        fallback_empty = None
        offset = 0
        for line in text.splitlines(keepends=True):
            stripped = line.lstrip(" \t")
            if stripped and stripped[0] in "{[":
                pos = offset + (len(line) - len(stripped))
                try:
                    obj, end = decoder.raw_decode(text, pos)
                except json.JSONDecodeError:
                    if _looks_like_json_doc_start(stripped):
                        # A real JSON document started here and was truncated/malformed:
                        # never retry nested objects on later lines.
                        raise first_err
                    obj, end = None, 0
                if obj is not None:
                    trailing = text[end:].lstrip(" \t")
                    ends_line = not trailing or trailing[0] in "\r\n"
                    valid_shape = isinstance(obj, dict) or (
                        isinstance(obj, list) and all(isinstance(item, dict) for item in obj)
                    )
                    if ends_line and valid_shape:
                        if obj:
                            return obj
                        if fallback_empty is None:
                            fallback_empty = obj
            offset += len(line)
        if fallback_empty is not None:
            return fallback_empty
        raise first_err


def parse_mumu_devices(raw_text: str) -> dict[str, dict]:
    """Parse JSON from either MuMuManager.exe info -v all or macOS mumutool info all/<index>."""
    data = _loads_mumu_json(raw_text)
    if isinstance(data, dict):
        inner = data.get("return") if isinstance(data.get("return"), dict) else data
        if isinstance(inner.get("results"), list):
            items = inner["results"]
        elif "name" in inner and ("index" in inner or "adb_port" in inner or "adbPort" in inner or "state" in inner):
            items = [inner]
        else:
            out = {}
            for key, value in inner.items():
                if isinstance(value, dict):
                    norm = _normalize_mumu_record(value, fallback_index=int(key) if str(key).isdecimal() else None)
                    out[str(norm.get("index", key))] = norm
            return out
    elif isinstance(data, list):
        items = data
    else:
        return {}
    out = {}
    for pos, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        norm = _normalize_mumu_record(item, fallback_index=pos)
        out[str(norm.get("index", pos))] = norm
    return out


def _stdout_error(stdout):
    """MuMuManager reports failures as JSON on stdout ({"errcode":..,"errmsg":..}) with nothing on stderr."""
    text=(stdout or b'').decode(errors='replace').strip()
    try:
        data=json.loads(text)
    except ValueError:
        return text[:400]
    if isinstance(data,dict) and (data.get('errmsg') or data.get('message')):
        return f"MuMu: {data.get('errmsg') or data.get('message')} (errcode {data.get('errcode')})"[:400]
    return text[:400]


class MuMuManagerTimeout(RuntimeError):
    """Raised when MuMuManager.exe exceeds its subprocess timeout."""


MUMU_MANAGER_TIMEOUT = 30
DEFAULT_TIMEOUT = 15


class CommandAborted(RuntimeError):
    """A helper command was stopped on purpose (the user pressed Stop, or the attach grace ran out) while it ran."""


def _run_abortable(argv, flags, timeout, abort):
    """subprocess.run, but `abort()` is asked about every 0.2 s and the process is killed when it says yes (Stop must not
    wait out a 15 s helper). A kill raises CommandAborted; running out of time raises TimeoutExpired as subprocess.run does."""
    kwargs = {'stdout': subprocess.PIPE, 'stderr': subprocess.PIPE}
    if IS_WINDOWS:
        kwargs['creationflags'] = flags
    proc = subprocess.Popen([str(x) for x in argv], **kwargs)
    deadline = time.monotonic() + timeout
    while True:
        try:
            stdout, stderr = proc.communicate(timeout=max(0.001, min(0.2, deadline - time.monotonic())))
            return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
        except subprocess.TimeoutExpired:
            stop = abort()
            if stop or time.monotonic() >= deadline:
                proc.kill()
                proc.communicate()
                if stop:
                    raise CommandAborted('The command was stopped.') from None
                raise subprocess.TimeoutExpired(argv, timeout) from None


def run(argv, timeout=None, binary=False, abort=None):
    import os
    flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    if os.environ.get('ROYALMIND_DESKTOP_JOB')=='1' and Path(str(argv[0])).name.lower()=='mumumanager.exe':
        flags|=getattr(subprocess,'CREATE_BREAKAWAY_FROM_JOB',0)
    is_manager = Path(str(argv[0])).name.lower()=='mumumanager.exe'
    effective_timeout = timeout if timeout is not None else (MUMU_MANAGER_TIMEOUT if is_manager else DEFAULT_TIMEOUT)
    kwargs = {'capture_output': True, 'timeout': effective_timeout}
    if IS_WINDOWS:
        kwargs['creationflags'] = flags
    try:
        if abort is not None and not is_manager:
            result = _run_abortable(argv, flags, effective_timeout, abort)
        else:
            result = subprocess.run([str(x) for x in argv], **kwargs)
    except subprocess.TimeoutExpired:
        if is_manager:
            raise MuMuManagerTimeout(f'MuMuManager timed out after {effective_timeout:g}s while waiting for MuMu Player. Wait a few seconds and try again, or restart MuMu Player.') from None
        raise
    if result.returncode:
        code=result.returncode & 0xffffffff
        detail=result.stderr.decode(errors='replace').strip()[:400] or _stdout_error(result.stdout) or '(no output)'
        if Path(str(argv[0])).name.lower()=='mumumanager.exe' and code==0xc0000409:
            raise RuntimeError('MuMuManager info failed (0xC0000409). Device identity was not returned; no game input permitted. '+detail)
        raise RuntimeError(f"Command failed ({result.returncode}, 0x{code:08X}): {detail}")
    return result.stdout if binary else result.stdout.decode("utf-8", errors="replace").strip()


_VM_FOLDER = re.compile(r"-(\d+(?:\.\d+)*)-(\d+)$")


def android_version_from_vms(directory, index) -> str:
    """The Android version MuMu (Windows) gives a device's folder: vms/<product>-<Android version>-<index>, beside
    the folder holding MuMuManager.exe. '' when there is no single such folder."""
    base = Path(directory)
    for vms in (base.parent / "vms", base / "vms"):
        try:
            names = [entry.name for entry in vms.iterdir() if entry.is_dir()]
        except OSError:
            continue
        found = {m.group(1) for m in map(_VM_FOLDER.search, names) if m and m.group(2) == str(index)}
        if len(found) == 1:
            return found.pop()
    return ""


def with_android_version(record: dict, directory) -> dict:
    """Some MuMu builds leave android_version out of MuMuManager's info: take it from the device's folder."""
    if str(record.get("android_version") or "").strip() or record.get("index") is None:
        return record
    version = android_version_from_vms(directory, record["index"])
    return dict(record, android_version=version) if version else record


def info(index: int, expected_name: str, directory=None) -> dict:
    base = Path(directory or mumu_directory())
    if not IS_WINDOWS and (base / "mumutool").is_file() and not (base / "MuMuManager.exe").is_file():
        devices = parse_mumu_devices(run([base / "mumutool", "info", str(index)]))
        data = devices.get(str(index)) or (next(iter(devices.values())) if len(devices) == 1 else {})
    else:
        raw = json.loads(run([base / "MuMuManager.exe", "info", "-v", str(index)]))
        if isinstance(raw, dict) and "name" not in raw and isinstance(raw.get(str(index)), dict):
            raw = raw[str(index)]
        if not isinstance(raw, dict):
            raise RuntimeError("MuMu returned an unexpected device record.")
        if not isinstance(raw.get("name"), str):
            err = raw.get("errcode") if raw.get("errcode") not in (None, 0, "0") else raw.get("error_code")
            if err not in (None, 0, "0"):
                raise RuntimeError(f"MuMu: {raw.get('errmsg') or raw.get('message') or 'device info error'} (errcode {err})")
        data = with_android_version(raw, base)
    if data.get("name") != expected_name or str(data.get("index")) != str(index):
        raise RuntimeError("Selected device identity changed; refusing to guess another device")
    return data


_DISPLAY_HEADER = re.compile(r"^Display #(\d+)\b", re.M)
_TOP_LEVEL_LINE = re.compile(r"^\S", re.M)


def game_display_ids(activities_text: str, package: str = PACKAGE) -> list[int]:
    """Displays whose task stacks hold an activity of `package`, from `dumpsys activity activities`.

    Only a task's own history entries ("Hist #N: ActivityRecord{...}", Android 9 to 12+) count. After
    the last display Android prints, indented like that display's lines, the lists of activities waiting
    to stop, finish or sleep, the ResumedActivity line and the supervisor state; a game just sent to the
    background on display 0 shows up there, and it must not be counted for the last display.
    """
    hist = re.compile(r"^[ \t]*(?:\*[ \t]*)?Hist[ \t]+#\d+:[ \t]+ActivityRecord\{\S+ u\d+ "
                      + re.escape(package) + r"/", re.M)
    text = activities_text or ""
    found = []
    for header in _DISPLAY_HEADER.finditer(text):
        display = int(header.group(1))
        # A display's section ends at the next non-indented line (another display, or a top-level
        # section such as "ActivityTaskSupervisor state:").
        line_end = text.find("\n", header.end())
        body_start = len(text) if line_end < 0 else line_end + 1
        next_top = _TOP_LEVEL_LINE.search(text, body_start)
        end = next_top.start() if next_top else len(text)
        if hist.search(text, body_start, end) and display not in found:
            found.append(display)
    return found


def other_display_ids(activities_text: str, package: str = PACKAGE) -> list[int]:
    """Displays other than the main one (0) whose task stacks hold an activity of `package`."""
    return [display for display in game_display_ids(activities_text, package) if display != 0]


def only_on_other_display(activities_text: str, package: str = PACKAGE) -> bool:
    """True when `package` runs on another display and not on the main one (0).

    Some MuMu builds (the "Keep alive" setting) run each app tab on its own virtual display;
    RoyaleMind reads and taps only display 0, so a game there is unreachable even though it looks
    open in MuMu. A game that also has a task on display 0 is not reported: launching it the normal
    way brings it to the front there, so the caller keeps the old behaviour.
    """
    displays = game_display_ids(activities_text, package)
    return bool(displays) and 0 not in displays


def effective_display(text, kind):
    pattern = r"(Physical|Override) " + re.escape(kind) + r":\s*(\d+x\d+|\d+)"
    values = dict(re.findall(pattern, text))
    value = values.get('Override', values.get('Physical'))
    if value is None:
        raise RuntimeError('Cannot verify effective display '+kind)
    return value


_PROFILE_PROPS = (('model', 'ro.product.model'), ('manufacturer', 'ro.product.manufacturer'),
                  ('brand', 'ro.product.brand'), ('android', 'ro.build.version.release'))
# MuMuManager / mumutool record keys that say which emulator build this is. Only these are copied:
# never paths, ports, serials or process ids.
_EMULATOR_VERSION_KEYS = ('player_version', 'version', 'mumu_version', 'emulator_version', 'build_version', 'android_version')


def _display_values(text, kind):
    values = dict(re.findall(r"(Physical|Override) " + re.escape(kind) + r":\s*(\d+x\d+|\d+)", text or ''))
    return values.get('Physical'), values.get('Override')


def device_profile(device, *, target_mode='mumu', input_mode='adb', observer_mode='memory', cache_owner=None) -> dict:
    """Which emulator and screen this session plays on, for telemetry (2026-12-05: fast-tap plays were lost on
    some devices and nothing recorded which). Cheap, read-only, cached on the device for the session, and never
    raises: a field that cannot be read is None."""
    owner = device if cache_owner is None else cache_owner
    cached = getattr(owner, '_lz_device_profile', None)
    if isinstance(cached, dict):
        return dict(cached, target_mode=target_mode, input_mode=input_mode, observer_mode=observer_mode)
    profile = dict(emulator=None, emulator_version=None, model=None, manufacturer=None, brand=None, android=None,
                   physical_size=None, override_size=None, physical_density=None, override_density=None,
                   screen_size=None, screen_density=None, errors=[])
    identity = getattr(device, 'identity', None) or {}
    if type(device).__name__ == 'PCDevice':
        profile['emulator'] = 'none (Official PC game)'
    else:
        base = getattr(device, 'directory', None)
        mac = False
        try:
            mac = base is not None and (Path(base) / 'mumutool').is_file() and not (Path(base) / 'MuMuManager.exe').is_file()
        except Exception:
            pass
        profile['emulator'] = 'MuMu (macOS)' if mac else 'MuMu'
        for key in _EMULATOR_VERSION_KEYS:
            value = identity.get(key) if isinstance(identity, dict) else None
            if isinstance(value, (str, int, float)) and str(value).strip() and key != 'android_version':
                profile['emulator_version'] = str(value).strip()[:40]
                break
        if isinstance(identity, dict) and identity.get('android_version'):
            profile['android'] = str(identity.get('android_version'))[:20]
    call = getattr(device, 'call', None)
    if callable(call) and getattr(device, 'require_adb', True) and getattr(device, 'serial', None):
        for field, prop in _PROFILE_PROPS:
            try:
                value = str(call('shell', 'getprop', prop)).strip()
                if value:
                    profile[field] = value[:60]
            except Exception as error:
                profile['errors'].append(f'{field}: {type(error).__name__}')
        try:
            profile['physical_size'], profile['override_size'] = _display_values(str(call('shell', 'wm', 'size')), 'size')
        except Exception as error:
            profile['errors'].append(f'size: {type(error).__name__}')
        try:
            profile['physical_density'], profile['override_density'] = _display_values(str(call('shell', 'wm', 'density')), 'density')
        except Exception as error:
            profile['errors'].append(f'density: {type(error).__name__}')
    profile['screen_size'] = profile['override_size'] or profile['physical_size']
    profile['screen_density'] = profile['override_density'] or profile['physical_density']
    try:
        owner._lz_device_profile = dict(profile)
    except Exception:
        pass
    return dict(profile, target_mode=target_mode, input_mode=input_mode, observer_mode=observer_mode)


def adb_device_state(adb, serial: str) -> str | None:
    """Return the ADB connection state ('device', 'offline', 'unauthorized', ...) for serial, or None."""
    output = run([adb, "devices"])
    for line in output.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == serial:
            return parts[1].strip().lower()
    return None


class Device:
    def __init__(self, index=None, name=None, require_adb=True):
        profile=load_profile();index=profile['index'] if index is None else index;name=profile['name'] if name is None else name
        self.directory=Path(profile['mumu_dir'])
        self.index, self.name = index, name
        self.require_adb = bool(require_adb)
        self.identity = info(index, name,self.directory)
        if not self.identity.get("is_android_started"):
            raise RuntimeError("Selected device is stopped; doctor does not start it")
        self.adb = adb_executable(self.directory)
        self._abi = None
        self._direct_root = False
        self._su_bin = "su"
        port = self.identity.get("adb_port")
        self.serial = f"127.0.0.1:{int(port)}" if port else None
        if not self.require_adb:
            return
        if self.identity.get("adb_host_ip") != "127.0.0.1" or not self.serial:
            raise RuntimeError("Only a local selected emulator is supported")
        # Use MuMu's existing binary and daemon. Connect only this verified local serial if needed.
        state = adb_device_state(self.adb, self.serial)
        if state != "device":
            if state == "offline":
                try:
                    run([self.adb, "disconnect", self.serial])
                except Exception:
                    pass
            try:
                run([self.adb, "connect", self.serial])
            except Exception:
                pass
            state = adb_device_state(self.adb, self.serial)
        if state != "device":
            if state == "offline":
                raise RuntimeError(f"Selected device is offline in ADB ({self.serial}). Wait a few seconds for Android to finish booting or restart the emulator.")
            if state == "unauthorized":
                raise RuntimeError(f"Selected device is unauthorized in ADB ({self.serial}). Approve USB debugging inside MuMu or restart the emulator.")
            raise RuntimeError(f"Selected device not connected: {self.serial}; connect this serial explicitly")

    def call(self, *args, binary=False):
        return run([self.adb, "-s", self.serial, *args], binary=binary)

    def abi(self) -> str:
        """Primary Android ABI of the emulator ('x86_64' or 'arm64-v8a')."""
        cached = getattr(self, "_abi", None)
        if cached:
            return cached
        raw = ""
        try:
            raw = self.call("shell", "getprop", "ro.product.cpu.abi").strip()
        except Exception:
            pass
        if not raw:
            try:
                raw = self.call("shell", "getprop", "ro.product.cpu.abilist").split(",")[0].strip()
            except Exception:
                pass
        if "arm64" in raw or "aarch64" in raw:
            norm = "arm64-v8a"
        elif "x86_64" in raw:
            norm = "x86_64"
        else:
            norm = raw or "x86_64"
        self._abi = norm
        return norm

    def root_shell(self, command: str, timeout: float = 15, abort=None) -> str:
        """Run a shell command as root, supporting both su -c and direct adbd root (MuMuPlayer Pro)."""
        extra = {} if abort is None else {"abort": abort}
        if getattr(self, "_direct_root", False):
            return run([self.adb, "-s", self.serial, "shell", command], timeout=timeout, **extra)
        escaped = command.replace("'", "'\"'\"'")
        return run([self.adb, "-s", self.serial, "shell", f"su -c '{escaped}'"], timeout=timeout, **extra)

    def foreground_activity(self):
        text = self.call("shell", "dumpsys", "window")
        for line in text.splitlines():
            if "mCurrentFocus=" in line:
                match = re.search(r"\bu\d+\s+([\w.]+/[\w.$]+)", line)
                return match.group(1) if match else None
        return None

    def foreground_package(self):
        activity = self.foreground_activity()
        return activity.split("/", 1)[0] if activity else None

    def game_on_other_display(self) -> bool:
        """True when Clash Royale runs only on a display other than the main one (a MuMu "Keep alive" tab)."""
        return only_on_other_display(self.call("shell", "dumpsys", "activity", "activities"))

    def verify_calibration(self, require_root=True, escalate=None):
        if not getattr(self, 'require_adb', True):
            ver = str((getattr(self, 'identity', None) or {}).get('android_version', ''))
            if not is_supported_android(ver):
                raise RuntimeError(f'Calibration mismatch: Android {ver}; expected Android {expected_android_label()}.')
            return dict(android=android_major(ver), size='1080x1920', density='270', root_verified=False, adb_verified=False)
        # Verify effective Android overrides, not desktop window dimensions or
        # the manager's stored hardware resolution. Never change settings here.
        android=self.call('shell','getprop','ro.build.version.release').strip()
        size=effective_display(self.call('shell','wm','size'),'size')
        density=effective_display(self.call('shell','wm','density'),'density')
        if not is_supported_android(android) or (size,density)!=('1080x1920','270'):
            raise RuntimeError(f'Calibration mismatch: Android {android}, {size}, density {density}; expected Android {expected_android_label()}, 1080x1920, density 270. No input sent.')
        if not require_root:
            return dict(android=android,size=size,density=density,root_verified=False)
        root=''
        su_error=None
        try:
            root=self.call('shell','su','-c','id').strip()
        except RuntimeError as ex:
            su_error=ex
        if re.search(r'\buid=0\b',root):
            return dict(android=android,size=size,density=density,root_verified=True)
        # Passive check: adbd may already be running as uid=0 (no adbd restart).
        direct=''
        try:
            direct=self.call('shell','id').strip()
        except (RuntimeError,StopIteration):
            pass
        allow_adb_root = (not IS_WINDOWS) if escalate is None else bool(escalate)
        if not re.search(r'\buid=0\b',direct) and allow_adb_root:
            try:
                self.call('root')
                time.sleep(0.5)
                direct=self.call('shell','id').strip()
            except (RuntimeError,StopIteration):
                pass
        if re.search(r'\buid=0\b',direct):
            self._direct_root=True
            return dict(android=android,size=size,density=density,root_verified=True)
        if IS_WINDOWS and su_error is not None:
            raise su_error
        raise RuntimeError('Read-only observer root access not verified; no input sent')

    def doctor(self):
        package_text = self.call("shell", "dumpsys", "package", PACKAGE)
        version = re.search(r"versionName=(\S+)", package_text)
        code = re.search(r"versionCode=(\d+)", package_text)
        installed = f"package:{PACKAGE}" in self.call("shell", "pm", "list", "packages", PACKAGE).splitlines()
        return {
            "time_utc": datetime.now(timezone.utc).isoformat(),
            "mode": "read-only", "device": self.name, "index": self.index,
            "serial": self.serial,
            "android": self.call("shell", "getprop", "ro.build.version.release"),
            "abi": self.call("shell", "getprop", "ro.product.cpu.abilist"),
            "kernel": self.call("shell", "uname", "-r"),
            "native_bridge": self.call("shell", "getprop", "ro.dalvik.vm.native.bridge"),
            "display": self.call("shell", "wm", "size"),
            "density": self.call("shell", "wm", "density"),
            "package": PACKAGE, "installed": installed,
            "version_name": version.group(1) if version else None,
            "version_code": int(code.group(1)) if code else None,
            "foreground_package": self.foreground_package(),
            "structured_observer_verified": False,
            "live_model_placement_verified": False,
        }

    def capture(self, destination: Path):
        # Avoid collecting Google login screens, other apps or stale device identities.
        current = info(self.index, self.name,getattr(self,'directory',None))
        if current.get("adb_port") != self.identity.get("adb_port"):
            raise RuntimeError("Device endpoint changed")
        if self.foreground_package() != PACKAGE:
            raise RuntimeError("Official game is not foreground; no screenshot saved")
        started = time.monotonic_ns()
        png = self.call("exec-out", "screencap", "-p", binary=True)
        ended = time.monotonic_ns()
        if self.foreground_package() != PACKAGE:
            raise RuntimeError("Foreground changed during capture; no screenshot saved")
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) < 24:
            raise RuntimeError("Capture is not a PNG")
        width, height = struct.unpack(">II", png[16:24])
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(png)
        record = {"serial": self.serial, "package": PACKAGE, "path": str(destination),
                  "sha256": hashlib.sha256(png).hexdigest(), "width": width, "height": height,
                  "capture_started_ns": started, "capture_ended_ns": ended,
                  "capture_ms": (ended-started)/1e6, "state_decoded": False}
        destination.with_suffix(".json").write_text(json.dumps(record, indent=2), encoding="utf-8")
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, default=7)
    parser.add_argument("--name", default="RoyalMind-Official")
    parser.add_argument("--out", type=Path, default=Path("runtime/doctor.json"))
    parser.add_argument("--capture", type=Path)
    args = parser.parse_args()
    dev = Device(args.index, args.name)
    report = dev.doctor()
    if args.capture:
        report["capture"] = dev.capture(args.capture)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()


class PersistentShell:
    """One long-lived ``adb shell`` (a root one with ``root``), so a command does not pay for starting
    adb.exe (and su) each time. Commands run in the order written. ``run`` waits for its own end marker
    and returns (exit status, output); ``send`` writes a command and does not wait (its output is
    discarded). A timeout or a dead shell closes it: callers fall back to one-off calls."""

    def __init__(self, adb, serial, root=False, timeout=5.0, popen=None, direct_root=False):
        import os, queue, threading
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        popen_kwargs = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
        if IS_WINDOWS or popen is not None:
            popen_kwargs['creationflags'] = flags
        self.proc = (popen or subprocess.Popen)([str(adb), '-s', serial, 'shell'], **popen_kwargs)
        self.lines = queue.Queue()
        self.lock = threading.Lock()
        self.count = 0
        self.closed = False
        threading.Thread(target=self._read, daemon=True, name='adb-shell-reader').start()
        if root and not direct_root:
            self._write('su\n')
        status, text = self.run('id -u', timeout)
        uid = text.strip().splitlines()[-1:] if text.strip() else []
        if status != 0 or (root and uid != ['0']):
            self.close()
            raise RuntimeError('persistent root shell not available' if root else 'persistent shell not available')

    def _read(self):
        try:
            for raw in iter(self.proc.stdout.readline, b''):
                self.lines.put(raw.decode('utf-8', errors='replace').rstrip('\r\n'))
        finally:
            self.lines.put(None)

    def _write(self, text):
        if self.closed or self.proc.poll() is not None:
            self.closed = True
            raise RuntimeError('persistent shell closed')
        self.proc.stdin.write(text.encode())
        self.proc.stdin.flush()

    def run(self, command, timeout=2.0):
        import queue
        with self.lock:
            self.count += 1
            marker = f'__RM_END_{self.count}__'
            self._write(f'{command}; echo {marker}$?\n')
            out = []
            deadline = time.monotonic() + timeout
            while True:
                left = deadline - time.monotonic()
                try:
                    line = self.lines.get(timeout=max(left, 0.001))
                except queue.Empty:
                    self.close()
                    raise subprocess.TimeoutExpired(command, timeout)
                if line is None:
                    self.closed = True
                    raise RuntimeError('persistent shell closed')
                if line.startswith(marker):
                    return int(line[len(marker):] or 0), '\n'.join(out)
                if line.startswith('__RM_END_'):
                    continue          # a marker of an abandoned earlier command
                out.append(line)

    def send(self, command):
        with self.lock:
            self._write(f'{command} >/dev/null 2>&1\n')

    def close(self):
        self.closed = True
        try:
            self.proc.kill()
        except Exception:
            pass


class FastIO:
    """Quick game I/O for one battle: a shell for taps, a root shell for the observer, and a watcher
    that keeps the foreground package fresh in the background (a ``dumpsys window`` costs hundreds of
    milliseconds, so it is no longer run before every input). Any part that cannot start is None and
    its callers use the one-off calls as before."""

    def __init__(self, device, watch_every=0.4, enable_taps=True, enable_root=True):
        import threading
        self.device = device
        self.errors = {}
        self.enable_taps = enable_taps
        self.tap_reopens = 0
        self._reopening = False
        self.taps = self._open(False, 'taps') if enable_taps else None
        self.root = self._open(True, 'root') if enable_root else None
        self.foreground = (None, 0.0)
        self.watch_every = watch_every
        self.stopping = False
        self.watcher_shell = self._open(False, 'watch')
        if self.watcher_shell is not None:
            threading.Thread(target=self._watch, daemon=True, name='foreground-watch').start()

    def _open(self, root, name):
        try:
            direct = bool(root and getattr(self.device, '_direct_root', False))
            return PersistentShell(self.device.adb, self.device.serial, root=root, direct_root=direct)
        except Exception as error:
            self.errors[name] = str(error) or type(error).__name__
            return None

    def _watch(self):
        while not self.stopping:
            try:
                status, text = self.watcher_shell.run('dumpsys window | grep -m1 mCurrentFocus=', timeout=3)
                match = re.search(r"\bu\d+\s+([\w.]+)/", text)
                self.foreground = (match.group(1) if match else None, time.monotonic())
            except Exception as error:
                self.errors['watch'] = str(error) or type(error).__name__
                self.watcher_shell = None
                return
            time.sleep(self.watch_every)

    def foreground_package(self, max_age=1.0):
        """The foreground package, from the watcher when its reading is fresh, else asked now."""
        package, at = self.foreground
        if self.watcher_shell is not None and time.monotonic() - at <= max_age:
            return package
        return self.device.foreground_package()

    TAP_REOPEN_LIMIT = 3   # new tap shells per battle after the first one is lost

    def _lose_taps(self, error):
        """The tap shell failed or timed out (and was killed): drop it, use one-off taps meanwhile, and open a new
        one off the play loop, so later taps do not each pay for a whole adb.exe call."""
        self.errors['taps'] = str(error) or type(error).__name__
        self.taps = None
        if (not getattr(self, 'enable_taps', True) or getattr(self, 'stopping', False) or getattr(self, '_reopening', False)
                or getattr(self, 'tap_reopens', 0) >= self.TAP_REOPEN_LIMIT):
            return
        import threading
        self.tap_reopens = getattr(self, 'tap_reopens', 0) + 1
        self._reopening = True

        def reopen():
            try:
                shell = self._open(False, 'taps')
                self._reopening = False   # before the swap, so a new shell that dies at once can be replaced too
                if shell is not None:
                    if getattr(self, 'stopping', False) or self.taps is not None:
                        shell.close()
                    else:
                        self.taps = shell
                        if getattr(self, 'stopping', False):   # close() ran meanwhile
                            shell.close()
            finally:
                self._reopening = False
        threading.Thread(target=reopen, daemon=True, name='adb-tap-shell-reopen').start()

    # 0 = `input tap` (down and up in the same instant). Above 0, each tap is a held press of this many ms instead
    # (`input swipe x y x y ms`, no movement): set per session for emulators that lose instant taps (memory_play.HELD_TAP_*).
    press_ms = 0

    def tap(self, x, y):
        press = int(getattr(self, 'press_ms', 0) or 0)
        args = ('swipe', str(int(x)), str(int(y)), str(int(x)), str(int(y)), str(press)) if press > 0 else ('tap', str(int(x)), str(int(y)))
        if self.taps is not None and not self.taps.closed:
            try:
                self.taps.send('input ' + ' '.join(args))
                return 'persistent'
            except Exception as error:
                self._lose_taps(error)
        self.device.call('shell', 'input', *args)
        return 'one-off'

    def drain(self, timeout=1.5):
        """Wait until every tap already written to the tap shell has run. Returns the seconds waited, or None
        when there is no tap shell (one-off taps already ran before tap() returned). Taps are sent without
        waiting, so on a slow device they can still be queued here when the next play starts."""
        if self.taps is None or self.taps.closed:
            return None
        started = time.monotonic()
        try:
            self.taps.run('true', timeout=timeout)
        except Exception as error:
            self._lose_taps(error)
        return time.monotonic() - started

    def swipe(self, x1, y1, x2, y2, duration_ms=200, timeout=None):
        """One drag gesture, run to completion before returning (unlike tap). The wait is bounded to the gesture
        plus 1.8 s (2 s for a 200 ms drag; starting `input` alone can take most of a second on a slow emulator): a slower shell is dropped and replaced, never waited on."""
        if timeout is None:
            timeout = int(duration_ms) / 1000 + 1.8
        command = f'input swipe {int(x1)} {int(y1)} {int(x2)} {int(y2)} {int(duration_ms)}'
        proc = getattr(self.taps, 'proc', None) if self.taps is not None else None
        try:
            if proc is not None and proc.poll() is not None:   # the shell already died: it cannot run anything
                self._lose_taps(RuntimeError('persistent shell closed'))
        except Exception:
            pass
        if self.taps is not None and not self.taps.closed:
            try:
                self.taps.run(command, timeout=timeout)
                return 'persistent-sync'
            except Exception as error:
                self._lose_taps(error)
                # The command may already have run: never send a second gesture for it.
                return 'persistent-timeout'
        self.device.call('shell', 'input', 'swipe', str(int(x1)), str(int(y1)), str(int(x2)), str(int(y2)), str(int(duration_ms)))
        return 'one-off'

    def status(self):
        return dict(taps=self.taps is not None and not self.taps.closed, root=self.root is not None and not self.root.closed,
                    watch=self.watcher_shell is not None, errors=dict(self.errors))

    def close(self):
        self.stopping = True
        for shell in (self.taps, self.root, self.watcher_shell):
            if shell is not None:
                shell.close()
