"""What each AI model needs and whether it has it here, and the version of every component (Crownlab 8.0).

``models()``      per model: family, the engine it needs, its weights file, the pinned SHA-256 and whether the file
                  still matches it (checked on request, kept by size + time), the card data it was trained on,
                  where it may play (simulator / live) and why not, and one readiness word.
``components()``  per component: the version found on this PC and a status, one of STATUSES. A version that was
                  not read says so; nothing is guessed.
``game_version()`` the Clash Royale build installed on the connected emulator (adb dumpsys, read-only), kept.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = Path.home() / ".CoC_Bot"
SHA_CACHE = DATA / "crownlab_sha.json"
GAME_CACHE = DATA / "crownlab_game_version.json"
GAME = "com.supercell.clashroyale"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
STATUSES = ("Available", "Compatible", "Verified", "Unsupported", "Update required", "Not tested")
DATA_VERSION = {"firstlight": "15.535 (FirstLight V4 rules)", "royalefish": "16.635 (RoyaleFish data)",
                "everlight": "15.535 (FirstLight V4 rules)", "crforge": None}


# ------------------------------------------------------------------ hashes, kept by size + time
def _sha_cache():
    try:
        return json.loads(SHA_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def sha256(path, compute=False):
    """The file's SHA-256 from the cache (same size and time), or computed when `compute`; else None."""
    p = Path(path)
    if not p.is_file():
        return None
    st = p.stat()
    stamp = f"{st.st_size}:{st.st_mtime_ns}"
    cache = _sha_cache()
    row = cache.get(str(p))
    if row and row.get("stamp") == stamp:
        return row["sha"]
    if not compute:
        return None
    h = hashlib.sha256()
    with p.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    cache[str(p)] = {"stamp": stamp, "sha": h.hexdigest()}
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = SHA_CACHE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(cache, indent=0), encoding="utf-8")
    os.replace(tmp, SHA_CACHE)
    return cache[str(p)]["sha"]


# ------------------------------------------------------------------ models
def _family(key, arch):
    if key.startswith("royalefish"):
        return "RoyaleFish"
    if key == "everlight":
        return "Everlight"
    if "FirstLight" in arch or key in ("general", "il", "active-il") or key.startswith("hog-specialist"):
        return "FirstLight V4"
    if key == "cr-bot":
        return "CR-Bot"
    if key == "native":
        return "Clash-AI Native"
    return "Crownlab"


def models(verify=False):
    from royale import firstlight_sim, model_manager as M
    from royale.simulation import CRFORGE_PYTHON
    sim = {r["key"]: r for r in firstlight_sim.available()}
    crforge_ok = Path(CRFORGE_PYTHON).is_file()
    rows, seen = [], set()
    for m in M.models():
        seen.add(m.key)
        rows.append(_row(m.key, m.name, m.architecture, m.checkpoint, m.status, m.mode, m.cards, sim.get(m.key),
                         crforge_ok, verify, m.reason))
    for key, r in sim.items():                       # RoyaleFish: simulator-only models, not in the live list
        if key not in seen:
            rows.append(_row(key, r["name"], "FirstLight V4 (RoyaleFish weights)", r["checkpoint"], "simulation",
                             "crforge", (), r, crforge_ok, verify, ""))
    return rows


