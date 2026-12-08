"""Builds assets/royale/card_forms.json: which forms (normal / evolution / hero) each card really has, and why.

  python scripts/build_card_forms.py [--tables DIR] [--art CR_API_ASSETS]

One row per (card id, variant). Each answer is kept apart, because they are different questions:
  release   is the form in the game?  "confirmed" needs either an official Supercell release note naming it, or TWO
            independent kinds of evidence:
              (a) the game files have the form as a real card (its own card icon and text, in use), and
              (b) public evidence it is played or published: RoyaleAPI's card art, real decks of the public meta list,
                  or the official API listing (assets/royale/official_assets.json).
            Only one of them -> "unverified" (shown, marked, never used for automatic play). A table row, a PNG name
            or a simulator template alone proves nothing (the game files hold unreleased and placeholder forms).
            A confirmed release says nothing about vision, simulator or model support: those are separate answers.
  official_art the picture on Supercell's server (link, SHA-256, size) when the official data lists one. It is NOT
            bundled or shown: the Fan Content Policy does not allow Supercell pictures with bots (phase1 report).
  art       "original" (the form's own card picture in assets/royale/display), "unavailable" (no original picture:
            the interface says so and never passes the normal card off as this form), "capture" (only a low-resolution
            screen capture from the vision set), "missing".
  vision    the card reader has a picture of this form (assets/royale/cards, read only here).
  simulation the CRForge game tables have the form (the base card for "base").
Models that were trained with a form are answered at run time (royale/deck_support.form_models), not stored here.

Inputs (read only): assets/royale/card_intel.json, assets/royale/display/manifest.json, assets/royale/decks/meta_decks.json,
CRForge game tables (spells_evolved / spells_hero_form / spells_*), a local clone of RoyaleAPI/cr-api-assets (file names).
"""
import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
TABLES = "C:/AI/crforge-cache/tables/17.456.261209"
ART = "C:/AI/vendor-review/cr-api-assets"
VARIANT_TABLE = {"evo": ("spells_evolved.json", "EVO"), "hero": ("spells_hero_form.json", "HERO")}
CARD_ICON = ("_card", "_card_image", "_card_menu")


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower().replace(".", "").replace("'", "")).strip("-")
    return s


