"""Pictures for the interface only (``assets/royale/display``, built by ``scripts/build_display_assets.py``).

Vision, training and card recognition keep their own pictures in ``assets/royale/cards``; nothing here is read by
them. ``picture(card, variant)`` answers which file to show and whether it is the exact form:
  the form's own display picture -> the base display picture (exact=False: the interface puts the form's badge on it)
  -> the vision set's picture of the card (fallback, JPG) -> None (the interface shows the name, never another card).
``verify()`` checks every file against the manifest's SHA-256.
"""
import hashlib
import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "assets" / "royale" / "display"
_lock = threading.Lock()
_index = None


def _load():
    global _index
    with _lock:
        if _index is None:
            man = json.loads((DIR / "manifest.json").read_text(encoding="utf-8")) if (DIR / "manifest.json").exists() \
                else {"pictures": [], "cards_without_picture": []}
            pics = {(p["key"], p["variant"]): p for p in man["pictures"]}
            fallback = {u["key"]: u["fallback"] for u in man.get("cards_without_picture") or [] if u.get("fallback")}
            _index = (man, pics, fallback)
        return _index


def picture(card, variant="base"):
    """{"file": path relative to the repository, "exact": bool, "kind": "display" | "vision"} or None."""
    from royale import card_intel
    row = card_intel.get(card)
    if not row:
        return None
    _, pics, fallback = _load()
    variant = variant or "base"
    for v in (variant, "base"):
        p = pics.get((row["key"], v))
        if p:
            return {"file": f"assets/royale/display/{p['file']}", "exact": v == variant, "kind": "display",
                    "width": p["width"], "height": p["height"]}
    f = fallback.get(row["key"])
    if f:
        return {"file": f, "exact": variant == "base", "kind": "vision"}
    return None


def manifest():
    man, pics, fallback = _load()
    return {k: v for k, v in man.items() if k not in ("pictures",)} | {"count": len(pics)}


def verify():
    man, _, _ = _load()
    bad = []
    for p in man["pictures"]:
        f = DIR / p["file"]
        if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != p["sha256"]:
            bad.append(p["file"])
    return {"pictures": len(man["pictures"]), "bad": bad}
