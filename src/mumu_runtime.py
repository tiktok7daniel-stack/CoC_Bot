"""Shared Windows MuMu discovery and instance routing for setup and the bot."""
import ipaddress
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time

_NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
_QT_VARS = ("QT_QPA_PLATFORM", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QTWEBENGINE_CHROMIUM_FLAGS")


def external_env():
    """Environment for MuMuManager and other emulator tools, which are Qt programs themselves: without our Qt
    settings (e.g. QT_QPA_PLATFORM=offscreen in tests), else they stop with "no Qt platform plugin" dialogs."""
    return {k: v for k, v in os.environ.items() if k not in _QT_VARS}


def find_manager(configured=""):
    explicit = str(configured or os.environ.get("MUMU_MANAGER_PATH", "")).strip().strip('"')
    roots = [Path(explicit)] if explicit else []
    if sys.platform != "win32":
        return None
    installed = shutil.which("MuMuManager.exe")
    if installed:
        roots.append(Path(installed))
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if base := os.environ.get(name):
            root = Path(base)
            for parent in (root, root / "Netease", root / "Programs", root / "Programs/Netease"):
                roots.append(parent / "MuMuPlayer")
                # Official regional/versioned install folders, including MuMuPlayerGlobal-12.0.
                try:
                    roots.extend(sorted(parent.glob("MuMuPlayer*")))
                except OSError:
                    pass
    if path := _manager_from(roots):
        return path
    roots.clear()
    import winreg
    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, uninstall, access=winreg.KEY_READ | view) as key:
                    for idx in range(winreg.QueryInfoKey(key)[0]):
                        with winreg.OpenKey(key, winreg.EnumKey(key, idx)) as entry:
                            try:
                                name, _ = winreg.QueryValueEx(entry, "DisplayName")
                                if "mumu" not in name.casefold():
                                    continue
                                for field in ("InstallLocation", "DisplayIcon"):
                                    try:
                                        location, _ = winreg.QueryValueEx(entry, field)
                                    except OSError:
                                        continue
                                    if location:
                                        location = os.path.expandvars(str(location)).strip()
                                        if field == "DisplayIcon":
                                            location = re.sub(r",\s*-?\d+$", "", location)
                                        roots.append(Path(location.strip('"')))
                            except (OSError, AttributeError):
                                continue
            except OSError:
                continue
    return _manager_from(roots)


def _manager_from(roots):
    for root in roots:
        candidates = [root, root / "MuMuManager.exe", root / "nx_main/MuMuManager.exe"]
        if root.suffix.lower() == ".exe":
            candidates.extend((root.with_name("MuMuManager.exe"),
                               root.parent / "nx_main/MuMuManager.exe"))
        for path in candidates:
            if path.name.casefold() == "mumumanager.exe" and path.is_file():
                return path
    return None


def adb_address(info):
    """Use only the current address reported by MuMu for the selected instance."""
    port = info.get("adb_port")
    try:
        if type(port) not in (int, str) or not str(port).isdecimal() or not 1 <= int(port) <= 65535:
            return None
        host = ipaddress.ip_address(info.get("adb_host_ip") or "127.0.0.1")
        if not host.is_loopback:
            return None
    except ValueError:
        return None
    return f"[{host}]:{port}" if host.version == 6 else f"{host}:{port}"


class MuMuRuntime:
    def __init__(self, manager):
        self.manager = Path(manager)

    @property
    def adb(self):
        for path in (self.manager.with_name("adb.exe"), self.manager.parent.parent / "adb/adb.exe"):
            if path.is_file():
                return str(path)
        return shutil.which("adb")

    def command(self, *args):
        process = subprocess.run([str(self.manager), *map(str, args)], capture_output=True,
                                 encoding="utf-8-sig", errors="replace", timeout=15, env=external_env(), **_NO_WINDOW)
        if process.returncode:
            raise RuntimeError(f"MuMuManager {' '.join(map(str, args))} failed: {process.stderr.strip() or process.stdout.strip()}")
        try:
            result = json.loads(process.stdout)
        except ValueError as exc:
            raise RuntimeError(f"MuMuManager did not return JSON for {args[0]}") from exc
        if not isinstance(result, dict):
            raise RuntimeError(f"MuMuManager returned an unexpected {args[0]} response")
        if result.get("errcode", result.get("error_code", 0)) not in (0, "0", None):
            raise RuntimeError(result.get("errmsg") or f"MuMuManager error: {result}")
        return result

    def instances(self):
        result = self.command("info", "--vmindex", "all")
        return [dict(row, index=str(row.get("index", key))) for key, row in result.items()
                if isinstance(row, dict) and str(row.get("index", key)).isdecimal()]

    def info(self, index):
        if not str(index).isdecimal():
            raise ValueError(f"Invalid MuMu instance index: {index}")
        return self.command("info", "--vmindex", index)

    def launch(self, index):
        if not self.info(index).get("is_process_started"):
            self.command("control", "--vmindex", index, "launch")

    def wait_address(self, index, timeout=60):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            info = self.info(index)
            address = adb_address(info)
            if info.get("is_android_started") and address:
                return address
            time.sleep(.5)
        raise RuntimeError(f"MuMu instance {index} did not report a ready ADB endpoint.")


def choose_instance(instances, account, linked=None):
    if linked is not None and str(linked) != "":
        return next((row for row in instances if str(row["index"]) == str(linked)), None)
    matches = [row for row in instances if row.get("name") == account]
    if len(matches) == 1:
        return matches[0]
    return instances[0] if len(instances) == 1 else None


ROYALE_PACKAGE = "com.supercell.clashroyale"


def royale_activity(shell):
    result = shell("cmd package resolve-activity --brief -a android.intent.action.MAIN "
                   f"-c android.intent.category.LAUNCHER {ROYALE_PACKAGE}")
    for line in result.splitlines():
        if re.fullmatch(r"com\.supercell\.clashroyale/[A-Za-z0-9_$.]+", line.strip()):
            return line.strip()
    return None