def _row(key, name, arch, checkpoint, status, mode, cards, sim, crforge_ok, verify, reason):
    from royale import firstlight_sim
    family = _family(key, arch)
    path = Path(checkpoint) if checkpoint else None
    present = bool(path and path.is_file())
    pinned = firstlight_sim.RELEASED.get(key)
    got = sha256(path, compute=verify and present and bool(pinned)) if present and pinned else None
    integrity = ("no pinned hash" if not pinned else "file missing" if not present
                 else "not checked yet" if got is None else "matches" if got == pinned else "DIFFERENT")
    engines = []
    if sim is not None:
        engines.append("CRForge")
    if mode == "simulator":
        engines.append("C++ simulator")
    if (mode in ("reviewed", "replay") or key == "original") and family != "RoyaleFish":
        engines.append("Screen live")
    live_why = ("its licence allows no use against the real game (simulator only)" if family == "RoyaleFish"
                else "" if status in ("ready", "experimental") else (reason or status))
    sim_why = "" if sim is not None and not sim.get("why") else (sim or {}).get("why") or (
        "plays in Crownlab's own simulator (board network)" if mode == "simulator" else "not a CRForge player")
    if not present:
        ready, why = "Unavailable", f"weights missing: {path}"
    elif integrity == "DIFFERENT":
        ready, why = "Update required", "the weights file is not the pinned release"
    elif sim is not None and not crforge_ok:
        ready, why = "Unavailable", "CRForge's Python is missing"
    elif sim is not None and sim.get("why"):
        ready, why = "Unavailable", sim["why"]
    else:
        ready, why = ("Verified" if integrity == "matches" else "Available"), ""
    data = (DATA_VERSION["royalefish"] if family == "RoyaleFish" else DATA_VERSION["firstlight"]
            if family in ("FirstLight V4", "Everlight") else "card table 16.635.1 / CRForge 17.456" if family == "Crownlab"
            else "–")
    return {"key": key, "name": name, "family": family, "architecture": arch,
            "checkpoint": str(path) if path else None, "present": present,
            "size_mb": round(path.stat().st_size / 1e6, 1) if present else None,
            "sha_pinned": pinned, "integrity": integrity, "engines": engines, "data_version": data,
            "deck": "Hog 2.6 only" if key in firstlight_sim.HOG_ONLY or (cards and len(cards) == 8) else
                    "any deck of its card set" if sim is not None else "–",
            "live": {"allowed": not live_why, "why": live_why}, "simulator": {"allowed": not sim_why, "why": sim_why},
            "ready": ready, "why": why, "app_status": status}


# ------------------------------------------------------------------ game version (read-only adb)
def _adb():
    for p in (os.environ.get("CLASH_FARMER_ADB"), r"C:\LDPlayer\LDPlayer9\adb.exe",
              r"C:\Program Files\Netease\MuMuPlayer\nx_main\adb.exe", shutil.which("adb")):
        if p and Path(p).is_file():
            return p
    return None


def parse_dumpsys(text):
    name = re.search(r"versionName=(\S+)", text or "")
    code = re.search(r"versionCode=(\d+)", text or "")
    updated = re.search(r"lastUpdateTime=([0-9: -]+)", text or "")
    return {"version": name.group(1) if name else None, "code": int(code.group(1)) if code else None,
            "updated": updated.group(1).strip() if updated else None}


