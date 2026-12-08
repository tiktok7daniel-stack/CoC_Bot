"""Builds the DISPLAY card pictures of the interface (never used by vision, training or card recognition).

  python scripts/build_display_assets.py SRC_CR_API_ASSETS [--check]

SRC is a local clone of RoyaleAPI/cr-api-assets (sparse "cards" is enough; their README asks to clone, not hotlink).
For every row of assets/royale/card_intel.json (the one card table) it picks:
  base  <slug>.png
  evo   <slug>-ev1.png   only when the game data has an evolution for the card
  hero  <slug>-hero.png  only when the game data has a hero form for the card
A form the game has but no picture exists for is written down as missing (the interface shows the base picture
with the form's badge, and says so); a picture whose form the game data does not have is not used.
Pictures are copied byte for byte (no resizing, no upscaling, no re-encoding).

Output: assets/royale/display/cards/<key>[.evo|.hero].png and assets/royale/display/manifest.json (id, variant,
file, sha256, size, source commit, licence). --check verifies every file against the manifest (exit 1 on a mismatch).
The vision pictures (assets/royale/cards/*.jpg) are not read or changed.
"""
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "royale" / "display"
LICENCE = ("Supercell Fan Content Policy (https://supercell.com/en/fan-content-policy/): fan, non-commercial use, "
           "not affiliated with or endorsed by Supercell. Pictures from RoyaleAPI/cr-api-assets.")
SLUG_FIX = {"pekka": "pekka", "mini-pekka": "mini-pekka", "x-bow": "x-bow", "the-log": "the-log"}


def slug(name):
    s = name.lower().replace(".", "").replace("'", "")
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    return SLUG_FIX.get(s, s)


def png_size(path):
    with open(path, "rb") as f:
        head = f.read(24)
    return struct.unpack(">II", head[16:24])


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check():
    man = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    bad = [e["file"] for e in man["pictures"] if not (OUT / e["file"]).is_file() or sha(OUT / e["file"]) != e["sha256"]]
    print(f"{len(man['pictures'])} pictures, {len(bad)} bad", *bad[:10], sep="\n")
    return 1 if bad else 0


def main(argv):
    if "--check" in argv:
        return check()
    src = Path(argv[0]) / "cards"
    if not src.is_dir():
        sys.exit(f"no cards folder in {argv[0]}")
    commit = subprocess.run(["git", "-C", argv[0], "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    table = json.loads((ROOT / "assets/royale/card_intel.json").read_text(encoding="utf-8"))
    dest = OUT / "cards"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    pictures, missing, unmatched = [], [], []
    for key, row in sorted(table["cards"].items()):
        if not row.get("id"):
            continue
        s = slug(row["name"])
        if not (src / f"{s}.png").is_file():
            vision = ROOT / "assets/royale/cards" / f"{row.get('vision_name')}.jpg"
            unmatched.append({"key": key, "name": row["name"], "slug": s, "playable": bool(row.get("playable")),
                              "fallback": f"assets/royale/cards/{vision.name}" if row.get("vision_name")
                              and vision.is_file() else None})
            continue
        forms = [("base", f"{s}.png")]
        if row.get("evolution"):
            forms.append(("evo", f"{s}-ev1.png"))
        if row.get("hero") and row.get("rarity") != "Champion":   # a champion's ability is not a separate form
            forms.append(("hero", f"{s}-hero.png"))
        for variant, name in forms:
            p = src / name
            if not p.is_file():
                missing.append({"key": key, "id": row["id"], "variant": variant, "expected": name})
                continue
            out = f"cards/{key}{'' if variant == 'base' else '.' + variant}.png"
            shutil.copyfile(p, OUT / out)
            w, h = png_size(p)
            pictures.append({"key": key, "id": row["id"], "name": row["name"], "variant": variant,
                             "variant_id": f"{row['id']}:{variant}", "file": out, "sha256": sha(OUT / out),
                             "width": w, "height": h, "bytes": p.stat().st_size, "source_file": name})
    man = {"what": "display pictures for the interface only (vision uses assets/royale/cards)",
           "built": time.strftime("%Y-%m-%d"), "source": "https://github.com/RoyaleAPI/cr-api-assets",
           "source_commit": commit, "licence": LICENCE, "card_table": "assets/royale/card_intel.json",
           "game_version": table.get("version"), "pictures": pictures, "missing_forms": missing,
           "cards_without_picture": unmatched}
    (OUT / "manifest.json").write_text(json.dumps(man, indent=1), encoding="utf-8")
    (OUT / "NOTICE.md").write_text(
        "# Display card pictures\n\n" + LICENCE + f"\n\nSource commit `{commit}`. Interface only: the vision, training "
        "and card-recognition pictures are `assets/royale/cards/` and were not changed.\n", encoding="utf-8")
    print(f"{len(pictures)} pictures; {len(missing)} forms without a picture; {len(unmatched)} cards without a picture")
    for u in unmatched:
        if u["playable"]:
            print("  no picture:", u)
    for m in missing:
        print("  missing form:", m)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
