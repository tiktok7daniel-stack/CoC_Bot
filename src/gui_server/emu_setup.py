"""
Start-up checks for the setup screen: which emulator copies exist, which bot account is linked
to which copy, and for each account whether the emulator is running, ADB is connected, the
resolution is 1920x1080 and the game is open. Also the actions behind the screen's buttons.
Light-weight on purpose (runs in the GUI server process, no utils import).
"""
import json, os, re, sys, time, shutil, subprocess
from pathlib import Path

from mumu_runtime import MuMuRuntime, adb_address as mumu_address, find_manager, royale_activity

GAME = "com.supercell.clashofclans"
KW = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}

LD_DIRS = [r"C:\LDPlayer\LDPlayer9", r"D:\LDPlayer\LDPlayer9", r"E:\LDPlayer\LDPlayer9",
           r"C:\LDPlayer\LDPlayer4.0", r"D:\LDPlayer\LDPlayer4.0",
           r"C:\Program Files\LDPlayer\LDPlayer9", r"C:\Program Files\ldplayer9box", r"D:\LDPlayer", r"C:\LDPlayer"]

def _run(cmd, timeout=20):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, **KW)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"error: {e}"

# ---------------------------------------------------------------- LDPlayer

def ld_console(app):
    custom = str(app.get("ldplayer_path", "") or "").strip().strip('"')
    cands = []
    if custom:
        p = Path(custom)
        cands += ([p] if p.suffix.lower() == ".exe" else []) + [p / "ldconsole.exe", p / "dnconsole.exe", p.parent / "ldconsole.exe"]
    for d in LD_DIRS: cands += [Path(d) / "ldconsole.exe", Path(d) / "dnconsole.exe"]
    for c in cands:
        try:
            if c.is_file(): return str(c)
        except OSError:
            continue
    return None

def parse_list2(text):
    """ldconsole list2 -> [{index, title, running, pid, width, height}]"""
    out = []
    for line in text.splitlines():
        c = line.strip().split(",")
        if len(c) < 6 or not c[0].strip().isdigit(): continue
        num = lambda i: int(c[i]) if len(c) > i and c[i].strip().lstrip("-").isdigit() else None
        out.append({"index": int(c[0]), "title": c[1], "running": c[4].strip() == "1", "pid": num(5),
                    "width": num(7), "height": num(8), "dpi": num(9),
                    "top": num(2), "render": num(3)})         # its window, and the game's picture inside it
    return out

def ld_instances(console):
    return parse_list2(_run([console, "list2"])) if console else []

def ld_config(console, index):
    """LDPlayer keeps each copy's settings in vms/config/leidian<index>.config (JSON)."""
    if not console: return None
    for base in (Path(console).parent, Path(console).parent.parent):
        p = base / "vms" / "config" / f"leidian{index}.config"
        if p.exists(): return p
    return None

def ld_adb_debug(console, index):
    """Is "ADB debugging: open local connection" on for this copy? (a new copy has it OFF: the bot cannot
    connect to it at all) -> True / False / None (unknown)."""
    p = ld_config(console, index)
    if p is None: return None
    try:
        return int(json.loads(p.read_text(encoding="utf-8", errors="ignore")).get("basicSettings.adbDebug", 0)) == 1
    except (OSError, ValueError, TypeError):
        return None

def ld_enable_adb_debug(console, copy):
    """Switch ADB debugging on for the copy (closed, changed, opened again). -> True when it was changed."""
    if ld_adb_debug(console, copy["index"]) is not False: return False
    idx = str(copy["index"])
    if copy.get("running"):
        _run([console, "quit", "--index", idx], timeout=60)
        for _ in range(30):
            time.sleep(1)
            if not any(x["index"] == copy["index"] and x["running"] for x in ld_instances(console)): break
    p = ld_config(console, copy["index"])
    d = json.loads(p.read_text(encoding="utf-8", errors="ignore"))
    d["basicSettings.adbDebug"] = 1
    p.write_text(json.dumps(d, indent=4), encoding="utf-8")
    _run([console, "launch", "--index", idx], timeout=60)
    return True

