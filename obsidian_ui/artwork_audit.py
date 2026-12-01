"""Audit authorized SVG placeholders vs CoC_Bot repository card artwork."""
import json
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from PIL import Image

OBS_ROOT = Path(__file__).resolve().parent
REPO_ROOT = OBS_ROOT.parent
APP_ROOT = OBS_ROOT / "obsidian_native_08"
OUT = OBS_ROOT / "results" / "artwork_audit.json"


def run_audit():
    svg_dir = APP_ROOT / "qml" / "icons"
    svg_records = []
    for p in sorted(svg_dir.glob("*.svg")):
        raw = p.read_text(encoding="utf-8")
        tree = ET.fromstring(raw)
        stripped = raw.replace("http://www.w3.org/2000/svg", "")
        has_script = any(tok in stripped.lower() for tok in ("<script", "onload=", "onclick=", "<foreignobject", "http://", "https://"))
        svg_records.append({
            "file": p.name,
            "bytes": p.stat().st_size,
            "viewBox": tree.attrib.get("viewBox"),
            "valid_xml": tree.tag.endswith("svg"),
            "clean_local_vector": not has_script,
        })

    catalog = json.loads((APP_ROOT / "catalog.json").read_text(encoding="utf-8"))
    cards_dir = REPO_ROOT / "assets" / "royale" / "cards"
    jpgs = sorted(cards_dir.glob("*.jpg"))
    size_hist = Counter()
    corrupt = []
    for p in jpgs:
        try:
            with Image.open(p) as im:
                size_hist[f"{im.width}x{im.height}"] += 1
        except Exception as exc:
            corrupt.append({"file": p.name, "error": str(exc)})

    matched = 0
    missing = []
    for card in catalog["cards"]:
        slug = card["id"].replace("-", "_")
        if (cards_dir / f"{slug}.jpg").exists() or (cards_dir / f"{card['id']}.jpg").exists():
            matched += 1
        else:
            missing.append(card["id"])

    report = {
        "obsidian_shipped_artwork": {
            "mode": "original_monochrome_svg_placeholders",
            "svg_count": len(svg_records),
            "all_valid_and_clean": all(r["valid_xml"] and r["clean_local_vector"] for r in svg_records),
            "svgs": svg_records,
            "rights_status": "Original project vectors; safe for distribution.",
        },
        "repo_card_jpg_inventory": {
            "path": "assets/royale/cards",
            "total_jpg": len(jpgs),
            "corrupt_count": len(corrupt),
            "corrupt": corrupt,
            "dimensions_histogram": dict(size_hist),
            "catalog_cards_total": len(catalog["cards"]),
            "catalog_cards_matched": matched,
            "catalog_cards_missing": missing,
            "notice_provenance": "assets/royale/NOTICE.md (ClashRoyaleBuildABot MIT / RoyaleAPI cr-api-assets under Supercell Fan Content Policy + 1 user screenshot crop)",
            "redistribution_decision": "NOT bundled into standalone obsidian_ui due to Supercell Fan Content Policy constraints; geometric SVG placeholders retained.",
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "svg_count": report["obsidian_shipped_artwork"]["svg_count"],
        "svg_clean": report["obsidian_shipped_artwork"]["all_valid_and_clean"],
        "repo_jpg_total": report["repo_card_jpg_inventory"]["total_jpg"],
        "repo_jpg_corrupt": report["repo_card_jpg_inventory"]["corrupt_count"],
        "repo_jpg_sizes": report["repo_card_jpg_inventory"]["dimensions_histogram"],
        "catalog_matched": f"{matched}/{len(catalog['cards'])}",
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_audit())
