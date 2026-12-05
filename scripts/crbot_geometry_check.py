"""Dry-run check of CR-Bot's tap layout on REAL battle screenshots (no input is ever sent).

  python scripts/crbot_geometry_check.py shot1.png [shot2.png ...]
  python scripts/crbot_geometry_check.py --adb [SERIAL]        # takes one screenshot of the phone over ADB (read only)

For each screenshot it picks the measured layout (royale.screen_geometry: 9:16 or 20:9), draws the tile grid, the
river line, the 4 hand-slot tap points and sample deploy points, and saves <name>_crbot_geometry.png next to it.
It also measures the river (blue water band) and the two bridges on the picture and compares them with the layout:
  river   PASS when the water band lies inside the two river tile rows
  bridges PASS when each bridge centre is within half a tile of lane tile 3 / 14
Send the saved pictures (and the printed JSON) to confirm the 20:9 profile before real taps are allowed on it.
"""
import argparse, json, subprocess, sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from royale.screen_geometry import Geometry

SAMPLES = {"left bridge (ours)": (3, 13), "right bridge (ours)": (14, 13), "in front of king": (8.5, 4),
           "left lane (theirs)": (3, 20), "right lane (theirs)": (14, 20)}


def landmarks(rgb, geometry):
    """Measured river band and bridge centres (frame fractions) next to what the layout predicts."""
    h, w, _ = rgb.shape
    r, g, b = (rgb[..., i].astype(int) for i in range(3))
    x0, y0, x1, y1 = geometry.arena()
    water = (b > 170) & (r < 120) & (b - r > 90)
    rows = water[:, int(w * (x0 + .1)):int(w * (x1 - .1))].mean(1)
    lo, hi = int(h * (y0 + .2 * (y1 - y0))), int(h * (y0 + .8 * (y1 - y0)))
    ys = np.where(rows[lo:hi] > .5)[0] + lo
    half_row = (geometry.tile(0, 15)[1] - geometry.tile(0, 16)[1]) / 2       # river = tile rows 15 and 16
    out = {"river_rows_predicted": [round(geometry.tile(0, 16)[1] - half_row, 4),
                                    round(geometry.tile(0, 15)[1] + half_row, 4)]}
    if not len(ys):
        out["river"] = "NOT FOUND (not a battle picture, or an unusual arena)"
        return out
    band = (ys.min() / h, ys.max() / h)
    top, bottom = out["river_rows_predicted"]
    out["river_measured"] = [round(band[0], 4), round(band[1], 4)]
    out["river"] = "PASS" if top - .005 <= band[0] and band[1] <= bottom + .005 else "FAIL"
    strip = rgb[ys.min():ys.max() + 1].astype(int)
    brown = ((strip[..., 0] > 120) & (strip[..., 0] - strip[..., 2] > 50) & (strip[..., 1] > 70)).mean(0)
    xs = np.where(brown > .5)[0]
    groups = [g for g in np.split(xs, np.where(np.diff(xs) > 5)[0] + 1) if len(g) > w * .02]
    centres = [g.mean() / w for g in groups]
    tile_w = (x1 - x0) / 18
    result = {}
    for name, lane in (("left", 3), ("right", 14)):
        want = geometry.tile(lane, 15.5)[0]
        near = min(centres, key=lambda c: abs(c - want), default=None)
        result[name] = {"predicted": round(want, 4), "measured": None if near is None else round(near, 4),
                        "status": "NOT FOUND" if near is None else "PASS" if abs(near - want) <= tile_w / 2 else "FAIL"}
    out["bridges"] = result
    return out


def check(path):
    image = Image.open(path).convert("RGB")
    w, h = image.size
    geometry = Geometry(w, h)
    report = {"file": str(path), "size": [w, h], "aspect_h_w": round(h / w, 4)}
    if not geometry.supported:
        report["layout"] = "NONE: no measured layout for this aspect ratio, CR-Bot will not play here"
        return report
    p = geometry.profile
    report.update(layout=p.name, verified=p.verified, source=p.source,
                  cards=[[round(v, 4) for v in geometry.card(i)] for i in range(4)],
                  samples={k: [round(v, 4) for v in geometry.tile(*t)] for k, t in SAMPLES.items()})
    report.update(landmarks(np.asarray(image), geometry))
    draw = ImageDraw.Draw(image)
    x0, y0, x1, y1 = geometry.arena()
    for i in range(19):
        x = (x0 + i * (x1 - x0) / 18) * w
        draw.line([(x, y0 * h), (x, y1 * h)], fill=(255, 255, 255), width=1)
    for j in range(33):
        y = (y0 + j * (y1 - y0) / 32) * h
        draw.line([(x0 * w, y), (x1 * w, y)], fill=(255, 255, 255), width=1)
    draw.rectangle([x0 * w, y0 * h, x1 * w, y1 * h], outline=(255, 209, 102), width=4)
    ry = geometry.river_y() * h
    draw.line([(0, ry), (w, ry)], fill=(63, 169, 255), width=3)
    r = max(6, w // 60)
    for i in range(4):
        cx, cy = geometry.card(i)
        draw.ellipse([cx * w - r, cy * h - r, cx * w + r, cy * h + r], outline=(74, 222, 128), width=4)
        draw.text((cx * w + r + 2, cy * h - r), f"slot {i}", fill=(74, 222, 128))
    for name, tile in SAMPLES.items():
        tx, ty = geometry.tile(*tile)
        draw.ellipse([tx * w - r, ty * h - r, tx * w + r, ty * h + r], outline=(255, 77, 77), width=4)
        draw.text((tx * w + r + 2, ty * h - r), name, fill=(255, 77, 77))
    out = Path(path).with_name(Path(path).stem + "_crbot_geometry.png")
    image.save(out)
    report["overlay"] = str(out)
    return report


def adb_screenshot(serial):
    from royale.android_phone import adb_executable
    args = [str(adb_executable())] + (["-s", serial] if serial else []) + ["exec-out", "screencap", "-p"]
    data = subprocess.run(args, capture_output=True, timeout=15, check=True).stdout
    out = Path.cwd() / "crbot_phone_screenshot.png"
    out.write_bytes(data)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("images", nargs="*")
    ap.add_argument("--adb", nargs="?", const="", help="take a screenshot from this ADB serial (or the only device)")
    a = ap.parse_args()
    paths = list(a.images)
    if a.adb is not None:
        paths.append(adb_screenshot(a.adb))
    if not paths:
        ap.error("give screenshots or --adb")
    reports = [check(p) for p in paths]
    print(json.dumps(reports, indent=1, ensure_ascii=False))
    bad = [r for r in reports if r.get("river") == "FAIL" or any(
        b["status"] == "FAIL" for b in (r.get("bridges") or {}).values())]
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
