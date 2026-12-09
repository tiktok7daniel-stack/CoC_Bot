"""Builds the Crownlab folder: the app at one commit, its own Python with every package, launchers,
documents, licences, evidence and test reports. The installed (stable) Clash Farmer is never touched.

  python scripts/build_ultimate_package.py DEST [--venv VENV] [--python BASE_PYTHON_DIR] [--reports DIR]
                                                [--no-runtime] [--replace]

DEST/
  app/                the repository at HEAD (git archive: tracked files only) + src/configs.py + ULTIMATE marker
  runtime/python/     a copy of the base Python (3.11) with the venv's site-packages inside: no absolute paths
  Crownlab.exe (splash, then the app) / Crownlab (Qt face).bat / Crownlab Classic.bat / Run Tests.bat /
  Check Package.bat
  docs/               README (Arabic and English), RECOVERY, PROVENANCE, the release notes and evaluation documents
  LICENSES/           this app's licence and the licences of the open data and code it carries
  reports/            the evidence JSON files and the test logs given with --reports
  PACKAGE.json        commit, version, date, file counts and sizes
Without --replace an existing DEST is refused. DEST may not be, or be inside, the stable install.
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

ROOT = Path(__file__).resolve().parents[1]
STABLE = Path.home() / "OneDrive" / "Desktop" / "src"            # the installed version: never written


def run(*cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw).stdout.strip()


def copy_tree(src, dst):
    """robocopy on Windows (fast, keeps going on long paths), else shutil."""
    if os.name == "nt":
        r = subprocess.run(["robocopy", str(src), str(dst), "/E", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1",
                            "/W:1", "/XD", "__pycache__"], capture_output=True, text=True)
        if r.returncode >= 8:
            raise RuntimeError(f"robocopy {src} -> {dst} failed ({r.returncode}): {r.stdout[-800:]}")
    else:
        shutil.copytree(src, dst, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))


# External engines, models and their Python environments the app finds through CLASH_FARMER_* variables (the launcher
# points each variable at the copy). Excluded: Git history, training runs, recordings, datasets, logs, and every .env
# file (they can hold keys). RoyaleMind is never copied.
EXTERNAL = [
    ("C:/AI/clash-ai", "clash-ai", {".git", "runs", "recordings"}),
    ("C:/AI/FirstLight-CR-Next", "FirstLight-CR-Next", {".git", "data", "logs", "reports", "runtime/desktop"}),
    ("C:/AI/External-Survey/RoyaleFish", "RoyaleFish", {".git"}),
    ("C:/AI/External-Survey/voonhous_crforge", "voonhous_crforge", {".git"}),
    ("C:/AI/External-Survey/FirstLight-Zero", "FirstLight-Zero", {".git"}),  # found next to RoyaleFish
    ("C:/AI/crforge-venv", "crforge-venv", set()),
    ("C:/AI/crforge-cache", "crforge-cache", set()),
    ("C:/AI/ClashMaster-main", "ClashMaster-main", {".git", ".pytest_cache", "runs", "research_archive", "ui_backups"}),
    ("C:/FirstLight_CR-main", "FirstLight_CR-main", {".git"}),
    ("C:/AI/scrcpy-4.1", "scrcpy", set()),
]
NEVER = (".env", ".env.*", "*.key", "*key*.pem", "credentials*.json")  # CA bundles (cacert.pem) are public and needed


def copy_external(src, dst, skip, rel=""):
    """Copy src to dst, leaving out the relative paths in skip (any depth given as a/b) and NEVER files."""
    dst.mkdir(parents=True, exist_ok=True)
    nested = {x for x in skip if "/" in x}
    for child in sorted(src.iterdir()):
        r = f"{rel}{child.name}"
        if r in skip:
            continue
        if child.is_dir() and any(n.startswith(r + "/") for n in nested):
            copy_external(child, dst / child.name, skip, r + "/")
        elif child.is_dir():
            code = subprocess.run(["robocopy", str(child), str(dst / child.name), "/E", "/NFL", "/NDL", "/NJH", "/NJS",
                                   "/NP", "/R:1", "/W:1", "/XD", "__pycache__", ".git", "/XF", *NEVER],
                                  capture_output=True, text=True).returncode
            if code >= 8:
                raise RuntimeError(f"robocopy {child} failed ({code})")
        elif not any(child.match(n) for n in NEVER):
            shutil.copy2(child, dst / child.name)


def build_launcher(dest):
    """Compile the launcher with Crownlab's crown icon (.NET Framework csc.exe)."""
    csc = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    out = dest / "Crownlab.exe"
    r = subprocess.run([str(csc), "/nologo", "/target:winexe", "/optimize+", f"/out:{out}",
                        "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                        f"/win32icon:{ROOT / 'src/qt_ui/assets/crownlab.ico'}",
                        str(ROOT / "scripts/launcher/ClashFarmerLauncher.cs")],
                       capture_output=True, text=True)
    if r.returncode or not out.is_file():
        sys.exit(f"launcher did not compile: {r.stdout[-1500:]}{r.stderr[-500:]}")
    return out


