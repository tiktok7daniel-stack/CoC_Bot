"""Puts a new commit of Crownlab into an installed Crownlab folder, then opens Crownlab again (royale.updater).

  pythonw apply_update.py --package C:/Crownlab --source <git work tree> --commit <sha> [--wait-pid N] [--no-start]

Steps: wait for the running Crownlab to close; git archive the commit into app.new; keep src/configs.py; swap
app -> app.previous and app.new -> app (the swap is undone if it fails); rebuild Crownlab.exe when the launcher or
its icon changed; write the new commit into PACKAGE.json; start Crownlab.exe. Every step is written to
~/.CoC_Bot/crownlab_update.log. Standard library only: it runs outside the app.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOG = Path.home() / ".CoC_Bot" / "crownlab_update.log"
LAUNCHER = ("scripts/launcher/ClashFarmerLauncher.cs", "src/qt_ui/assets/crownlab.ico")


def log(text):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {text}\n")


def run(*cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, creationflags=NO_WINDOW, **kw)
    if r.returncode:
        raise RuntimeError(f"{cmd[0]} failed: {(r.stderr or r.stdout).strip()[-600:]}")
    return r.stdout.strip()


def alive(pid):
    out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True,
                         creationflags=NO_WINDOW).stdout
    return str(pid) in out


def retry(fn, what, tries=20):
    for i in range(tries):
        try:
            return fn()
        except OSError as e:
            if i == tries - 1:
                raise RuntimeError(f"{what}: {e}") from e
            time.sleep(0.5)


def launcher(package, app):
    csc = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    new = package / "Crownlab.exe.new"
    run(str(csc), "/nologo", "/target:winexe", "/optimize+", f"/out:{new}", "/reference:System.Windows.Forms.dll",
        "/reference:System.Drawing.dll", f"/win32icon:{app / LAUNCHER[1]}", str(app / LAUNCHER[0]))
    retry(lambda: os.replace(new, package / "Crownlab.exe"), "replace Crownlab.exe")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--package", required=True)
    ap.add_argument("--source", required=True)
    ap.add_argument("--commit", required=True)
    ap.add_argument("--wait-pid", type=int, default=0)
    ap.add_argument("--no-start", action="store_true")
    a = ap.parse_args(argv)
    package, source = Path(a.package), Path(a.source)
    info = json.loads((package / "PACKAGE.json").read_text(encoding="utf-8"))
    old = info.get("commit", "")
    log(f"update {old[:7]} -> {a.commit[:7]} in {package}")
    if a.wait_pid:
        until = time.time() + 90
        while alive(a.wait_pid) and time.time() < until:
            time.sleep(0.4)
        if alive(a.wait_pid):
            log("Crownlab did not close: update stopped, nothing changed")
            return 2
    app, new, previous = package / "app", package / "app.new", package / "app.previous"
    shutil.rmtree(new, ignore_errors=True)
    with tempfile.TemporaryDirectory() as tmp:
        tar = Path(tmp) / "app.tar"
        run("git", "-C", str(source), "archive", "--format=tar", "-o", str(tar), a.commit)
        with tarfile.open(tar) as t:
            t.extractall(new, filter="data")
    for keep in ("src/configs.py",):                     # ignored by git, needed to start
        if (app / keep).is_file():
            shutil.copy2(app / keep, new / keep)
    (new / "ULTIMATE").write_text("Crownlab: start with the new interface\n", encoding="utf-8")
    if not (new / "web/dist/index.html").is_file():
        shutil.rmtree(new, ignore_errors=True)
        log("the new commit has no built web/dist: update stopped, nothing changed")
        return 3
    shutil.rmtree(previous, ignore_errors=True)
    retry(lambda: os.replace(app, previous), "move the old app aside")
    try:
        retry(lambda: os.replace(new, app), "put the new app in place")
    except RuntimeError:
        os.replace(previous, app)                        # undone: the old app is back
        log("could not put the new app in place: the old one is back")
        raise
    changed = run("git", "-C", str(source), "diff", "--name-only", old, a.commit).splitlines() if old else list(LAUNCHER)
    if any(f in changed for f in LAUNCHER):
        try:
            launcher(package, app)
            log("Crownlab.exe rebuilt")
        except RuntimeError as e:                         # the old launcher still starts the new app
            log(f"launcher not rebuilt: {e}")
    version = next((ln.split('"')[1] for ln in (app / "src/version.py").read_text(encoding="utf-8").splitlines()
                    if ln.startswith("VERSION")), info.get("version"))
    info.update(commit=a.commit, version=version, updated=time.strftime("%Y-%m-%d %H:%M:%S"), updated_from=old)
    (package / "PACKAGE.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    log(f"done: {a.commit[:7]} ({version})")
    if not a.no_start and (package / "Crownlab.exe").is_file():
        subprocess.Popen([str(package / "Crownlab.exe")], cwd=str(package), close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:                                # written down: there is no console
        log(f"update failed: {type(e).__name__}: {e}")
        sys.exit(1)