def link_for(account, copies, links):
    """Which emulator copy an account uses: chosen link, else same name, else the only copy."""
    if str(links.get(account, "")) != "":
        return next((c for c in copies if str(c["index"]) == str(links[account])), None)
    same = [c for c in copies if c["title"] == account]
    if same: return same[0]
    return copies[0] if len(copies) == 1 else None

# ---------------------------------------------------------------- BlueStacks

def bs_conf():
    for c in (r"C:\ProgramData\BlueStacks_nxt\bluestacks.conf", "/Users/Shared/Library/Application Support/BlueStacks/bluestacks.conf"):
        if Path(c).exists(): return Path(c)
    return None

def bs_instances():
    conf = bs_conf()
    if conf is None: return []
    text = conf.read_text(errors="ignore")
    out = []
    for m in re.finditer(r'^bst\.instance\.([^.]+)\.display_name="?(.*?)"?$', text, re.M):
        inst = m.group(1)
        get = lambda k: (re.search(rf'^bst\.instance\.{re.escape(inst)}\.{k}="?(.*?)"?$', text, re.M) or [None, None])[1]
        w, h = get("fb_width"), get("fb_height")
        out.append({"index": inst, "title": m.group(2), "port": get("adb_port"),
                    "width": int(w) if w and w.isdigit() else None, "height": int(h) if h and h.isdigit() else None})
    return out

def bs_dir():
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "BlueStacks_nxt"

def bs_running():
    return "HD-Player.exe" in _run(["tasklist", "/FI", "IMAGENAME eq HD-Player.exe", "/NH"], timeout=8)

# ---------------------------------------------------------------- ADB

def adb_exe(app, console=None):
    emu = app.get("emulator")
    if emu == "ldplayer" and console:
        p = Path(console).parent / "adb.exe"
        if p.exists(): return str(p)
    if emu == "ldplayer": # never another adb for LDPlayer: two adb servers knock each other offline
        try:
            import utils
            p = utils.emulator_adb("ldplayer")
            if p: return p
        except Exception:
            pass
    if emu == "mumu":
        manager = console or find_manager(app.get("mumu_path"))
        return MuMuRuntime(manager).adb if manager else None
    if emu == "bluestacks" and sys.platform == "win32":
        p = bs_dir() / "HD-Adb.exe"
        if p.exists(): return str(p)
    return shutil.which("adb")

def adb_state(adb, addr):
    if not adb or not addr: return None
    _run([adb, "connect", addr], timeout=8)
    out = _run([adb, "-s", addr, "get-state"], timeout=8).strip()
    return out if out in ("device", "offline", "unauthorized") else None

def shell(adb, addr, cmd, timeout=10):
    return _run([adb, "-s", addr, "shell", cmd], timeout=timeout)

def game_open(adb, addr, pkg=None):
    return bool(adb and re.fullmatch(r"\d+(?:\s+\d+)*", shell(adb, addr, f"pidof {pkg or GAME}").strip()))

def wm_size(adb, addr):
    out = shell(adb, addr, "wm size")
    sizes = re.findall(r"(\d+)x(\d+)", out)
    return tuple(map(int, sizes[-1])) if sizes else None # override size is listed last

ROYALE_GAME = "com.supercell.clashroyale"
ROYALE_SIZE = (720, 1280, 240)          # Clash Royale: portrait (the vision is made for it)


def is_royale(acc):
    """The account plays Clash Royale (its own settings: Home -> The game)."""
    if not acc: return False
    try:
        import settings
        return (settings.load(acc) or {}).get("game_mode", "coc") == "royale"
    except Exception:
        return False


def auto_mode(acc, w, h):
    """Removed: an account's game is only ever what the user picked (never guessed from the screen size)."""
    return is_royale(acc)


def game_pkg(acc=None):
    return ROYALE_GAME if is_royale(acc) else GAME


def target(app, acc=None):
    """The display size / DPI for this account: Clash Royale 720x1280 portrait; Clash of Clans the size chosen on
    the setup screen (default 1920x1080 240 DPI). Each account gets its own game's size — never the other's."""
    if is_royale(acc): return ROYALE_SIZE
    return int(app.get("display_w", 1920)), int(app.get("display_h", 1080)), int(app.get("display_dpi", 240))

