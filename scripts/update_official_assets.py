"""Finds new cards, forms and official card pictures without waiting for RoyaleAPI/cr-api-assets.

  python scripts/update_official_assets.py [--source catalog|api] [--pages DIR] [--verify] [--write]

Sources (both read the official Supercell API data; no guessed links):
  catalog  supercellstats.com/clash-royale/cards: a public catalog built from the official API. Every card page links
           its pictures on Supercell's server api-assets.clashroyale.com (cards/, cardevolutions/, cardheroes/).
           robots.txt allows reading (Content-Signal: use=reference, ai-train=no); one page per second.
  api      the official API https://api.clashroyale.com/v1/cards with YOUR developer key (developer.clashroyale.com).
           The key is read from the CR_API_TOKEN variable or ~/.CoC_Bot/cr_api_token, never from or into Git.

Writes assets/royale/official_assets.json (with --write): per card the forms the official data lists and the
picture links; with --verify each picture is downloaded to ~/.CoC_Bot/official_art/ (outside the product and Git)
and its SHA-256, size and pixel size are recorded. It never copies pictures into assets/royale/display: showing
Supercell pictures in this app is held back by the Fan Content Policy (no use with bots), see
docs/phase1-card-forms.md. Prints what is new against the card table (assets/royale/card_intel.json).
"""
import argparse
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/royale/official_assets.json"
CACHE = Path.home() / ".CoC_Bot" / "official_art"
CATALOG = "https://supercellstats.com/clash-royale/cards"
UA = {"User-Agent": "Mozilla/5.0 (Clash Farmer asset check; one page per second)"}
KIND = {"cards": "base", "cardevolutions": "evo", "cardheroes": "hero"}
URL = re.compile(r"https://api-assets\.clashroyale\.com/(cards|cardevolutions|cardheroes)/300/([A-Za-z0-9_-]+)\.png")
# Official release notes read by hand (supercell.com blog): forms they announce. Add a row per new season.
RELEASE_NOTES = [
    {"url": "https://supercell.com/en/games/clashroyale/blog/release-notes/new-season-king-vs-king/",
     "date": "2026-10-27", "title": "New Season: King vs. King!", "forms": [["giant", "evo"], ["mirror", "evo"]]},
    {"url": "https://supercell.com/en/games/clashroyale/blog/release-notes/new-season-fight-the-holiday-spirit/",
     "date": "2026-12-01", "title": "New Season: Fight the Holiday Spirit!",
     "forms": [["barbarianking", "base"], ["archerqueen", "evo"]]},
]


def key(name):
    return "".join(ch for ch in str(name).lower() if ch.isalnum())


def get(url, retries=2):
    for i in range(retries + 1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 429, 503):          # refused or a bot check: stop, never work around it
                raise SystemExit(f"{url}: HTTP {e.code} (refused); not retried, not bypassed")
            if i == retries:
                raise
        time.sleep(2)


def text(s):
    return [x.strip() for x in html.unescape(re.sub(r"<[^>]*>", "\n", s)).split("\n") if x.strip()]


def from_catalog(pages):
    """{card key: {name, slug, rarity, elixir, evo, hero, images: {variant: url}}} from the catalog card pages."""
    pages = Path(pages) if pages else None
    def page(slug):
        p = pages / f"{slug}.html" if pages else None
        if p and p.is_file():
            return p.read_text(encoding="utf-8")
        _, b = get(f"{CATALOG}/{slug}" if slug else CATALOG)
        time.sleep(1)
        s = b.decode("utf-8")
        if pages:
            p.write_text(s, encoding="utf-8")
        return s
    index = (pages / "cards.html").read_text(encoding="utf-8") if pages and (pages / "cards.html").is_file() else page("")
    updated = re.search(r"Catalog updated ([0-9]{1,2} [A-Z][a-z]+ [0-9]{4})", index)
    out = {}
    for slug in sorted(set(re.findall(r'href="/clash-royale/cards/([a-z0-9-]+)"', index))):
        s = page(slug)
        t = text(s)
        after = lambda label: t[t.index(label) + 1] if label in t else None
        h1 = re.search(r"<h1[^>]*>(.*?)</h1>", s, re.S)
        name = html.unescape(re.sub(r"<[^>]*>", "", h1.group(1))).strip() if h1 else slug
        imgs = {}
        for kind, h in URL.findall(s):
            imgs.setdefault(KIND[kind], f"https://api-assets.clashroyale.com/{kind}/300/{h}.png")
        out[key(name)] = {"name": name, "slug": slug, "type": after("Type"), "rarity": after("Rarity"),
                          "elixir": after("Elixir cost"), "evo": after("Evolution") == "Yes",
                          "hero": after("Hero") == "Yes", "images": imgs}
    return out, {"source": CATALOG, "updated": updated.group(1) if updated else None,
                 "note": "public catalog built from the official Supercell API"}


