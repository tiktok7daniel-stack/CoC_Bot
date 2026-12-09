"""Worker start -> battle frames -> stop file, twice: exit code, seconds to stop, leftover processes, shadow summary.

  python scripts/worker_stop_cycles.py OUT_DIR TREE   (TREE = the Clash Farmer checkout whose src/royale runs)
"""
import json, os, subprocess, sys, time
from pathlib import Path
import psutil
out = Path(sys.argv[1]); tree = Path(sys.argv[2])
HUD = ["C:/AI/FirstLight-CR-Next/runtime/vision/.venv/Scripts/python.exe", "C:/AI/FirstLight-CR-Next/upstream/katacr",
       "C:/AI/FirstLight-CR-Next/runtime/katacr-deps"]
env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
env.update(ADB_SERVER_SOCKET="tcp:127.0.0.1:1", PYTHONIOENCODING="utf-8")
res = []
for cycle in range(2):
    d = out / f"cycle{cycle}"; d.mkdir(parents=True, exist_ok=True)
    stop = d / "stop"; stop.unlink(missing_ok=True)
    cmd = ["C:/AI/clash-ai/.venv-yolo/Scripts/python.exe", "model_worker.py", "C:/AI/clash-ai", "--engine", "cr-bot",
           "--policy-device", "cuda", "--source", "C:/AI/clash-ai/runs/crbot-ab97/tc1_late.mkv", "--katacr-hud", *HUD,
           "--opening-ocr", "C:/Program Files/Tesseract-OCR/tesseract.exe", "--out", str(d / "worker"), "--stop-file", str(stop)]
    before = len(psutil.pids())
    with open(d / "worker.log", "w", encoding="utf-8") as log:
        p = subprocess.Popen(cmd, cwd=tree / "src" / "royale", stdout=log, stderr=subprocess.STDOUT, env=env)
        t0 = time.time()
        while time.time() - t0 < 120 and p.poll() is None:
            rows = d / "worker" / "frames.jsonl"
            if rows.exists() and sum(1 for l in rows.open(encoding="utf-8") if '"battle": true' in l) >= 40:
                break
            time.sleep(1)
        stop.write_text("stop")
        t1 = time.time()
        try:
            code = p.wait(timeout=30)
        except subprocess.TimeoutExpired:
            code = "TIMEOUT"; p.kill()
        stop_s = round(time.time() - t1, 1)
    time.sleep(2)
    alive = [c for c in psutil.process_iter(["cmdline"]) if c.info["cmdline"] and str(d / "worker") in " ".join(c.info["cmdline"])]
    summ = d / "worker" / "battle_state_summary.json"
    res.append({"cycle": cycle, "exit": code, "stop_s": stop_s, "leftover_processes": len(alive),
                "shadow_summary": json.loads(summ.read_text()) if summ.exists() else None})
print(json.dumps(res, indent=1))
(out / "stop_cycles.json").write_text(json.dumps(res, indent=1))
