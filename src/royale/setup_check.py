"""Setup checks for the Setup page (Crownlab 8.0): is everything in place for Crownlab to play, on every emulator here.

Read-only. Nothing on the emulator or in the game is changed: the checks read process lists, the emulators' own
consoles (LDPlayer ldconsole, MuMu manager, BlueStacks config, through ``gui_server.emu_setup``), ``adb get-state``,
``getprop``, ``wm size`` / ``wm density``, ``pm list packages``, ``dumpsys package``, ``pidof`` and one screenshot.
No tap, no setting written, no game memory.

``run(account)`` -> {"steps": [six device steps], "devices": [every emulator copy], "chosen": the copy Play uses,
"installed": [emulators found], "checked_at"}. The page adds "Your deck" and "Readiness" from the app state it
already has (the chosen deck lives in the page, the model state in the pushed state).
"""
import base64
import re
import subprocess
import time

GAME = "com.supercell.clashroyale"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SIZE = (720, 1280, 240)                                       # the screen the vision is made for (portrait 9:16)
MIN_ANDROID = 7


def _out(cmd, timeout=10, binary=False):
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW, text=not binary)
        return r.stdout
    except (OSError, subprocess.SubprocessError):
        return b"" if binary else ""


def _chosen(app, account, rows):
    """The copy Play uses, by the same rule as the app (qt_ui.components.emulator_picker remembered / configured): the
    copy the account's settings link to in its Clash Royale emulator. None when the account has none."""
    from settings import emulator_links_for
    emulator = app.get("royale_emulator")
    index = str(emulator_links_for(app, True).get(account, "")) if account and emulator else ""
    pick = {"emulator": emulator, "index": index} if index else None
    if not pick:
        return None
    return next((r for r in rows if r["emulator"] == pick["emulator"] and str(r["index"]) == str(pick["index"])),
                None)


def png_size(data):
    """(width, height) of PNG bytes, or None."""
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def display_ok(w, h):
    """Portrait 9:16 (the vision's shape), any size from 540 wide."""
    return bool(w and h and w < h and w >= 540 and abs(h / w - 16 / 9) < 0.03)


def game_focused(shell):
    return any("mCurrentFocus=" in line and f" {GAME}/" in line
               for line in shell("dumpsys window").splitlines())


def probe(adb, addr, *, preview=False):
    """What one running copy answers: Android version, screen, game installed/version/open, a screenshot."""
    shell = lambda cmd, t=8: _out([adb, "-s", addr, "shell", cmd], t)
    row = {"android": shell("getprop ro.build.version.release").strip() or None}
    sizes = re.findall(r"(\d+)x(\d+)", shell("wm size"))
    row["size"] = list(map(int, sizes[-1])) if sizes else None
    dpi = re.findall(r"(\d+)", shell("wm density"))
    row["dpi"] = int(dpi[-1]) if dpi else None
    row["royale"] = GAME in shell(f"pm list packages {GAME}")
    if row["royale"]:
        text = shell(f"dumpsys package {GAME}", 12)
        name = re.search(r"versionName=(\S+)", text)
        row["game_version"] = name.group(1) if name else None
        row["game_open"] = bool(re.fullmatch(r"\d+(?:\s+\d+)*", shell(f"pidof {GAME}").strip()))
    else:
        row["game_version"], row["game_open"] = None, False
    focused = preview and row["game_open"] and game_focused(shell)
    started = time.perf_counter()
    image = _out([adb, "-s", addr, "exec-out", "screencap", "-p"], 15, binary=True)
    shot = png_size(image)
    row["screenshot"] = {"ok": bool(shot), "size": list(shot) if shot else None,
                         "ms": round((time.perf_counter() - started) * 1000)}
    if focused and shot and display_ok(*shot) and list(shot) == row["size"] and game_focused(shell):
        row["preview"] = {"source": "ADB screenshot", "size": list(shot),
                          "url": "data:image/png;base64," + base64.b64encode(image).decode("ascii")}
    return row


def _step(key, title, state, summary, detail="", **extra):
    return {"key": key, "title": title, "state": state, "summary": summary, "detail": detail, **extra}


