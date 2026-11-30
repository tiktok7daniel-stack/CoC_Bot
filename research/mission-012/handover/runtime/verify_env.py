"""Environment verification: python/platform, exact package versions, model checksums, native engine load.
Exit 0 = all required parts OK (the native engine is optional and reported separately)."""
import hashlib, importlib, json, platform, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]; W = ROOT / "simulator/workspace"
want = {l.split("==")[0]: l.split("==")[1].strip() for l in (ROOT / "requirements/requirements.txt").read_text().splitlines() if "==" in l and not l.startswith("#")}
from importlib.metadata import version, PackageNotFoundError
out = {"python": platform.python_version(), "platform": platform.platform(), "machine": platform.machine(), "packages": {}, "models": {}, "ok": True}
for p, v in want.items():
    try: got = version(p)
    except PackageNotFoundError: got = None
    out["packages"][p] = {"want": v, "got": got, "ok": got == v}; out["ok"] &= got == v
sums = dict(l.split("  ", 1)[::-1] for l in (ROOT / "SHA256SUMS.txt").read_text().splitlines() if "  " in l) if (ROOT / "SHA256SUMS.txt").exists() else {}
for f in sorted((ROOT / "models").glob("*")):
    h = hashlib.sha256(f.read_bytes()).hexdigest(); exp = sums.get(f"models/{f.name}")
    out["models"][f.name] = {"sha256": h, "matches_SHA256SUMS": exp == h}; out["ok"] &= exp == h
import onnxruntime as ort
out["onnxruntime_providers"] = ort.get_available_providers()
for n in ("policy.onnx", "board.onnx", "side.onnx"):
    try: s = ort.InferenceSession(str(ROOT / "models" / n), providers=["CPUExecutionProvider"]); out["models"][n]["loads"] = True
    except Exception as e: out["models"][n]["loads"] = repr(e)[:120]; out["ok"] = False
sys.path.insert(0, str(W / "src"))
try:
    from royale import engine; m = engine.module()
    out["native_engine"] = {"loaded": m is not None, "selftest": bool(engine.selftest()) if m else None}
except Exception as e: out["native_engine"] = {"loaded": False, "error": repr(e)[:160]}
print(json.dumps(out, indent=1)); sys.exit(0 if out["ok"] else 1)