def good_res(app, w, h, dpi, acc=None):
    if app.get("emulator") == "mumu" and is_royale(acc):
        return w is not None and h is not None and 480 <= w < h
    tw, th, td = target(app, acc)
    return w is not None and h is not None and {w, h} == {tw, th} and dpi == td

def wm_density(adb, addr):
    d = re.findall(r"(\d+)", shell(adb, addr, "wm density"))
    return int(d[-1]) if d else None

# ---------------------------------------------------------------- status of everything

def app_for_game(app, royale):
    from settings import emulator_for, emulator_links_for

    return {**app, "emulator": emulator_for(app, royale),
            "emulator_links": emulator_links_for(app, royale)}


def app_for_account(app, acc):
    return app_for_game(app, is_royale(acc))


def copies(app):
    emu = app.get("emulator")
    if emu == "ldplayer":
        con = ld_console(app)
        return con, ld_instances(con)
    if emu == "bluestacks":
        return None, bs_instances()
    if emu == "mumu":
        manager = find_manager(app.get("mumu_path"))
        if manager is None:
            return None, []
        try:
            rows = MuMuRuntime(manager).instances()
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return str(manager), []
        return str(manager), [dict(row, title=row.get("name") or row["index"],
                                   running=bool(row.get("is_process_started"))) for row in rows]
    return None, []

def address(app, copy):
    if copy is None: return None
    if app.get("emulator") == "ldplayer": return f"127.0.0.1:{5555 + 2 * int(copy['index'])}"
    if app.get("emulator") == "mumu":
        return mumu_address(copy)
    if app.get("emulator") == "bluestacks" and copy.get("port"): return f"127.0.0.1:{copy['port']}"
    return None

def mumu_auto_copy(account, copies, links, adb, probe):
    """Preserve explicit links; never assign another account's instance or guess between matches."""
    if str(links.get(account, "")) != "":
        return link_for(account, copies, links)
    reserved = {str(value) for key, value in links.items() if key != account and str(value) != ""}
    eligible = [row for row in copies if str(row["index"]) not in reserved]
    exact = [row for row in eligible if row["title"] == account]
    if len(exact) == 1:
        return exact[0]
    if len(eligible) == 1:
        return eligible[0]
    if not adb:
        return None
    matches = [row for row in eligible if row.get("running") and mumu_address(row)
               and probe(adb, mumu_address(row))]
    return matches[0] if len(matches) == 1 else None


def mumu_has_royale(adb, addr):
    return adb_state(adb, addr) == "device" and bool(
        royale_activity(lambda command: shell(adb, addr, command)))


def setup_copy(profile, acc, cps, adb):
    if profile["emulator"] == "mumu" and is_royale(acc):
        return mumu_auto_copy(acc, cps, profile["emulator_links"], adb, mumu_has_royale)
    return link_for(acc, cps, profile["emulator_links"])


