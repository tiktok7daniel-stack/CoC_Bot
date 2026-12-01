"""Convert and validate deckshop-cards/cards.json metadata into obsidian_native_08/catalog.json.

Only card metadata is imported. Supercell card images inside deckshop-cards.zip are
explicitly excluded; Obsidian uses original monochrome SVG placeholders unless
authorized artwork is provided.
"""
import argparse
import hashlib
import json
import zipfile
from pathlib import Path

VALID_RARITIES = ("Common", "Rare", "Epic", "Legendary", "Champion")
VALID_VARIANTS = ("base", "evo", "hero")
VALID_KINDS = ("troop", "spell", "building")


def _infer_kind(card, base_card, old_by_id):
    cats = set(card.get("categories") or [])
    if not cats and base_card:
        cats = set(base_card.get("categories") or [])
    if "Spells" in cats:
        return "spell"
    if "Buildings" in cats:
        return "building"
    props = set(card.get("properties") or [])
    if "spell" in props:
        return "spell"
    if "building" in props or "defensive-building" in props:
        return "building"
    cid = card["slug"].replace("-", "_")
    if cid in old_by_id and old_by_id[cid].get("kind") in VALID_KINDS:
        return old_by_id[cid]["kind"]
    return "troop"


def build_catalog(zip_path: Path, old_catalog_path: Path | None = None) -> dict:
    old_by_id = {}
    old_data = {}
    if old_catalog_path and old_catalog_path.exists():
        old_data = json.loads(old_catalog_path.read_text(encoding="utf-8"))
        old_by_id = {c["id"]: c for c in old_data.get("cards", [])}

    with zipfile.ZipFile(zip_path) as zf:
        raw_cards_bytes = zf.read("deckshop-cards/cards.json")
        raw = json.loads(raw_cards_bytes.decode("utf-8"))
    cards_sha = hashlib.sha256(raw_cards_bytes).hexdigest()

    src_cards = raw["cards"]
    by_slug = {c["slug"]: c for c in src_cards}
    records = []
    seen_ids = set()

    for c in src_cards:
        slug = c["slug"].strip()
        variant = c["variant"]
        if variant not in VALID_VARIANTS:
            raise ValueError(f"Unsupported variant {variant!r} on {slug}")
        rarity = c["rarity"]
        if rarity not in VALID_RARITIES:
            raise ValueError(f"Unsupported rarity {rarity!r} on {slug}")

        card_id = slug.replace("-", "_")
        if card_id in seen_ids:
            raise ValueError(f"Duplicate card id: {card_id}")
        seen_ids.add(card_id)

        base_slug = slug[len(variant) + 1 :] if variant in ("evo", "hero") else ""
        base_card = by_slug.get(base_slug) if base_slug else None
        if variant in ("evo", "hero") and base_card is None:
            raise ValueError(f"Variant {slug} missing base card {base_slug}")

        kind = _infer_kind(c, base_card, old_by_id)
        elixir = c.get("elixir")
        if elixir is not None and (not isinstance(elixir, int) or elixir < 0):
            raise ValueError(f"Invalid elixir {elixir!r} on {slug}")

        old_rec = old_by_id.get(card_id) or (old_by_id.get("minipekka") if card_id == "mini_pekka" else {})
        cats = list(c.get("categories") or (base_card.get("categories") if base_card else []) or [])
        roles = list(c.get("roles") or [])
        props = list(c.get("properties") or [])

        records.append({
            "id": card_id,
            "slug": slug,
            "name": c["name"].strip(),
            "variant": variant,
            "baseId": base_slug.replace("-", "_") if base_slug else "",
            "rarity": rarity,
            "cost": elixir,
            "costLabel": str(elixir) if elixir is not None else "?",
            "kind": kind,
            "arena": (c.get("arena") or "").strip(),
            "categories": cats,
            "roles": roles,
            "properties": props,
            "record_id": int(old_rec.get("record_id", 0)),
            "artwork": "placeholder",
        })

    records.sort(key=lambda r: (r["name"].casefold(), r["id"]))
    counts = {v: sum(1 for r in records if r["variant"] == v) for v in VALID_VARIANTS}
    default_research = {
        "games": 440,
        "groups": 20,
        "restore": "7/8",
        "panels": [
            {"name": "M027", "games": 200, "score": 84.0, "scope": "Board vs masked Board"},
            {"name": "M028", "games": 200, "score": 63.5, "scope": "Board vs Policy · 5 groups"},
            {"name": "M029", "games": 240, "score": 53.333333333333336, "scope": "Board vs Policy · 15 groups"},
        ],
    }
    old_research = old_data.get("research") or {}
    has_valid_research = isinstance(old_research.get("games"), int) and old_research.get("available", True)
    research = old_research if has_valid_research else default_research
    sources = dict(old_data.get("sources") or {})
    sources["cards"] = cards_sha
    return {
        "version": f"deckshop-{raw['meta'].get('scraped_at', '2026-12-01')}",
        "meta": {
            "source": raw["meta"].get("source", "https://www.deckshop.pro/card/list"),
            "scraped_at": raw["meta"].get("scraped_at", "2026-12-01"),
            "total": len(records),
            "counts": counts,
            "artwork_policy": "Original monochrome SVG placeholders only; Supercell artwork excluded pending rights clearance.",
        },
        "cards": records,
        "research": research,
        "sources": sources,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--zip", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    catalog = build_catalog(args.zip, args.out if args.out.exists() else None)
    args.out.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("Wrote", args.out, "total=", catalog["meta"]["total"], "counts=", catalog["meta"]["counts"])


if __name__ == "__main__":
    main()