def table_forms(tables):
    """{(card key, variant): {"real": bool, "icon": str, "row": name}} from the game tables."""
    from royale.card_intel import key
    out = {}
    for variant, (fname, word) in VARIANT_TABLE.items():
        for name, row in json.loads((Path(tables) / fname).read_text(encoding="utf-8"))["rows"].items():
            c = row["columns"]
            icon = c.get("IconFile") or ""
            real = icon.endswith(CARD_ICON) and f"_{word}_" in (c.get("TID_INFO") or "") and not c.get("NotInUse") \
                and not c.get("NotVisible")
            out[(key(name.rsplit("_", 1)[0]), variant)] = {"real": real, "icon": icon, "row": name}
    base = set()
    for fname in ("spells_characters.json", "spells_buildings.json", "spells_other.json"):
        p = Path(tables) / fname
        if p.is_file():
            for name, row in json.loads(p.read_text(encoding="utf-8"))["rows"].items():
                if not row["columns"].get("NotInUse"):
                    base.add(key(name))
    return out, base


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", default=TABLES)
    ap.add_argument("--art", default=ART)
    a = ap.parse_args(argv)
    from royale import card_intel
    from royale.card_intel import key
    tables = Path(a.tables)
    tver = (tables / "build.properties").read_text(encoding="utf-8") if (tables / "build.properties").is_file() else ""
    tver = (re.search(r"version\s*=\s*(\S+)", tver) or re.search(r"(\d+\.\d+\.\d+)", tables.name))
    tver = tver.group(1) if tver else tables.name
    forms_in_tables, base_in_tables = table_forms(tables)
    art_files = {p.stem for p in (Path(a.art) / "cards").glob("*.png")}
    art_commit = ""
    head = Path(a.art) / ".git" / "HEAD"
    if head.is_file():
        import subprocess
        art_commit = subprocess.run(["git", "-C", a.art, "rev-parse", "--short", "HEAD"], capture_output=True,
                                    text=True).stdout.strip()
    man = json.loads((ROOT / "assets/royale/display/manifest.json").read_text(encoding="utf-8"))
    pics = {(p["key"], p["variant"]): p for p in man["pictures"]}
    meta = json.loads((ROOT / "assets/royale/decks/meta_decks.json").read_text(encoding="utf-8"))
    in_decks = {}
    for d in meta["decks"]:
        for c in d["cards"]:
            k, _, v = c.partition(":")
            in_decks[(key(k), v or "base")] = in_decks.get((key(k), v or "base"), 0) + 1
    vision_dir = ROOT / "assets/royale/cards"
    off_path = ROOT / "assets/royale/official_assets.json"
    official = json.loads(off_path.read_text(encoding="utf-8")) if off_path.is_file() else {"cards": {}, "release_notes": []}
    notes = {}
    for n in official.get("release_notes", []):
        for k, v in n["forms"]:
            notes[(k, v)] = n
    listed = {}
    for k, c in official["cards"].items():
        for v in ("base", "evo", "hero"):
            if v == "base" or c.get(v):
                listed[(k, v)] = (c.get("images") or {}).get(v)
    off_when = (official.get("catalog") or {}).get("updated")

    cards, counts = {}, {}
    for row in card_intel.cards(playable=True):
        k = row["key"]
        internal = key(row.get("internal") or k)
        out = []
        for variant in ("base", "evo", "hero"):
            if variant == "base":
                files = internal in base_in_tables or k in base_in_tables or row.get("crforge_cost") is not None
                t = None
            else:
                t = forms_in_tables.get((internal, variant)) or forms_in_tables.get((k, variant))
                files = bool(t and t["real"])
                if variant == "hero" and row.get("rarity") == "Champion":
                    continue                     # a Champion's ability is part of the card, not a hero form
            s = slug(row["name"])
            art_name = s if variant == "base" else f"{s}-ev1" if variant == "evo" else f"{s}-hero"
            art = art_name in art_files
            decks = in_decks.get((k, variant), 0)
            api = (k, variant) in listed
            note = notes.get((k, variant))
            if variant != "base" and not (files or art or decks or api or note):
                continue                         # no evidence of any kind: the card has no such form
            evidence = []
            if files:
                evidence.append(f"game files {tver}" + (f" ({t['row']}, icon {t['icon']})" if t else ""))
            if art:
                evidence.append(f"RoyaleAPI card art {art_commit or ''}".strip())
            if decks:
                evidence.append(f"{decks} public meta decks")
            if api:
                evidence.append(f"official API catalog ({off_when})")
            if note:
                evidence.append(f"official release notes {note['date']}: {note['url']}")
            public = art or decks > 0 or api
            release = "confirmed" if (files and public) or note else "unverified"
            if variant == "base" and public and not files:
                release = "confirmed"            # a base card in public decks or art; tables may lag behind
            why = ("announced in the official release notes" if note and not (files and public) else
                   "game files and public use agree") if release == "confirmed" else (
                "only in the game files: not seen in public decks or published art" if files else
                "seen in public decks or art, but the game files do not have it as a real card")
            pic = pics.get((k, variant))
            vname = row.get("vision_name")
            if pic:
                art_state, art_file = "original", f"assets/royale/display/{pic['file']}"
            elif variant == "base" and vname and (vision_dir / f"{vname}.jpg").is_file():
                art_state, art_file = "capture", f"assets/royale/cards/{vname}.jpg"
            else:
                art_state, art_file = ("unavailable" if release == "confirmed" else "missing"), None
            vsuffix = {"base": "", "evo": "_ev1", "hero": "_hero"}[variant]
            vision = bool(vname and (vision_dir / f"{vname}{vsuffix}.jpg").is_file())
            img = listed.get((k, variant)) or {}
            official_art = {x: img[x] for x in ("url", "sha256", "width", "height", "bytes", "checked") if x in img} or None
            if art_state != "original" and official_art:
                art_source = ("official picture exists on api-assets.clashroyale.com" +
                              (" (SHA-256 checked)" if official_art.get("sha256") else "") +
                              "; not bundled: the Supercell Fan Content Policy does not allow its use with bots")
            elif art_state not in ("original", "capture") and release == "confirmed":
                art_source = "no official picture link found (official catalog " + str(off_when) + ")"
            else:
                art_source = None
            out.append({"variant": variant, "variant_id": f"{row['id']}:{variant}", "release": release, "why": why,
                        "evidence": evidence, "art": art_state, "art_file": art_file,
                        "art_source": (f"RoyaleAPI/cr-api-assets {pic.get('source_file')}" if pic else
                                       "vision screen capture (low resolution)" + ("; " + art_source if art_source else "")
                                       if art_state == "capture" else art_source),
                        "official_art": official_art,
                        "vision": vision, "simulation": bool(files) if variant != "base" else bool(files)})
            counts[(variant, release, art_state)] = counts.get((variant, release, art_state), 0) + 1
        cards[k] = {"id": row["id"], "name": row["name"], "rarity": row.get("rarity"), "forms": out,
                    **({"id_inferred": True} if row.get("id_inferred") else {})}

    doc = {
        "what": "forms of each card and the evidence for each answer (scripts/build_card_forms.py)",
        "built": date.today().isoformat(),
        "game_version": {"card_data": card_intel.meta().get("version"), "game_tables": tver},
        "rule": "release confirmed = official release notes name it, OR game files have the form as a real card AND "
                "public decks, published art or the official API list it. Release is not vision/simulator/model support",
        "sources": {"game_tables": str(tables).replace("\\", "/"), "art": f"RoyaleAPI/cr-api-assets {art_commit}",
                    "official": f"assets/royale/official_assets.json (catalog {off_when}, release notes)",
                    "decks": "assets/royale/decks/meta_decks.json", "licence": man.get("licence")},
        "counts": {"/".join(k): v for k, v in sorted(counts.items())},
        "cards": cards,
    }
    path = ROOT / "assets/royale/card_forms.json"
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(path, len(cards), "cards")
    for k, v in sorted(counts.items()):
        print(" ", *k, v)
    return 0


if __name__ == "__main__":
    sys.exit(main())