def run(account="", *, preview=False):
    import settings
    from gui_server import emu_setup as E
    app = settings.load_app()

    installed = []
    for emu in E.EMULATORS:
        try:
            console, copies = E.copies({**app, "emulator": emu})
        except Exception as e:                      # an emulator's console that does not answer: said, not hidden
            installed.append({"emulator": emu, "name": E.EMULATOR_NAMES[emu], "copies": 0, "error": str(e)})
            continue
        if console or copies:
            installed.append({"emulator": emu, "name": E.EMULATOR_NAMES[emu], "copies": len(copies)})
    rows = E.detect_all(app, account or None) if any(i["copies"] for i in installed) else []
    chosen = _chosen(app, account, rows)
    adbs = {}
    for row in rows:
        if row["adb"] == "device":
            profile = {**app, "emulator": row["emulator"]}
            if row["emulator"] not in adbs:
                console, _ = E.copies(profile)
                adbs[row["emulator"]] = E.adb_exe(profile, console)
            row.update(probe(adbs[row["emulator"]], row["address"], preview=preview and row is chosen))
    for row in rows:
        row["size"] = list(row["size"]) if row.get("size") else None
        row["chosen"] = bool(chosen is row)
        row["ok"] = bool(row["adb"] == "device" and row.get("royale") and display_ok(*(row.get("size") or (0, 0))))

    names = ", ".join(f"{i['name']} ({i['copies']} {'copy' if i['copies'] == 1 else 'copies'})" for i in installed)
    steps = [_step("emulator", "Emulator", "pass" if installed else "todo",
                   f"Found: {names}." if installed else "No LDPlayer, MuMu Player or BlueStacks found on this PC.",
                   "Crownlab plays through LDPlayer, MuMu Player or BlueStacks. Install one, make a copy for Clash "
                   "Royale, then check again.")]
    live = chosen if chosen and chosen["adb"] == "device" else None
    if not rows:
        dev = _step("device", "Emulator for play", "todo", "No emulator copy found.",
                    "Make a copy in your emulator, start it, then check again.")
    elif chosen is None:
        dev = _step("device", "Emulator for play", "todo", "No copy is chosen for play yet.",
                    "Start the copy you want Crownlab to play on, then choose it.")
    elif live is None:
        dev = _step("device", "Emulator for play", "todo", f"{chosen['name']} {chosen['title']} is not running.",
                    "Start that copy in its emulator, then check again.")
    else:
        dev = _step("device", "Emulator for play", "pass", f"{chosen['name']} {chosen['title']} answers on ADB.",
                    f"Address {chosen['address']}.")
    steps.append(dev)

    def need(key, title):
        return _step(key, title, "wait", "Waiting for the emulator.", "This check runs on the copy chosen for play.")

    if live is None:
        steps += [need("android", "Android"), need("display", "Screen"), need("game", "Clash Royale")]
    else:
        version = live.get("android")
        major = int(re.match(r"\d+", version).group()) if version and re.match(r"\d+", version) else None
        steps.append(_step("android", "Android", "pass" if major and major >= MIN_ANDROID else "fail",
                           f"Android {version}." if version else "Android version not read.",
                           f"Crownlab needs Android {MIN_ANDROID} or newer."))
        w, h = live.get("size") or (None, None)
        good = display_ok(w, h)
        steps.append(_step("display", "Screen", "pass" if good else "fail",
                           f"{w} × {h} · {live.get('dpi') or '–'} DPI." if w else "Screen size not read.",
                           "Portrait 9:16, like the phone game. Recommended: "
                           f"{SIZE[0]} × {SIZE[1]} at {SIZE[2]} DPI." + ("" if good else
                           " Change it in the emulator display settings (Crownlab does not change it).")))
        if not live.get("royale"):
            steps.append(_step("game", "Clash Royale", "todo", "Clash Royale is not installed on this copy.",
                               "Install it from Google Play inside the emulator and sign in yourself."))
        else:
            steps.append(_step("game", "Clash Royale", "pass" if live.get("game_open") else "todo",
                               f"Installed{', version ' + live['game_version'] if live.get('game_version') else ''}"
                               f"{' and open' if live.get('game_open') else ', not open'}.",
                               "Open the game in the emulator and wait for the main screen.",
                               version=live.get("game_version")))

    # Observer helpers: screenshot capture (device-bound) + memory modules (host-side)
    try:
        from royale import memory_runtime
        caps = memory_runtime.capabilities()
        mods = caps.get("modules", {})
        ready_mods = sum(1 for v in mods.values() if v)
        total_mods = len(mods)
        n_helpers = len(caps.get("helpers", []))
        has_key = {"royalmind_memory_probe", "royalmind_combat_probe"}.issubset(set(caps.get("helpers", [])))
        mem_ok = ready_mods == total_mods and has_key
        mem_part = f"{ready_mods}/{total_mods} modules · {n_helpers} helpers"
        if not has_key:
            mem_part += " · key helpers missing"
    except Exception:
        mem_ok = False
        mem_part = "memory check failed"
        ready_mods = total_mods = n_helpers = 0
        has_key = False

    if live is None:
        obs_state = "wait" if mem_ok else "fail"
        obs_sum = (f"Memory modules ready ({mem_part}). Waiting for emulator screenshot." if mem_ok
                   else f"Memory incomplete ({mem_part}). Start the emulator to run all checks.")
        obs_detail = "Screenshot capture runs on the connected emulator; memory modules run on this PC."
    else:
        shot = live.get("screenshot") or {}
        same = shot.get("size") and live.get("size") and sorted(shot["size"]) == sorted(live["size"])
        screen_ok = bool(shot.get("ok") and same)
        obs_state = "pass" if screen_ok and mem_ok else "fail"
        screen_part = (f"Screenshot {shot.get('ms')} ms" if shot.get("ok") else "Screenshot failed")
        obs_sum = f"{screen_part} · {mem_part}."
        if shot.get("ok") and not same:
            obs_sum += " Size mismatch."
        obs_detail = ("Screenshot capture and bundled module files are checked; a live memory attachment is not verified here. "
                      "Portrait 9:16 display required for screenshot. "
                      "Memory modules run on this PC and are needed for memory observer mode.")
    steps.append(_step("observer", "Observer helpers", obs_state, obs_sum, obs_detail))

    return {"steps": steps, "devices": rows, "installed": installed,
            "preview": chosen.pop("preview", None) if chosen else None,
            "chosen": {k: chosen[k] for k in ("emulator", "name", "index", "title")} if chosen else None,
            "checked_at": time.strftime("%H:%M:%S")}
