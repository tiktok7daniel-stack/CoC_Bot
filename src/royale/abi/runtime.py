"""CRForge from the app's Python: its packages are appended to the path (never put first, never installed).

CRForge's own Python (C:/AI/crforge-venv) has jpype and crforge_env but no onnxruntime; the app's has onnxruntime but no
jpype. Both are CPython 3.11, so the app's Python reads CRForge's packages after its own. Nothing is installed or
changed in either environment.
"""
import importlib.util
import os
import sys

SITE = os.environ.get("CLASH_FARMER_CRFORGE_SITE", "C:/AI/crforge-venv/Lib/site-packages")
PACKAGE = os.environ.get("CLASH_FARMER_CRFORGE_PACKAGE", "C:/AI/External-Survey/voonhous_crforge/python")


def ensure_crforge():
    """-> None when crforge_env imports, else the reason it cannot."""
    if importlib.util.find_spec("jpype") is None or importlib.util.find_spec("crforge_env") is None:
        for path in (SITE, PACKAGE):
            if os.path.isdir(path) and path not in sys.path:
                sys.path.append(path)
    missing = [m for m in ("jpype", "crforge_env") if importlib.util.find_spec(m) is None]
    return f"CRForge packages not found ({', '.join(missing)}) under {SITE} / {PACKAGE}" if missing else None