def status(app, running_accounts=(), royale=False):
    listing = {}

    def detect(profile):
        provider = profile["emulator"]
        if provider not in listing:
            console, instances = copies(profile)
            adb = adb_exe(profile, console) if console or instances else None
            listing[provider] = console, instances, adb
        return listing[provider]

    def public_copies(instances):
        return [{k: c.get(k) for k in ("index", "title", "running")} for c in instances]

    view = app_for_game(app, royale)
    con, cps, adb = detect(view)
    emu = view["emulator"]
    res = {"emulator": emu, "found": bool(cps) if emu == "bluestacks" else bool(con),
           "console": con, "adb": adb, "copies": public_copies(cps),
           "accounts": [], "platform": sys.platform, "target": list(target(app))}
    for acc in app.get("accounts", []):
        royale_account = is_royale(acc)
        profile = app_for_game(app, royale_account)
        emu = profile["emulator"]
        con, cps, adb = detect(profile)
        links = profile["emulator_links"]
        c = setup_copy(profile, acc, cps, adb)
        addr = address(profile, c)
        a = {"id": acc, "copy": c["title"] if c else None, "copy_index": c["index"] if c else None,
             "address": addr, "bot": acc in running_accounts, "emulator": emu,
             "copies": public_copies(cps), "link": links.get(acc, "")}
        state = adb_state(adb, addr) if addr else None
        a["adb"] = state
        a["emu_running"] = bool(c and c["running"]) if emu in ("ldplayer", "mumu") else state == "device"
        if emu == "ldplayer":
            a["adb_debug"] = ld_adb_debug(con, c["index"]) if c else None
        if state == "device":
            a["boot"] = shell(adb, addr, "getprop sys.boot_completed").strip() == "1"
            size, dpi = wm_size(adb, addr), wm_density(adb, addr)
            a["resolution"] = f"{size[0]}x{size[1]} · {dpi} DPI" if size else None
            a["res_ok"] = bool(size and good_res(profile, *size, dpi, acc))
            a["game"] = game_open(adb, addr, ROYALE_GAME if royale_account else GAME)
        else:
            a["boot"] = False
            a["resolution"] = f"{c['width']}x{c['height']} · {c.get('dpi')} DPI" if c and c.get("width") else None
            a["res_ok"] = bool(good_res(profile, c.get("width"), c.get("height"), c.get("dpi"), acc)) if c and c.get("width") and c.get("dpi") else None
            a["game"] = False
        a["target"] = list(target(app, acc))
        a["game_mode"] = "royale" if royale_account else "coc"
        a["progress"] = PROGRESS.get(acc)
        res["accounts"].append(a)
    return res

EMULATORS = ("ldplayer", "mumu", "bluestacks")
EMULATOR_NAMES = {"ldplayer": "LDPlayer", "mumu": "MuMu Player", "bluestacks": "BlueStacks"}


def detect_all(app, account=None):
    """6.9.67: every emulator copy on this PC, for the "choose the emulator" window before a model plays.
    For each copy that answers on ADB: its screen size and whether Clash Royale is installed / open.
    -> [{emulator, name, index, title, running, address, adb, size, royale, game_open, linked}] (running first)."""
    from concurrent.futures import ThreadPoolExecutor
    from settings import emulator_links_for

    rows, probes = [], []

    def probe(row, adb):
        row["adb"] = adb_state(adb, row["address"])
        if row["adb"] == "device":
            row["running"] = True
            row["size"] = wm_size(adb, row["address"])
            row["royale"] = ROYALE_GAME in shell(adb, row["address"], f"pm list packages {ROYALE_GAME}")
            row["game_open"] = game_open(adb, row["address"], ROYALE_GAME)

    for emulator in EMULATORS:
        profile = {**app, "emulator": emulator}
        links = emulator_links_for({**app, "royale_emulator": emulator}, True)
        console, instances = copies(profile)
        if not instances:
            continue
        adb = adb_exe(profile, console)
        for copy in instances:
            row = {"emulator": emulator, "name": EMULATOR_NAMES[emulator], "index": str(copy["index"]),
                   "title": str(copy.get("title") or copy["index"]), "running": bool(copy.get("running")),
                   "address": address(profile, copy), "adb": None, "size": None, "royale": False,
                   "game_open": False, "linked": account is not None and str(links.get(account, "")) == str(copy["index"])}
            # A closed BlueStacks is not asked: its wait is most of the search, and its own adb knocks LDPlayer's
            # connection off.
            if row["address"] and adb and (row["running"] or emulator == "bluestacks" and bs_running()):
                probes.append((row, adb))
            rows.append(row)
    if probes:
        with ThreadPoolExecutor(len(probes)) as pool:
            list(pool.map(lambda p: probe(*p), probes))
    rows.sort(key=lambda r: (not r["linked"], not r["game_open"], not r["royale"], not r["running"]))
    return rows