def game_version(check=False):
    """The installed game build: the last one read (kept), or read now from the connected device when `check`."""
    try:
        kept = json.loads(GAME_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = None
    if not check:
        return kept
    adb = _adb()
    if not adb:
        return {**(kept or {}), "error": "adb was not found on this PC"}
    try:
        lines = subprocess.run([adb, "devices"], capture_output=True, text=True, timeout=8,
                               creationflags=NO_WINDOW).stdout.splitlines()[1:]
        serials = [ln.split()[0] for ln in lines if ln.strip().endswith("device")]
        if not serials:
            return {**(kept or {}), "error": "no device is connected"}
        out = subprocess.run([adb, "-s", serials[0], "shell", "dumpsys", "package", GAME], capture_output=True,
                             text=True, timeout=10, creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError) as e:
        return {**(kept or {}), "error": f"adb: {e}"}
    row = parse_dumpsys(out)
    if not row["version"]:
        return {**(kept or {}), "error": f"Clash Royale is not installed on {serials[0]}"}
    row.update(device=serials[0], read_at=time.strftime("%Y-%m-%d %H:%M"))
    DATA.mkdir(parents=True, exist_ok=True)
    GAME_CACHE.write_text(json.dumps(row), encoding="utf-8")
    return row


# ------------------------------------------------------------------ components
def _git_rev(folder):
    git = Path(folder) / ".git"
    if git.is_file():                                   # a worktree: ".git" names the real folder
        try:
            out = subprocess.run(["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True,
                                 timeout=5, creationflags=NO_WINDOW).stdout.strip()
            return out[:10] or None
        except (OSError, subprocess.SubprocessError):
            return None
    head = git / "HEAD"
    try:
        ref = head.read_text(encoding="utf-8").strip()
        if ref.startswith("ref: "):
            return (Path(folder) / ".git" / ref[5:]).read_text(encoding="utf-8").strip()[:10]
        return ref[:10]
    except OSError:
        return None


def components():
    import version
    from royale import card_intel, model_manager as M
    from royale.simulation import CRFORGE_PYTHON
    rows = []

    def add(name, group, value, status, note=""):
        assert status in STATUSES, status
        rows.append({"name": name, "group": group, "version": value, "status": status, "note": note})
    commit = _git_rev(ROOT)
    pkg = ROOT.parent / "PACKAGE.json"
    if not commit and pkg.is_file():
        try:
            commit = json.loads(pkg.read_text(encoding="utf-8")).get("commit", "")[:10]
        except ValueError:
            pass
    add("Crownlab", "App", f"{version.VERSION}" + (f" · {commit}" if commit else ""), "Available",
        "this build; test results are in the release notes")
    g = game_version()
    add("Clash Royale (installed)", "Game", (g or {}).get("version") or "not read yet",
        "Available" if g and g.get("version") else "Not tested",
        f"read from {g.get('device')} on {g.get('read_at')}" if g and g.get("version") else "Device → Check game version")
    add("Clash Royale (latest published)", "Game", "not read", "Not tested",
        "no official source for the newest build number is read by this app")
    meta = card_intel.meta() if hasattr(card_intel, "meta") else {}
    add("Card data", "Data", f"{meta.get('version', '16.635.1')} (checked against {meta.get('checked_against', '–')})",
        "Compatible", f"{meta.get('count', '–')} cards; RoyaleFish data + CRForge tables")
    try:
        assets = json.loads((ROOT / "assets/royale/official_assets.json").read_text(encoding="utf-8"))
        add("Official card catalog", "Data", str((assets.get("catalog") or {}).get("updated") or assets.get("built") or "–"),
            "Available", "links and hashes only; pictures not bundled")
    except (OSError, ValueError):
        add("Official card catalog", "Data", "missing", "Not tested")
    tables = sorted(Path(os.environ.get("CLASH_FARMER_CRFORGE_CACHE", "C:/AI/crforge-cache")).glob("tables/*"))
    add("CRForge engine", "Engines", tables[-1].name if tables else "no tables",
        "Available" if Path(CRFORGE_PYTHON).is_file() and tables else "Unsupported",
        str(CRFORGE_PYTHON) if Path(CRFORGE_PYTHON).is_file() else f"missing: {CRFORGE_PYTHON}")
    fl = M.FIRSTLIGHT / "upstream/firstlight"
    rev = _git_rev(fl)
    try:
        pinned = json.loads((M.FIRSTLIGHT / "config/models.json").read_text(encoding="utf-8"))["upstreams"]["firstlight"]["revision"][:10]
    except (OSError, ValueError, KeyError):
        pinned = None
    add("FirstLight V4", "Engines", rev or "not found",
        "Verified" if rev and pinned and rev == pinned else "Update required" if rev and pinned else "Not tested",
        f"pinned revision {pinned}" if pinned else "")
    add("Everlight runtime", "Engines", "v15 general (v80)" if M.EVERLIGHT.is_file() else "missing",
        "Available" if (M.EVERLIGHT_RUNTIME / "native_runner/contracts.py").is_file() and M.EVERLIGHT.is_file()
        else "Unsupported")
    for row in models():
        if row["family"] in ("FirstLight V4", "Everlight", "RoyaleFish", "CR-Bot"):
            st = {"Verified": "Verified", "Available": "Available", "Update required": "Update required"}.get(
                row["ready"], "Unsupported")
            add(row["name"], "AI models", f"{row['size_mb']} MB" if row["size_mb"] else "missing", st,
                row["why"] or f"integrity: {row['integrity']}")
    vision = ROOT / "assets/royale/models"
    for f in ("units_M_480x352.onnx", "side.onnx", "elixir_digits.onnx", "tower_hp_digits.onnx", "card_embedder.onnx"):
        p = vision / f
        add(f"YOLO / vision · {f}", "Vision", time.strftime("%Y-%m-%d", time.localtime(p.stat().st_mtime))
            if p.is_file() else "missing", "Available" if p.is_file() else "Unsupported")
    big = M.CLASH_AI / "models/yolo/clashai_yolo11s.pt"
    add("YOLO11s (Clash-AI)", "Vision", "present" if big.is_file() else "missing",
        "Available" if big.is_file() else "Unsupported")
    return rows
