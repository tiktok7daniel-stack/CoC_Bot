"""Build a deterministic, SHA-256-verified standalone Obsidian UI distribution and test clean install."""
import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

OBS_ROOT = Path(__file__).resolve().parent
APP_ROOT = OBS_ROOT / "obsidian_native_08"
DEFAULT_OUT = OBS_ROOT / "dist" / "Clash_Farmer_Obsidian_Standalone_RC.zip"
FIXED_ZIP_DT = (2026, 12, 1, 0, 0, 0)

STANDALONE_README = """Clash Farmer — Obsidian Standalone Workspace (Release Candidate)

Read-only offline research and card catalog browser.
Does NOT connect to live gameplay, ADB, emulators, or external APIs.

Quick start (Windows):
1. Create or activate Python 3.10+ and install pinned Qt dependency:
   pip install -r obsidian_native_08/requirements.txt
2. Launch interactively:
   Launch_Obsidian.cmd
   (or: python standalone_launcher.py)
3. Verify offline integrity and smoke checks:
   python standalone_launcher.py --ephemeral --smoke
   python -B -m unittest discover -s obsidian_native_08/tests -v
"""


def _collect_entries():
    entries = []
    for p in sorted(APP_ROOT.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            rel = p.relative_to(OBS_ROOT).as_posix()
            entries.append((rel, p.read_bytes()))
    for extra in ("standalone_launcher.py", "Launch_Obsidian.cmd", "Clash_Farmer.ico"):
        p = OBS_ROOT / extra
        entries.append((extra, p.read_bytes()))
    entries.append(("README_STANDALONE.txt", STANDALONE_README.encode("utf-8")))
    entries.sort(key=lambda item: item[0])

    manifest_lines = [
        f"{hashlib.sha256(raw).hexdigest()}  {rel}"
        for rel, raw in entries
    ]
    entries.append(("DIST_SHA256SUMS.txt", ("\n".join(manifest_lines) + "\n").encode("utf-8")))
    entries.sort(key=lambda item: item[0])
    return entries


def build_zip(out_path: Path) -> str:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    entries = _collect_entries()
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for rel, raw in entries:
            zi = zipfile.ZipInfo(rel, date_time=FIXED_ZIP_DT)
            zi.create_system = 0
            zi.external_attr = 0o644 << 16
            zf.writestr(zi, raw)
    return hashlib.sha256(out_path.read_bytes()).hexdigest()


def verify_clean_install(zip_path: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="obsidian-clean-dist-") as td:
        root = Path(td)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(root)

        # 1. Verify DIST_SHA256SUMS.txt
        manifest = (root / "DIST_SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
        verified_files = 0
        for line in manifest:
            expected, rel = line.split("  ", 1)
            actual = hashlib.sha256((root / rel).read_bytes()).hexdigest()
            if actual != expected:
                raise AssertionError(f"Checksum mismatch for {rel}: {actual} != {expected}")
            verified_files += 1

        # 2. Run logic unit tests from extracted standalone folder
        r_tests = subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-v"],
            cwd=root / "obsidian_native_08",
            capture_output=True,
            text=True,
            check=False,
        )
        if r_tests.returncode != 0:
            raise AssertionError(f"Clean-install unit tests failed:\n{r_tests.stdout}\n{r_tests.stderr}")

        # 3. Cold-launch smoke test from extracted standalone folder
        smoke_rep = root / "clean_smoke.json"
        r_smoke = subprocess.run(
            [sys.executable, "-B", str(root / "standalone_launcher.py"), "--ephemeral", "--smoke", "--report", str(smoke_rep)],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        if r_smoke.returncode != 0:
            raise AssertionError(f"Clean-install smoke launch failed:\n{r_smoke.stdout}\n{r_smoke.stderr}")
        smoke = json.loads(smoke_rep.read_text(encoding="utf-8"))
        return {
            "verified_files": verified_files,
            "tests_rc": r_tests.returncode,
            "smoke_rc": r_smoke.returncode,
            "smoke": smoke,
        }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build and verify reproducible standalone Obsidian distribution.")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output zip path")
    parser.add_argument("--verify-clean", action="store_true", help="Verify reproducible build + clean-install launch")
    args = parser.parse_args(argv)

    sha1 = build_zip(args.out)
    report = {
        "zip_path": str(args.out),
        "zip_bytes": args.out.stat().st_size,
        "sha256_build_1": sha1,
    }
    if args.verify_clean:
        with tempfile.TemporaryDirectory(prefix="obsidian-repro-") as td:
            second = Path(td) / "repro.zip"
            sha2 = build_zip(second)
        report["sha256_build_2"] = sha2
        report["bitwise_reproducible"] = (sha1 == sha2)
        if not report["bitwise_reproducible"]:
            print(json.dumps(report, indent=2), file=sys.stderr)
            return 1
        report["clean_install"] = verify_clean_install(args.out)

    rep_path = OBS_ROOT / "results" / "standalone_dist_report.json"
    rep_path.parent.mkdir(parents=True, exist_ok=True)
    rep_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
