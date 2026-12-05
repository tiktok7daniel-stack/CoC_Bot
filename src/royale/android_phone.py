"""Authorized physical Android capture for the read-only Royale viewer."""
from functools import partial
import ipaddress
from pathlib import Path
import re
import subprocess
import time

from royale.mumu_capture import scrcpy_executable, scrcpy_frames


def adb_executable():
    scrcpy = scrcpy_executable()
    if not scrcpy:
        raise FileNotFoundError("scrcpy 4.1 is required for Android Phone USB")
    adb = Path(scrcpy).with_name("adb.exe")
    if not adb.is_file():
        raise FileNotFoundError(f"ADB was not found beside scrcpy: {adb}")
    return adb


def adb_output(adb, *args):
    return subprocess.check_output(
        [str(adb), *args], timeout=5, stdin=subprocess.DEVNULL, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).decode("utf-8", "replace")


def authorized_usb_rows(output, *, status="device"):
    """List physical USB candidates with the specified ADB authorization status."""
    devices = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) < 2:
            continue
        serial, state = fields[:2]
        if (state != status or serial.lower().startswith("emulator")
                or "._adb-tls-" in serial or not re.fullmatch(r"[A-Za-z0-9._-]+", serial)):
            continue
        devices[serial] = next((field[6:].replace("_", " ") for field in fields[2:]
                                if field.startswith("model:")), "Android")
    return devices


def usb_devices(adb=None):
    return authorized_usb_rows(adb_output(adb or adb_executable(), "devices", "-l"))


def authorized_wifi_rows(output):
    """Only TLS transports already authenticated by Android wireless debugging."""
    devices = {}
    for line in output.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[1] == "device" and re.fullmatch(
                r"adb-[A-Za-z0-9._-]+\._adb-tls-connect\._tcp\.?", fields[0]):
            devices[fields[0]] = next((field[6:].replace("_", " ") for field in fields[2:]
                                       if field.startswith("model:")), "Android")
    return devices


def wifi_devices(adb=None):
    return authorized_wifi_rows(adb_output(adb or adb_executable(), "devices", "-l"))


def pair_endpoint(value):
    match = re.fullmatch(r"(?:\[([0-9a-fA-F:]+)\]|([0-9.]+)):(\d{1,5})", value.strip())
    if not match:
        raise ValueError("Enter the local IP and pairing port displayed on the phone")
    address = ipaddress.ip_address(match[1] or match[2])
    port = int(match[3])
    if not address.is_private or address.is_loopback or address.is_unspecified or not 1 <= port <= 65535:
        raise ValueError("Pairing requires a local Android address and its displayed port")
    return f"[{address}]:{port}" if address.version == 6 else f"{address}:{port}"


