"""Startup stages for the launcher's loading screen (Crownlab 8.0).

The launcher (scripts/launcher/ClashFarmerLauncher.cs) shows its loading screen at once, gives the app a file path in
CF_STARTUP_STATUS and reads that file while the app starts. Each real step of the start writes one line of JSON there:

  {"stage": "Loading services…", "step": 2, "of": 6, "pid": 1234, "at": 1733.2}
  {"ready": true, ...}                     the first page is drawn: the loading screen closes
  {"error": "text", "log": "path", ...}   the start failed: the loading screen shows the text and the log

Nothing here waits or invents progress: a stage is written when the code reaches it. Without CF_STARTUP_STATUS
(started from a console, tests) every call does nothing.
"""
import json
import os
import time

STAGES = ("Starting application…", "Loading services…", "Loading card database…", "Initializing AI engines…",
          "Preparing workspace…", "Almost ready…")
_done = False


def _path():
    return os.environ.get("CF_STARTUP_STATUS", "").strip() or None


def _write(row):
    path = _path()
    if not path:
        return False
    row = {**row, "pid": os.getpid(), "at": round(time.time(), 3)}
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(row, f, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def stage(text):
    """The start reached `text` (one of STAGES)."""
    if _done:
        return False
    step = STAGES.index(text) + 1 if text in STAGES else None
    return _write({"stage": text, "step": step, "of": len(STAGES)})


def ready():
    global _done
    if _done:
        return False
    _done = True
    return _write({"ready": True, "stage": "Ready", "step": len(STAGES), "of": len(STAGES)})


def failed(text, log=None):
    global _done
    if _done:
        return False
    _done = True
    return _write({"error": str(text)[-1500:], "log": str(log) if log else None})