def size(path):
    return sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("dest")
    ap.add_argument("--venv", default=str(ROOT.parent / "Clash-Farmer-AI-dev" / ".venv"))
    ap.add_argument("--python", default=None, help="base Python folder (default: the venv's home)")
    ap.add_argument("--reports", default=None)
    ap.add_argument("--no-runtime", action="store_true")
    ap.add_argument("--no-external", action="store_true", help="leave engines/models at their C:/AI locations")
    ap.add_argument("--replace", action="store_true")
    a = ap.parse_args(argv)
    dest = Path(a.dest).resolve()
    if dest == STABLE.resolve() or STABLE.resolve() in dest.parents or dest in STABLE.resolve().parents:
        sys.exit(f"refused: {dest} is the stable install or holds it")
    if dest.exists():
        if not a.replace:
            sys.exit(f"refused: {dest} exists (use --replace)")
        for part in ("app", "docs", "LICENSES", "reports", "external"):
            shutil.rmtree(dest / part, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    started = time.time()
    commit = run("git", "rev-parse", "HEAD", cwd=ROOT)
    branch = run("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=ROOT)
    dirty = run("git", "status", "--porcelain", "--untracked-files=no", cwd=ROOT)
    if dirty:
        sys.exit("refused: the work tree has uncommitted changes to tracked files; commit first")

    # 1. the app at HEAD
    with tempfile.TemporaryDirectory() as tmp:
        tar = Path(tmp) / "app.tar"
        run("git", "archive", "--format=tar", "-o", str(tar), "HEAD", cwd=ROOT)
        with tarfile.open(tar) as t:
            t.extractall(dest / "app", filter="data")
    if not (dest / "app" / "web" / "dist" / "index.html").is_file():
        sys.exit("refused: web/dist is not in HEAD (npm run build in web/, then commit)")
    for extra in ("src/configs.py",):                    # ignored by git, needed to start (no secrets in it)
        if (ROOT / extra).is_file():
            shutil.copy2(ROOT / extra, dest / "app" / extra)
    (dest / "app" / "ULTIMATE").write_text("Crownlab: start with the new interface\n", encoding="utf-8")

    # 2. a Python of its own: base Python + the venv's packages
    venv = Path(a.venv)
    base = Path(a.python) if a.python else None
    if base is None:
        cfg = dict(line.split(" = ", 1) for line in (venv / "pyvenv.cfg").read_text().splitlines() if " = " in line)
        base = Path(cfg["home"])
    runtime = dest / "runtime" / "python"
    if not a.no_runtime:
        copy_tree(base, runtime)
        copy_tree(venv / "Lib" / "site-packages", runtime / "Lib" / "site-packages")
        out = subprocess.run([str(runtime / "python.exe"), "-I", "-c",
                              "import sys, PySide6, numpy, onnxruntime, cv2, PySide6.QtWebEngineWidgets; print(sys.prefix)"],
                             capture_output=True, text=True)
        if out.returncode:
            sys.exit(f"the packaged Python does not start its packages: {out.stderr[-800:]}")

    # 2b. engines, models and their environments
    copied = {}
    if not a.no_external:
        for src, name, skip in EXTERNAL:
            if Path(src).is_dir():
                t0 = time.time()
                copy_external(Path(src), dest / "external" / name, skip)
                copied[name] = {"from": src, "seconds": round(time.time() - t0)}
                print(f"external {name}: {copied[name]['seconds']} s", flush=True)
            else:
                copied[name] = {"from": src, "missing": True}

    # 3. launchers (the .exe is the one to use; the .bat files are fallbacks with a console)
    build_launcher(dest)
    py = r"%~dp0runtime\python\python.exe"
    common = "@echo off\r\nchcp 65001 >nul\r\ncd /d \"%~dp0app\"\r\n"
    for old in ("Clash Farmer Ultimate.bat", "Clash Farmer Ultimate.exe", "Clash Farmer Ultimate (Qt face).bat",
                "Clash Farmer Classic.bat"):              # the names before Crownlab
        (dest / old).unlink(missing_ok=True)
    (dest / "Crownlab (Qt face).bat").write_text(
        "@echo off\r\nstart \"\" \"%~dp0Crownlab.exe\" --qt\r\n", encoding="utf-8")
    (dest / "Crownlab Classic.bat").write_text(
        common + f"set CF_UI=classic\r\n\"{py}\" src\\main.py --gui\r\nif errorlevel 1 pause\r\n", encoding="utf-8")
    (dest / "Run Tests.bat").write_text(
        common + "set QT_QPA_PLATFORM=offscreen\r\nset ADB_SERVER_SOCKET=tcp:127.0.0.1:1\r\nset CUDA_VISIBLE_DEVICES=\r\n"
        f"set PYTHONPATH=src;tests\r\n\"{py}\" -m pytest -q -p no:faulthandler tests\r\npause\r\n", encoding="utf-8")
    (dest / "Check Package.bat").write_text(
        common + f"\"{py}\" -c \"import sys; sys.path.insert(0, 'src'); from royale import card_intel, deck_library; "
        "print('cards', card_intel.meta()); d, n = deck_library.all_decks(); print('decks', len(d), n)\"\r\npause\r\n",
        encoding="utf-8")

    # 4. documents, licences, reports
    docs = dest / "docs"
    docs.mkdir(exist_ok=True)
    for name in ("crownlab-8.0.md", "ui-7.1.md", "ultimate-7.0.md", "royalemind-audit.md", "changelog.md", "release-6.13.0-dev.md",
                 "evaluation-6.13.md", "integration-6.12.0.md"):
        if (ROOT / "docs" / name).is_file():
            shutil.copy2(ROOT / "docs" / name, docs / name)
    pkg_docs = ROOT / "docs" / "package"
    for f in pkg_docs.glob("*.md") if pkg_docs.is_dir() else ():
        shutil.copy2(f, dest / f.name if f.name.startswith("README") else docs / f.name)
    lic = dest / "LICENSES"
    lic.mkdir(exist_ok=True)
    shutil.copy2(ROOT / "LICENSE", lic / "Clash-Farmer-LICENSE.txt")
    for f in (ROOT / "docs" / "licenses").glob("*") if (ROOT / "docs" / "licenses").is_dir() else ():
        shutil.copy2(f, lic / f.name)
    rep = dest / "reports"
    rep.mkdir(exist_ok=True)
    for f in (ROOT / "assets" / "royale" / "evidence").glob("*.json"):
        shutil.copy2(f, rep / f.name)
    shutil.copy2(ROOT / "assets/royale/decks/meta_decks_crforge.json", rep / "meta_decks_crforge.json")
    if a.reports:
        for f in Path(a.reports).glob("*"):
            if f.is_file() and f.suffix in (".log", ".json", ".txt", ".md"):
                shutil.copy2(f, rep / f.name)

    info = {"name": "Crownlab", "commit": commit, "branch": branch, "source": str(ROOT),   # for in-app updates
            "version": run(sys.executable, "-c", "import re,sys;print(re.search(r'VERSION = \"([^\"]+)\"', "
                                                 "open(sys.argv[1]).read()).group(1))", str(ROOT / "src/version.py")),
            "built": time.strftime("%Y-%m-%d %H:%M:%S"), "seconds": round(time.time() - started, 1),
            "app_files": sum(1 for _ in (dest / "app").rglob("*") if _.is_file()),
            "app_mb": round(size(dest / "app") / 2 ** 20, 1),
            "runtime_mb": round(size(runtime) / 2 ** 20, 1) if runtime.exists() else None,
            "external": copied, "launcher": "Crownlab.exe",
            "stable_install_touched": False}
    (dest / "PACKAGE.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(json.dumps(info, indent=1))


if __name__ == "__main__":
    main()