def from_api():
    tok = os.environ.get("CR_API_TOKEN")
    f = Path.home() / ".CoC_Bot" / "cr_api_token"
    if not tok and f.is_file():
        tok = f.read_text(encoding="utf-8").strip()
    if not tok:
        raise SystemExit("no developer key: set CR_API_TOKEN or put it in ~/.CoC_Bot/cr_api_token (never in Git)")
    req = urllib.request.Request("https://api.clashroyale.com/v1/cards", headers={"Authorization": f"Bearer {tok}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        items = json.loads(r.read())["items"]
    out = {}
    for c in items:
        icons = c.get("iconUrls") or {}
        imgs = {v: icons[k] for k, v in (("medium", "base"), ("evolutionMedium", "evo"), ("heroMedium", "hero"))
                if icons.get(k)}
        out[key(c["name"])] = {"name": c["name"], "id": c.get("id"), "rarity": c.get("rarity"),
                               "elixir": c.get("elixirCost"), "evo": "evo" in imgs, "hero": "hero" in imgs,
                               "images": imgs}
    return out, {"source": "https://api.clashroyale.com/v1/cards", "updated": date.today().isoformat(),
                 "note": "official Supercell API"}


def verify(url):
    """Downloads one picture to the local cache (outside Git) and describes it."""
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / url.split("/", 3)[3].replace("/", "_")
    if not p.is_file():
        status, b = get(url)
        if status != 200 or not b.startswith(b"\x89PNG"):
            return {"ok": False, "why": f"HTTP {status}, not a PNG"}
        p.write_bytes(b)
        time.sleep(0.5)
    b = p.read_bytes()
    w, h = int.from_bytes(b[16:20], "big"), int.from_bytes(b[20:24], "big")
    return {"ok": True, "sha256": hashlib.sha256(b).hexdigest(), "bytes": len(b), "width": w, "height": h,
            "cached": str(p).replace("\\", "/").replace(str(Path.home()).replace("\\", "/"), "~")}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=("catalog", "api"), default="catalog")
    ap.add_argument("--pages", help="folder of saved catalog pages (read first, new pages saved there)")
    ap.add_argument("--verify", action="store_true", help="download each picture to the local cache and hash it")
    ap.add_argument("--only", help="comma list of card keys to verify (default: all)")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args(argv)
    cards, src = from_catalog(a.pages) if a.source == "catalog" else from_api()
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.is_file() else {"cards": {}}
    intel = json.loads((ROOT / "assets/royale/card_intel.json").read_text(encoding="utf-8"))["cards"]
    only = set(a.only.split(",")) if a.only else None
    for k, c in cards.items():
        prev = (old["cards"].get(k) or {}).get("images") or {}
        out = {}
        for v, url in c["images"].items():
            p = prev.get(v) or {}
            row = {"url": url}
            if p.get("url") == url and p.get("sha256"):
                row.update({x: p[x] for x in ("sha256", "bytes", "width", "height", "checked") if x in p})
            if a.verify and (only is None or k in only):
                r = verify(url)
                row.update({x: r[x] for x in ("sha256", "bytes", "width", "height") if x in r},
                           checked=date.today().isoformat()) if r["ok"] else row.update(error=r["why"])
            out[v] = row
        c["images"] = out
    new_cards = sorted(k for k, c in cards.items() if k not in intel and c.get("type") != "Tower troop")
    new_forms = sorted(f"{k}:{v}" for k, c in cards.items() for v in ("evo", "hero")
                       if c[v] and v not in ((old["cards"].get(k) or {}).get("images") or {}))
    changed = sorted(f"{k}:{v}" for k, c in cards.items() for v, r in c["images"].items()
                     if ((old["cards"].get(k) or {}).get("images") or {}).get(v, {}).get("url") not in (None, r["url"]))
    print(f"{len(cards)} cards from {src['source']} (updated {src['updated']})")
    print("  cards not in card_intel.json:", new_cards or "none")
    print("  forms new since the last run:", new_forms or "none")
    print("  picture links changed:", changed or "none")
    if a.write:
        doc = {"what": "official card forms and picture links (scripts/update_official_assets.py); pictures are NOT "
                       "bundled: see docs/phase1-card-forms.md (Fan Content Policy)",
               "built": date.today().isoformat(), "catalog": src, "release_notes": RELEASE_NOTES,
               "policy": {"url": "https://supercell.com/en/fan-content-policy/", "read": "2026-12-08",
                          "blocks": "Supercell Assets may not be used in connection with Fan Content that contains "
                                    "automation software or bots; non-commercial; unofficial notice required"},
               "cards": cards}
        OUT.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("wrote", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
