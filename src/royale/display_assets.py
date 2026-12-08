"""Pictures for the interface only (``assets/royale/display``, built by ``scripts/build_display_assets.py``).

Vision, training and card recognition keep their own pictures in ``assets/royale/cards``; nothing here is read by
them. ``picture(card, variant)`` answers which file to show and whether it is the exact form:
  the form's own display picture -> the form's official picture on this PC -> the base display picture (exact=False:
  the interface puts the form's badge on it) -> the base official picture on this PC -> the vision set's picture of
  the card (fallback, JPG) -> None (the interface shows the name, never another card).
Official pictures: the ones ``scripts/update_official_assets.py --verify`` downloaded to ``~/.CoC_Bot/official_art``
and whose SHA-256 matches ``assets/royale/official_assets.json``. They are read where they are, never copied into
the repository or the package (Supercell Fan Content Policy), so a PC without them falls back as before.
``verify()`` checks every file against the manifest's SHA-256.
"""
import hashlib
import json
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DIR = ROOT / "assets" / "royale" / "display"
OFFICIAL = ROOT / "assets" / "royale" / "official_assets.json"
OFFICIAL_DIR = Path.home() / ".CoC_Bot" / "official_art"
_lock = threading.Lock()
_index = None
_official = None


def official_file(url):
    """The local name update_official_assets.py gives a picture link: .../cards/300/X.png -> cards_300_X.png."""
    parts = url.rstrip("/").split("/")
    return f"{parts[-3]}_{parts[-2]}_{parts[-1]}"


def _load_official():
    """{(key, variant): "official_art/<file>"} for every verified official picture present on this PC."""
    global _official
    with _lock:
        if _official is None:
            found = {}
            try:
                cards = json.loads(OFFICIAL.read_text(encoding="utf-8")).get("cards") or {}
            except (OSError, ValueError):
                cards = {}
            for key, row in cards.items():
                for variant, img in (row.get("images") or {}).items():
                    if not img.get("sha256") or not img.get("url"):
                        continue
                    f = OFFICIAL_DIR / official_file(img["url"])
                    try:
                        if hashlib.sha256(f.read_bytes()).hexdigest() == img["sha256"]:
                            found[(key, variant)] = {"file": f"official_art/{f.name}", "width": img.get("width"),
                                                     "height": img.get("height")}
                    except OSError:
                        continue
            _official = found
        return _official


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
    official = _load_official()
    variant = variant or "base"
    for v in (variant, "base"):
        p = pics.get((row["key"], v))
        if p:
            if v != variant and (row["key"], variant) in official:
                break                                     # the form's own official picture beats the base one
            return {"file": f"assets/royale/display/{p['file']}", "exact": v == variant, "kind": "display",
                    "width": p["width"], "height": p["height"]}
    for v in (variant, "base"):
        o = official.get((row["key"], v))
        if o:
            return {"file": o["file"], "exact": v == variant, "kind": "official", "width": o["width"],
                    "height": o["height"]}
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
