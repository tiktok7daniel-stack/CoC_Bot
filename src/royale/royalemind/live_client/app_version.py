"""The running RoyaleMind app's version string (for replay metadata and per-game records).

The desktop shell passes its own version to the backend as ROYALMIND_APP_VERSION (the installed payload's
bundle-manifest.json has no version field, which left replay meta ``app_version`` null up to 0.5.116).
A developer tree falls back to desktop-ui/package.json. Unknown stays None; it is never guessed.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

ENV = 'ROYALMIND_APP_VERSION'
_VERSION = re.compile(r'\d{1,4}\.\d{1,4}\.\d{1,6}(?:[-+][0-9A-Za-z.-]{1,32})?')


def _clean(value) -> str | None:
    if isinstance(value, str) and _VERSION.fullmatch(value.strip()):
        return value.strip()
    return None


def app_version(root: Path | None = None) -> str | None:
    found = _clean(os.environ.get(ENV))
    if found:
        return found
    base = Path(root) if root is not None else Path(os.environ.get('ROYALMIND_APP_ROOT') or Path(__file__).resolve().parent.parent)
    for rel, key in (('bundle-manifest.json', 'app_version'), ('bundle-manifest.json', 'version'),
                     ('desktop-ui/package.json', 'version')):
        try:
            data = json.loads((base / rel).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        found = _clean(data.get(key)) if isinstance(data, dict) else None
        if found:
            return found
    return None
