"""In-app update of the installed Crownlab folder (Crownlab 8.0), from the source folder it was built from.

The package's PACKAGE.json names its source folder (the git work tree on this PC) and branch. ``status()`` compares
the installed commit with the newest commit of that branch; ``start()`` hands the update to
``scripts/apply_update.py`` (taken from the new commit) in a separate process, which waits for Crownlab to close,
puts the new ``app`` folder in place (the old one is kept as ``app.previous``), rebuilds Crownlab.exe when the launcher
changed, and opens Crownlab again. Local only: nothing is downloaded, pushed or sent anywhere.

Only committed work is installed (git archive), never uncommitted files. The packaged Python, engines and models are
kept; when the Python requirements changed, the update says a full rebuild is needed instead of half-updating.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

APP = Path(__file__).resolve().parents[2]                 # .../Crownlab/app when packaged
PACKAGE = APP.parent / "PACKAGE.json"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEEDS_REBUILD = ("requirements", "pyproject.toml", "scripts/build_ultimate_package.py")


def _git(source, *args, timeout=20):
    r = subprocess.run(["git", "-C", str(source), *args], capture_output=True, text=True, timeout=timeout,
                       creationflags=NO_WINDOW)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"git {' '.join(args)} failed")
    return r.stdout.strip()


def package():
    """PACKAGE.json of the installed folder this app runs from, or None when running from the source folder."""
    if not (APP / "ULTIMATE").is_file() or not PACKAGE.is_file():
        return None
    try:
        return json.loads(PACKAGE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def status():
    """{packaged, installed, latest, available, changes: [subjects], count, version, rebuild, why}."""
    info = package()
    if info is None:
        return {"packaged": False, "available": False, "why": "Running from the source folder: nothing to update."}
    out = {"packaged": True, "installed": info.get("commit", "")[:7], "version": info.get("version"),
           "available": False, "changes": [], "count": 0, "rebuild": False}
    source, branch = info.get("source"), info.get("branch")
    if not source or not Path(source, ".git").exists():
        return {**out, "why": "The source folder this copy was built from is not on this PC."}
    try:
        latest = _git(source, "rev-parse", f"refs/heads/{branch}")
        installed = info.get("commit", "")
        if latest == installed:
            return {**out, "latest": latest[:7], "why": "Crownlab is up to date."}
        log = _git(source, "log", "--format=%s", f"{installed}..{latest}").splitlines()
        files = _git(source, "diff", "--name-only", installed, latest).splitlines()
        version = _git(source, "show", f"{latest}:src/version.py")
    except (RuntimeError, OSError, subprocess.SubprocessError) as e:
        return {**out, "why": f"Could not read the source folder: {e}"}
    new_version = next((ln.split('"')[1] for ln in version.splitlines() if ln.startswith("VERSION")), None)
    rebuild = any(f.startswith(NEEDS_REBUILD) for f in files)
    return {**out, "latest": latest[:7], "available": not rebuild, "rebuild": rebuild, "count": len(log),
            "changes": log[:30], "new_version": new_version, "files": len(files),
            "why": "This update changes the packaged Python: rebuild the folder with build_ultimate_package.py."
            if rebuild else f"{len(log)} new {'change' if len(log) == 1 else 'changes'}."}


def start():
    """Start the update in its own process; the caller closes Crownlab right after. -> {"ok": True} or {"error"}."""
    s = status()
    if not s.get("available"):
        return {"error": s.get("why") or "No update."}
    info = package()
    source, branch = info["source"], info["branch"]
    latest = _git(source, "rev-parse", f"refs/heads/{branch}")
    script = Path(tempfile.gettempdir()) / f"crownlab-update-{latest[:7]}.py"
    script.write_text(_git(source, "show", f"{latest}:scripts/apply_update.py"), encoding="utf-8")
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe") if python.name.lower() == "python.exe" else python
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | NO_WINDOW
    subprocess.Popen([str(pythonw if pythonw.is_file() else python), "-I", str(script), "--package", str(APP.parent),
                      "--source", str(source), "--commit", latest, "--wait-pid", str(os.getpid())],
                     creationflags=flags, close_fds=True, cwd=tempfile.gettempdir())
    return {"ok": True, "commit": latest[:7]}