def pair_wifi(endpoint, code):
    address = pair_endpoint(endpoint)
    if not re.fullmatch(r"[0-9]{6}", code):
        raise ValueError("Enter the six-digit Android pairing code")
    try:
        result = subprocess.run(
            [str(adb_executable()), "pair", address], input=code + "\n", text=True, capture_output=True,
            timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(
            "Android Wi-Fi pairing timed out. Use a Wi-Fi network that lets the PC reach "
            "the phone, and keep the pairing dialog open."
        ) from error
    if result.returncode or "Successfully paired" not in result.stdout:
        raise RuntimeError("Pairing failed. Open a new pairing code on the phone and try again.")


def select_usb(devices, selected=""):
    if selected:
        if selected not in devices:
            raise ConnectionError("Selected Android USB phone is disconnected or not authorized")
        return selected
    if len(devices) != 1:
        raise ConnectionError("Select exactly one authorized Android USB phone in Settings")
    return next(iter(devices))


def wireless_identity(serial):
    return serial.split("._adb-tls-connect", 1)[0].rsplit("-", 1)[0]


def select_wifi(devices, selected=""):
    if selected in devices:
        return selected
    if selected:
        # ADB's mDNS name includes the phone serial before the random service suffix.
        identity = wireless_identity(selected)
        matches = [serial for serial in devices if wireless_identity(serial) == identity]
        if len(matches) == 1:
            return matches[0]
        raise ConnectionError("Selected paired Android Wi-Fi phone is unavailable")
    if len(devices) != 1:
        raise ConnectionError("Select exactly one paired Android Wi-Fi phone in Settings")
    return next(iter(devices))


def display_geometry(size_text, density_text, window_text):
    sizes = dict(re.findall(r"(Physical|Override) size:\s*(\d+x\d+)", size_text))
    densities = dict(re.findall(r"(Physical|Override) density:\s*(\d+)", density_text))
    rotation = re.search(r"mCurrentRotation=ROTATION_(0|90|180|270)\b", window_text)
    bounds = re.search(r"mAppBounds=Rect\((\d+), (\d+) - (\d+), (\d+)\)", window_text)
    viewport = sizes.get("Override") or sizes.get("Physical")
    dpi = densities.get("Override") or densities.get("Physical")
    edges = re.findall(
        r"type=(?:navigationBars|statusBars|displayCutout) frame=\[(\d+),(\d+)\]\[(\d+),(\d+)\]"
        r" visible=true[^\n]*?sideHint=(LEFT|TOP|RIGHT|BOTTOM)", window_text)
    return {"size": tuple(map(int, viewport.split("x"))) if viewport else None,
            "density": int(dpi) if dpi else None, "rotation": int(rotation[1]) if rotation else None,
            "app_bounds": tuple(map(int, bounds.groups())) if bounds else None,
            "visible_insets": [(int(x0), int(y0), int(x1), int(y1), side) for x0,y0,x1,y1,side in edges]}


def phone_info(adb, serial, name, *, require_game=True):
    def shell(*words):
        return adb_output(adb, "-s", serial, "shell", *words)

    if shell("getprop", "ro.kernel.qemu").strip() == "1" or shell("getprop", "ro.boot.qemu").strip() == "1":
        raise RuntimeError("The selected transport is an emulator, not a physical Android phone")
    if require_game:
        package = shell("cmd", "package", "list", "packages", "--show-versioncode", "-i", "com.supercell.clashroyale")
        if not re.search(r"^package:com\.supercell\.clashroyale(?:\s|$)", package, re.M):
            raise RuntimeError("Official Clash Royale is not installed on the selected phone")
    window = shell("dumpsys", "window", "displays")
    info = display_geometry(shell("wm", "size"), shell("wm", "density"), window)
    info.update(model=shell("getprop", "ro.product.model").strip() or name,
                android=shell("getprop", "ro.build.version.release").strip(), serial=serial)
    return info


def emulator_info(adb, address, identity):
    """The same display facts as phone_info for an emulator copy (MuMu / LDPlayer / BlueStacks) on its own ADB:
    size, density, the game's rectangle - plus the identity its Live stream carries, so a session stays bound to it."""
    def shell(*words):
        return adb_output(adb, "-s", address, "shell", *words)

    package = shell("cmd", "package", "list", "packages", "-i", "com.supercell.clashroyale")
    if not re.search(r"^package:com\.supercell\.clashroyale(?:\s|$)", package, re.M):
        raise RuntimeError(f"Official Clash Royale is not installed on {identity[0]} copy {identity[2]}")
    info = display_geometry(shell("wm", "size"), shell("wm", "density"), shell("dumpsys", "window", "displays"))
    info.update(model=f"{identity[0]} {identity[2]}", android=shell("getprop", "ro.build.version.release").strip(),
                serial=address, identity=identity, adb=str(adb))
    return info


def selected_phone(adb, transport, selected):
    if transport == "usb":
        devices = usb_devices(adb)
        return select_usb(devices, selected), devices
    if transport == "wifi":
        devices = wifi_devices(adb)
        return select_wifi(devices, selected), devices
    raise ValueError("Unknown physical Android transport")


def launch_royale(transport, selected=""):
    """Open the official activity on the selected authorized phone without injecting input."""
    from royale.game import ACT

    adb = adb_executable()
    serial, devices = selected_phone(adb, transport, selected)
    info = phone_info(adb, serial, devices[serial])
    result = adb_output(adb, "-s", serial, "shell", "am", "start", "-n", ACT)
    if "Error" in result or "Exception" in result:
        raise RuntimeError(result.strip())
    return info


def capture_phone(transport, selected, stop, update, *, max_size=2688, max_fps=30):
    """Reconnect only to the authorized physical source selected for this session."""
    adb = adb_executable()
    stream = partial(scrcpy_frames, scrcpy_executable(), adb, max_fps=max_fps)
    label = "USB" if transport == "usb" else "Wi-Fi"
    serial = selected
    while not stop.is_set():
        try:
            serial, devices = selected_phone(adb, transport, serial)
            info = phone_info(adb, serial, devices[serial])
            info["transport"] = transport
            info["identity"] = serial if transport == "usb" else wireless_identity(serial)
            identity = {key: info[key] for key in ("transport", "identity")}
            previous_size = None
            for bgr, _, _, received in stream(serial, max_size, 1 / max_fps, stop, update, None):
                height, width = bgr.shape[:2]
                size = width, height
                if previous_size is not None and previous_size != size:
                    info = {**phone_info(adb, serial, devices[serial], require_game=False), **identity}
                previous_size = size
                yield bgr, received, info, "portrait" if width < height else "landscape"
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            update(f"{label} · {error}")
        stop.wait(.6)


def viewport_bounds(info, width, height):
    """Project Android's app rectangle to frame pixels, leaving the full image in the viewer."""
    size = info.get("size")
    bounds = info.get("app_bounds")
    if not size or not bounds:
        return 0, 0, width, height
    screen_w, screen_h = size
    if (screen_w < screen_h) != (width < height):
        return 0, 0, width, height
    x0, y0, x1, y1 = bounds
    for left, top, right, bottom, side in info.get("visible_insets", ()):
        if side == "LEFT" and left == 0:
            x0 = max(x0, right)
        elif side == "TOP" and top == 0:
            y0 = max(y0, bottom)
        elif side == "RIGHT" and right == screen_w:
            x1 = min(x1, left)
        elif side == "BOTTOM" and bottom == screen_h:
            y1 = min(y1, top)
    if not (0 <= x0 < x1 <= screen_w and 0 <= y0 < y1 <= screen_h):
        return 0, 0, width, height
    return (round(x0 * width / screen_w), round(y0 * height / screen_h),
            round(x1 * width / screen_w), round(y1 * height / screen_h))


def phone_arena(info, width, height):
    """Clash-AI's normalized phone detector crop, sited inside the Android viewport."""
    x0, y0, x1, y1 = viewport_bounds(info, width, height)
    w, h = x1 - x0, y1 - y0
    return x0 + .020 * w, y0 + .035 * h, x0 + .980 * w, y0 + .719 * h