def best_choice(rows):
    """The copy to preselect: the linked one, else the only one with the game open, else the only running one with
    the game installed. Never a guess between two."""
    for test in (lambda r: r["linked"], lambda r: r["game_open"], lambda r: r["royale"] and r["adb"] == "device"):
        hits = [r for r in rows if test(r)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            return None
    return None


# ---------------------------------------------------------------- actions

def account_copy(app, acc, *, discover=False, royale=None):
    """royale=True: the account's Clash Royale emulator + link, whatever game the account's own settings name
    (6.9.68: the AI models always play Clash Royale; reading the Clash of Clans emulator for them opened the wrong
    emulator copy)."""
    profile = app_for_game(app, royale) if royale is not None else app_for_account(app, acc)
    con, cps = copies(profile)
    if discover and profile["emulator"] == "mumu" and (royale if royale is not None else is_royale(acc)):
        copy = setup_copy(profile, acc, cps, adb_exe(profile, con))
    else:
        copy = link_for(acc, cps, profile["emulator_links"])
    if profile["emulator"] == "mumu" and copy is not None:
        try:
            fresh = MuMuRuntime(con).info(copy["index"])
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return profile, con, copy
        copy = {**copy, "adb_port": fresh.get("adb_port"), "adb_host_ip": fresh.get("adb_host_ip"),
                "running": bool(fresh.get("is_process_started"))}
    return profile, con, copy

def launch(app, acc, *, royale=None):
    profile, con, c = account_copy(app, acc, royale=royale)
    emu = profile["emulator"]
    if c is None: return "no_copy"
    if emu == "mumu":
        try:
            MuMuRuntime(con).launch(c["index"])
        except (RuntimeError, OSError, subprocess.SubprocessError):
            return "no_emulator"
        return "ok"
    if emu == "ldplayer":
        _run([con, "launch", "--index", str(c["index"])], timeout=60)
        return "ok"
    if emu == "bluestacks":
        player = bs_dir() / "HD-Player.exe"
        if not player.exists(): return "no_emulator"
        subprocess.Popen([str(player), "--instance", c["index"]], **KW)
        return "ok"
    return "manual"

def fix_resolution(app, acc):
    """LDPlayer: change the copy's size + DPI (it is closed, changed and opened again).
    Other emulators: change them live with wm size / wm density."""
    tw, th, td = target(app, acc)
    profile, con, c = account_copy(app, acc)
    if profile["emulator"] != "ldplayer":
        addr, adb = address(profile, c), adb_exe(profile, con)
        if not addr or adb_state(adb, addr) != "device": return "no_adb"
        shell(adb, addr, f"wm size {tw}x{th}")
        shell(adb, addr, f"wm density {td}")
        return "ok"
    if c is None: return "no_copy"
    idx = str(c["index"])
    if c["running"]:
        _run([con, "quit", "--index", idx], timeout=60)
        for _ in range(30):
            time.sleep(1)
            if not any(x["index"] == c["index"] and x["running"] for x in ld_instances(con)): break
    _run([con, "modify", "--index", idx, "--resolution", f"{tw},{th},{td}"], timeout=60)
    _run([con, "launch", "--index", idx], timeout=60)
    return "ok"

# ---------------------------------------------------------------- one button: do everything

PROGRESS = {} # account -> text key shown on the setup screen while auto setup runs

def auto_setup(app, acc):
    """Size + DPI, start the emulator, wait until it is connected, open the game. Runs in a thread."""
    import threading
    progress = PROGRESS.get(acc)
    if progress and progress != "done" and not progress.startswith("failed"):
        return "busy"
    def work():
        try:
            profile, con, c = account_copy(app, acc)
            if c is None:
                PROGRESS[acc] = "failed_link"; return
            addr, adb = address(profile, c), adb_exe(profile, con)
            tw, th, td = target(app, acc)
            if profile["emulator"] == "ldplayer":
                fresh = {x["index"]: x for x in ld_instances(con)}.get(c["index"], c)
                try:                                   # ADB debugging off = the bot can never connect
                    if ld_enable_adb_debug(con, fresh):
                        PROGRESS[acc] = "p_launch"
                        fresh = {x["index"]: x for x in ld_instances(con)}.get(c["index"], fresh)
                except Exception:
                    pass
                if not good_res(app, fresh.get("width"), fresh.get("height"), fresh.get("dpi"), acc):
                    PROGRESS[acc] = "p_res"; fix_resolution(app, acc)
                elif not fresh["running"]:
                    PROGRESS[acc] = "p_launch"; launch(app, acc)
            elif adb_state(adb, addr) != "device":
                PROGRESS[acc] = "p_launch"; launch(app, acc)
            PROGRESS[acc] = "p_wait"
            if profile["emulator"] == "mumu":
                addr = MuMuRuntime(con).wait_address(c["index"], timeout=180)
            for _ in range(90): # up to ~3 minutes for the emulator to boot
                if adb_state(adb, addr) == "device" and shell(adb, addr, "getprop sys.boot_completed").strip() == "1": break
                time.sleep(2)
            else:
                PROGRESS[acc] = "failed_adb"; return
            size, dpi = wm_size(adb, addr), wm_density(adb, addr)
            if not (size and good_res(profile, *size, dpi, acc)):
                PROGRESS[acc] = "p_res"
                shell(adb, addr, f"wm size {tw}x{th}"); shell(adb, addr, f"wm density {td}")
            if not game_open(adb, addr, game_pkg(acc)):
                PROGRESS[acc] = "p_game"
                if open_game(app, acc) != "ok":
                    PROGRESS[acc] = "failed_game"
                    return
                for _ in range(30):
                    if game_open(adb, addr, game_pkg(acc)): break
                    time.sleep(2)
                else:
                    PROGRESS[acc] = "failed_game"
                    return
            PROGRESS[acc] = "done"
        except Exception:
            PROGRESS[acc] = "failed"
    PROGRESS[acc] = "p_start"
    threading.Thread(target=work, daemon=True).start()
    return "ok"

def open_game(app, acc):
    profile, con, c = account_copy(app, acc)
    addr, adb = address(profile, c), adb_exe(profile, con)
    if not addr or adb_state(adb, addr) != "device": return "no_adb"
    if profile["emulator"] == "mumu" and is_royale(acc):
        activity = royale_activity(lambda command: shell(adb, addr, command))
        if not activity:
            return "no_royale"
        result = shell(adb, addr, f"am start -W -n {activity}", timeout=30)
        return "ok" if "Status: ok" in result and "Error:" not in result else "failed_game"
    shell(adb, addr, f"monkey -p {game_pkg(acc)} -c android.intent.category.LAUNCHER 1")
    return "ok"


def open_royale_deck(app, acc, ids):
    """Hand the catalogue deck to Clash Royale on the account's emulator."""
    import shlex
    from royale.deck_pick import deck_link

    profile, con, copy = account_copy(app, acc)
    addr, adb = address(profile, copy), adb_exe(profile, con)
    if not addr or not adb or adb_state(adb, addr) != "device":
        return False
    url = shlex.quote(deck_link(ids))
    command = f"am start -W -a android.intent.action.VIEW -d {url} -p com.supercell.clashroyale"
    result = _run([adb, "-s", addr, "shell", command], timeout=15)
    return "Status: ok" in result and "Error:" not in result


def screenshot(app, acc, *, connect=True, timeout=15):
    """PNG bytes of the account's emulator screen right now (straight from adb, the bot doesn't need to run)."""
    profile, con, c = account_copy(app, acc)
    addr, adb = address(profile, c), adb_exe(profile, con)
    if not addr or not adb: return None
    if connect and adb_state(adb, addr) != "device": return None
    recovery = not connect and profile["emulator"] == "mumu"
    if recovery and _run([adb, "-s", addr, "get-state"], timeout=2).strip() != "device":
        if adb_state(adb, addr) != "device":
            return None
    cmd = [adb, "-s", addr, "exec-out", "screencap", "-p"]
    for attempt in range(2 if recovery else 1):
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=timeout, **KW)
        except subprocess.TimeoutExpired:
            if not recovery or attempt:
                raise
        else:
            if result.stdout.startswith(b"\x89PNG\r\n\x1a\n"):
                return result.stdout
        if not recovery or attempt or adb_state(adb, addr) != "device":
            break
    return None
