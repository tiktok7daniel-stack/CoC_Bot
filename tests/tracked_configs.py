"""Shared test helper: run code that imports `configs` without the machine's private src/configs.py.

src/configs.py and src/configs_build.py are gitignored (absent in CI and clean checkouts). When neither can be
imported, the tracked src/configs.template.py stands in as `configs` while the block runs. Afterwards the stand-in
and every project module (under src/) first imported under it are removed, so nothing built on the template leaks
into later tests; third-party packages stay loaded. When a real config exists this does nothing and the machine's own values are used.
"""
import contextlib
import importlib.util
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def _has_private_config():
    return bool(importlib.util.find_spec("configs") or importlib.util.find_spec("configs_build"))


@contextlib.contextmanager
def tracked_configs():
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    if "configs" in sys.modules or _has_private_config():   # a config (or an outer stand-in) is already there
        yield
        return
    before = set(sys.modules)
    spec = importlib.util.spec_from_file_location("configs", SRC / "configs.template.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    sys.modules["configs"] = mod
    try:
        yield
    finally:
        # only the stand-in and project modules (files under src/) are dropped; third-party packages first imported
        # here (numpy, cv2...) stay loaded, since C extensions such as numpy cannot be imported twice in one process
        for name in set(sys.modules) - before:
            path = getattr(sys.modules[name], "__file__", None) or ""
            if name == "configs" or (path and Path(path).resolve().is_relative_to(SRC)):
                del sys.modules[name]
