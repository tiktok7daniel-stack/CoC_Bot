"""Auto-labeling paired dataset builder for Track 2 (Root Memory -> Screen Vision).

Synchronizes 1080x1920 MuMu frames with exact read-only memory_policy snapshots to:
1. Export privacy-redacted YOLO training images and labels for modern troops,
   buildings, towers, evolutions, heroes, and flying spell projectiles.
2. Automatically harvest deck hand-card portrait templates per card_id.
3. Support both offline extraction from saved battle folders and fast read-only
   live recording (works during live battles or in-game Battle Log / TV Royale replays).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import numpy as np
from PIL import Image

from .install_config import ROOT
from .memory_policy import CARDS, Encoder, parse_snapshot
from .schema_tables import BASE_SCHEMA, infer_snapshot_schema, normalize_schema, resolve_schema
from .mouse_input import LOGICAL_HEIGHT, LOGICAL_WIDTH
from .tower_types import ARENA_TOWERS, KING_TOWERS
from .vision_hud import HAND_BOXES, VisualHudReader, compare_with_snapshot

# Arena projection matching memory_play.screen_xy:
#   screen_x = 80 + (canonical_x / 18000) * 920
#   screen_y = 1488 - (canonical_y / 1000) * 41.4
ARENA_X0 = 80.0
ARENA_W = 920.0
ARENA_Y0 = 1488.0
TILE_PX_Y = 41.4
TILE_PX_X = ARENA_W / 18.0
HEADER_REDACT_HEIGHT = 200
ARENA_CROP = (20, 100, 1060, 1550)


def canonical_to_pixel(canonical_x: float, canonical_y: float) -> tuple[float, float]:
    px = ARENA_X0 + (float(canonical_x) / 18000.0) * ARENA_W
    py = ARENA_Y0 - (float(canonical_y) / 1000.0) * TILE_PX_Y
    return px, py


def load_entity_geometry() -> dict[str, dict]:
    """Load collision radii and flying heights from pinned classic tables."""
    geom: dict[str, dict] = {}
    for table_name in ('characters', 'buildings'):
        path = ROOT / f'runtime/classic-tables/{table_name}.json'
        if not path.is_file():
            continue
        rows = json.loads(path.read_text(encoding='utf-8')).get('rows', {})
        for name, entry in rows.items():
            cols = entry.get('columns', {}) if isinstance(entry, dict) else {}
            geom[name] = dict(
                radius=int(cols.get('CollisionRadius') or 500),
                air=bool((cols.get('FlyingHeight') or 0) > 0),
                building=(table_name == 'buildings'),
                base_hp=int(cols.get('Hitpoints') or 0),
                base_shield=int(cols.get('ShieldHitpoints') or 0),
            )
    return geom


def project_entity_box(entity: dict, own: int, geom: dict[str, dict], *, is_projectile: bool = False) -> dict | None:
    """Project one memory entity or projectile to a 1080x1920 pixel bbox + metadata."""
    name = str(entity.get('name') or '')
    if not name:
        return None
    cx_u, cy_u = Encoder.canonical(entity, own)
    px, py = canonical_to_pixel(cx_u, cy_u)
    if not (-40 <= px <= LOGICAL_WIDTH + 40 and 40 <= py <= 1620):
        return None

    info = geom.get(name, {})
    radius = info.get('radius', 500)
    air = bool(info.get('air', False))
    building = bool(info.get('building', False)) or name in ARENA_TOWERS

    if name in KING_TOWERS:
        bw, bh = 185.0, 215.0
        y_shift = -25.0
    elif name in ARENA_TOWERS:
        bw, bh = 135.0, 165.0
        y_shift = -20.0
    elif is_projectile:
        pr = float(entity.get('radius') or 0)
        bw = max(68.0, min(260.0, (pr / 1000.0) * TILE_PX_X * 1.4)) if pr > 0 else 78.0
        bh = bw
        y_shift = -12.0
    elif building:
        scale = max(0.8, min(2.4, radius / 600.0))
        bw, bh = 88.0 * scale, 96.0 * scale
        y_shift = -18.0
    else:
        scale = max(0.65, min(2.2, radius / 500.0))
        bw, bh = 68.0 * scale, 82.0 * scale
        # Visual sprites (especially flying units) render above their ground shadow anchor.
        y_shift = -58.0 if air else -22.0

    cy = py + y_shift
    x1 = max(0.0, min(float(LOGICAL_WIDTH - 1), px - bw / 2.0))
    y1 = max(0.0, min(float(LOGICAL_HEIGHT - 1), cy - bh / 2.0))
    x2 = max(x1 + 4.0, min(float(LOGICAL_WIDTH), px + bw / 2.0))
    y2 = max(y1 + 4.0, min(float(LOGICAL_HEIGHT), cy + bh / 2.0))

    side = int(entity.get('owner', 0) != own)
    return dict(
        name=name,
        side=side,
        label=f'{name}__{"enemy" if side else "own"}',
        kind='projectile' if is_projectile else ('tower' if name in ARENA_TOWERS else ('building' if building else 'troop')),
        air=air,
        canonical=[int(cx_u), int(cy_u)],
        bbox_px=[round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
        yolo=[
            round(((x1 + x2) / 2.0) / LOGICAL_WIDTH, 6),
            round(((y1 + y2) / 2.0) / LOGICAL_HEIGHT, 6),
            round((x2 - x1) / LOGICAL_WIDTH, 6),
            round((y2 - y1) / LOGICAL_HEIGHT, 6),
        ],
        hp=entity.get('hp'),
        max_hp=entity.get('max_hp'),
    )


def redact_identity_header(rgb: np.ndarray) -> np.ndarray:
    """Replace the top identity header (0..200px) with opaque neutral pixels."""
    out = np.array(rgb, copy=True)
    # Keep the match clock box (920..1065, 48..113) intact while redacting player names/clans.
    clock_backup = out[44:120, 910:1075].copy()
    out[:HEADER_REDACT_HEIGHT, :] = (18, 22, 28)
    out[44:120, 910:1075] = clock_backup
    return out


class VisionDatasetWriter:
    """Writes synchronized YOLO images/labels, rich annotations, and hand templates."""

    def __init__(self, output_dir: Path, *, redact_header: bool = True, harvest_hand_templates: bool = True):
        self.root = Path(output_dir)
        self.images_dir = self.root / 'images'
        self.labels_dir = self.root / 'labels'
        self.meta_dir = self.root / 'annotations'
        self.templates_dir = self.root / 'hand_templates'
        for d in (self.images_dir, self.labels_dir, self.meta_dir):
            d.mkdir(parents=True, exist_ok=True)
        if harvest_hand_templates:
            self.templates_dir.mkdir(parents=True, exist_ok=True)
        self.redact_header = redact_header
        self.harvest_hand_templates = harvest_hand_templates
        self.geom = load_entity_geometry()
        self.class_to_id: dict[str, int] = {}
        self.template_counts: dict[int, int] = {}
        self.template_index: list[dict] = []
        self.samples = 0
        self.max_templates_per_card = 8

        classes_file = self.root / 'classes.json'
        if classes_file.is_file():
            names = json.loads(classes_file.read_text(encoding='utf-8'))
            self.class_to_id = {name: i for i, name in enumerate(names)}
        idx_file = self.templates_dir / 'index.json'
        if harvest_hand_templates and idx_file.is_file():
            self.template_index = json.loads(idx_file.read_text(encoding='utf-8'))
            for rec in self.template_index:
                cid = int(rec['card_id'])
                self.template_counts[cid] = self.template_counts.get(cid, 0) + 1

    def _class_id(self, label: str) -> int:
        if label not in self.class_to_id:
            self.class_to_id[label] = len(self.class_to_id)
        return self.class_to_id[label]

    def add_sample(
        self,
        sample_id: str,
        rgb: np.ndarray,
        snapshot: dict,
        *,
        stable_hand: bool = True,
        extra_meta: dict | None = None,
    ) -> dict:
        if rgb.shape != (LOGICAL_HEIGHT, LOGICAL_WIDTH, 3):
            raise ValueError('Dataset frame must be 1920x1080x3 RGB')
        own = int(snapshot['own'])
        boxes = []
        for ent in snapshot.get('entities', []):
            b = project_entity_box(ent, own, self.geom, is_projectile=False)
            if b is not None:
                boxes.append(b)
        for proj in snapshot.get('projectiles', []):
            b = project_entity_box(proj, own, self.geom, is_projectile=True)
            if b is not None:
                boxes.append(b)

        yolo_lines = []
        for b in boxes:
            cid = self._class_id(b['label'])
            b['class_id'] = cid
            cx, cy, w, h = b['yolo']
            yolo_lines.append(f'{cid} {cx:.6f} {cy:.6f} {w:.6f} {h:.6f}')

        img_to_save = redact_identity_header(rgb) if self.redact_header else rgb
        img_path = self.images_dir / f'{sample_id}.jpg'
        Image.fromarray(img_to_save, mode='RGB').save(img_path, format='JPEG', quality=92)
        (self.labels_dir / f'{sample_id}.txt').write_text('\n'.join(yolo_lines), encoding='utf-8')

        if self.harvest_hand_templates and stable_hand:
            deck = snapshot.get('deck', [])
            hand_slots = snapshot.get('hand_slots', [])
            if len(hand_slots) == 4 and len(deck) == 8:
                pil_img = Image.fromarray(rgb, mode='RGB')
                for slot, deck_idx in enumerate(hand_slots):
                    card_id = int(deck[deck_idx]['card_id'])
                    if self.template_counts.get(card_id, 0) >= self.max_templates_per_card:
                        continue
                    fname = f'card-{card_id}-{self.template_counts.get(card_id, 0):02d}.png'
                    pil_img.crop(HAND_BOXES[slot]).save(self.templates_dir / fname, format='PNG')
                    self.template_counts[card_id] = self.template_counts.get(card_id, 0) + 1
                    self.template_index.append(dict(card_id=card_id, path=fname, slot=slot, sample=sample_id))

        record = dict(
            sample_id=sample_id,
            tick=int(snapshot['tick']),
            own=own,
            deck_name=snapshot.get('deck_name'),
            elixir=int(snapshot['elixir']),
            hand_card_ids=[int(snapshot['deck'][i]['card_id']) for i in snapshot.get('hand_slots', [])],
            box_count=len(boxes),
            boxes=boxes,
            redacted=self.redact_header,
            **(extra_meta or {}),
        )
        (self.meta_dir / f'{sample_id}.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
        self.samples += 1
        return record

    def finalize(self) -> dict:
        ordered = [name for name, _ in sorted(self.class_to_id.items(), key=lambda kv: kv[1])]
        (self.root / 'classes.json').write_text(json.dumps(ordered, indent=2), encoding='utf-8')
        names_yaml = '\n'.join(f'  {i}: {name}' for i, name in enumerate(ordered))
        (self.root / 'dataset.yaml').write_text(
            f'path: {self.root.resolve().as_posix()}\ntrain: images\nval: images\nnames:\n{names_yaml}\n',
            encoding='utf-8',
        )
        if self.harvest_hand_templates:
            (self.templates_dir / 'index.json').write_text(json.dumps(self.template_index, indent=2), encoding='utf-8')
        summary = dict(
            samples=self.samples,
            classes=len(ordered),
            harvested_templates=len(self.template_index),
            distinct_template_cards=len(self.template_counts),
        )
        (self.root / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
        return summary


def export_from_recordings(
    recordings_root: Path,
    output_dir: Path,
    *,
    max_skew_ms: float = 200.0,
    allowed_card_levels=tuple(range(1, 17)),
    shadow_hud: bool = False,
) -> dict:
    """Pair saved frame-t*.png captures with nearest exact observation in events.jsonl."""
    writer = VisionDatasetWriter(output_dir)
    hud_reader = VisualHudReader(enable_ocr=False) if shadow_hud else None
    hud_reports = []
    class_counts: dict[str, int] = {}
    kind_counts: dict[str, int] = {}
    deck_counts: dict[str, int] = {}
    games_scanned = 0
    for events_path in sorted(Path(recordings_root).rglob('events.jsonl')):
        game_dir = events_path.parent
        frames = sorted(game_dir.glob('frame-t*.png'))
        if not frames:
            continue
        frame_metas = []
        for fp in frames:
            sidecar = fp.with_suffix('.json')
            if not sidecar.is_file():
                continue
            try:
                meta = json.loads(sidecar.read_text(encoding='utf-8'))
                t_mid = (int(meta['capture_started_ns']) + int(meta['capture_ended_ns'])) / 2.0
                frame_metas.append((fp, t_mid))
            except (OSError, ValueError, KeyError):
                continue
        if not frame_metas:
            continue
        games_scanned += 1
        own = 1
        game_schema = None
        for meta_candidate in (game_dir / 'metadata.json', game_dir / 'replay' / 'metadata.json'):
            if meta_candidate.is_file():
                try:
                    game_schema = resolve_schema(json.loads(meta_candidate.read_text(encoding='utf-8')))
                except (OSError, ValueError):
                    game_schema = None
                break
        # Keep only the single closest raw observation per frame timestamp so we
        # don't pay full snapshot decoding on thousands of unframed ticks.
        best_obs: list[tuple[float, dict | None]] = [(float('inf'), None) for _ in frame_metas]
        max_skew_ns = float(max_skew_ms) * 1e6
        with events_path.open('r', encoding='utf-8', errors='replace') as handle:
            for line in handle:
                if '"match_verified"' in line:
                    try:
                        ev = json.loads(line)
                        if ev.get('kind') == 'match_verified' and ev.get('own') in (0, 1):
                            own = int(ev['own'])
                    except ValueError:
                        pass
                    continue
                if '"observation"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if ev.get('kind') != 'observation':
                    continue
                raw_snap = ev.get('snapshot')
                if not isinstance(raw_snap, dict):
                    continue
                obs_mid = (int(raw_snap['started_ns']) + int(raw_snap['ended_ns'])) / 2.0
                for idx, (_, t_mid) in enumerate(frame_metas):
                    diff = abs(obs_mid - t_mid)
                    if diff < best_obs[idx][0] and diff <= max_skew_ns:
                        best_obs[idx] = (diff, raw_snap)
        for (frame_path, _), (skew_ns, raw_snap) in zip(frame_metas, best_obs):
            if raw_snap is None:
                continue
            try:
                nearest = decode_dataset_snapshot(
                    raw_snap,
                    own=own,
                    allowed_card_levels=allowed_card_levels,
                    schema=game_schema,
                )
            except ValueError:
                continue
            if nearest.get('finalized'):
                continue
            with Image.open(frame_path) as im:
                rgb = np.asarray(im.convert('RGB'), dtype=np.uint8)
            if rgb.shape != (LOGICAL_HEIGHT, LOGICAL_WIDTH, 3):
                continue
            skew_ms = skew_ns / 1e6
            sample_id = f'{game_dir.parent.name[:12]}-{game_dir.name}-{frame_path.stem}'
            extra = dict(skew_ms=round(skew_ms, 2))
            if hud_reader is not None and len(nearest.get('deck', [])) == 8 and len(nearest.get('hand_slots', [])) == 4:
                rep = compare_with_snapshot(hud_reader.read(rgb, read_towers=False), nearest)
                hud_reports.append(rep)
                extra['hud_shadow'] = rep
            rec = writer.add_sample(sample_id, rgb, nearest, stable_hand=True, extra_meta=extra)
            dname = rec.get('deck_name') or 'unknown'
            deck_counts[dname] = deck_counts.get(dname, 0) + 1
            for b in rec['boxes']:
                class_counts[b['label']] = class_counts.get(b['label'], 0) + 1
                kind_counts[b['kind']] = kind_counts.get(b['kind'], 0) + 1
    summary = writer.finalize()
    summary['games_scanned'] = games_scanned
    summary['kind_counts'] = kind_counts
    summary['deck_counts'] = dict(sorted(deck_counts.items(), key=lambda kv: -kv[1]))
    summary['top_classes'] = dict(sorted(class_counts.items(), key=lambda kv: -kv[1])[:40])
    summary['total_boxes'] = sum(class_counts.values())
    if hud_reports:
        errs = sorted(r['elixir_abs_error'] for r in hud_reports)
        n = len(errs)
        summary['hud_shadow'] = dict(
            frames=n,
            mean_elixir_abs_error=round(sum(errs) / n, 3),
            median_elixir_abs_error=round(errs[n // 2], 3),
            p95_elixir_abs_error=round(errs[int(n * 0.95)], 3),
            hand_exact_rate=round(sum(1 for r in hud_reports if r['hand_exact_match']) / n, 4),
            hand_slot_accuracy=round(sum(r['hand_slot_matches'] for r in hud_reports) / (4 * n), 4),
        )
    (writer.root / 'summary.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    return summary


def decode_dataset_snapshot(
    raw_snapshot: dict,
    own: int = 1,
    allowed_card_levels=tuple(range(1, 17)),
    schema: str | None = None,
) -> dict:
    """Parse a memory snapshot for dataset labeling, supporting both catalog and arbitrary decks."""
    effective_schema = normalize_schema(schema) if schema is not None else infer_snapshot_schema(raw_snapshot)
    schema_kw = {'schema': effective_schema} if effective_schema != BASE_SCHEMA else {}
    try:
        return parse_snapshot(raw_snapshot, own=own, allowed_card_levels=allowed_card_levels, **schema_kw)
    except ValueError as err:
        if 'Unsupported eight-card combination' not in str(err):
            raise
    from .memory_observe import decode as decode_entity
    from .projectiles import decode as decode_projectile

    version = raw_snapshot.get('game_version', 160635013)
    explicit_abi = raw_snapshot.get('abi')
    abi = explicit_abi or 'x86_64'
    worlds = [r for r in raw_snapshot['rows'] if r.get('kind') == 'world']
    states = [r for r in raw_snapshot['rows'] if r.get('kind') == 'state']
    if len(worlds) != 1 or len(states) != 1:
        raise ValueError('Ambiguous world/state')
    w, st = worlds[0], states[0]
    if st['tick'] != st['tick_after']:
        raise ValueError('Snapshot crossed simulation tick')
    tick = int(st['tick'])
    entities = []
    projectiles = []
    candidates = [r for r in raw_snapshot['rows'] if r.get('candidate')]
    for r in candidates:
        if r.get('manager_vector_count') != len(candidates) or r.get('membership_matches') != 1:
            raise ValueError('Object vector changed during read')
        if 'hp' not in r:
            p = decode_projectile(r, version, tick, abi, verified_abi=explicit_abi, **schema_kw)
            if p is not None:
                projectiles.append(p)
            continue
        e = decode_entity(r, version=version)
        e.update(hp=r['hp'], max_hp=r['max_hp'])
        entities.append(e)
    return dict(
        tick=tick,
        own=own,
        finalized=bool(w.get('finalized_candidate')),
        deck_name=None,
        deck=w.get('deck', []),
        hand_slots=w.get('hand_slots', []),
        elixir=int(w.get('elixir_raw_candidate', 0)),
        entities=entities,
        projectiles=projectiles,
    )


def record_live_paired(
    output_dir: Path,
    *,
    fps: float = 2.0,
    seconds: float = 180.0,
    own: int = 1,
    allowed_card_levels=tuple(range(1, 17)),
    schema: str | None = None,
) -> dict:
    """Read-only high-FPS paired recorder using WindowCapture + memory Reader.

    Sends zero inputs. Works during live matches or while watching in-game
    Battle Log / TV Royale replays in MuMu RoyalMind-Official.
    """
    from .device import FastIO
    from .memory_state import Reader
    from .window_capture import WindowCapture

    reader = Reader(early_deployments=False, combat_fields=False)
    reader.device.verify_calibration()
    reader.verify_build()
    discovered = reader.discover(deadline=time.monotonic() + 10.0)
    address = discovered['address']
    reader.own = own
    capture = WindowCapture(reader.device)
    fast = FastIO(reader.device, enable_taps=False)
    reader.fast = fast
    writer = VisionDatasetWriter(output_dir)
    interval = 1.0 / max(0.2, min(10.0, float(fps)))
    deadline = time.monotonic() + float(seconds)
    last_tick = -1
    try:
        while time.monotonic() < deadline:
            t0 = time.monotonic()
            try:
                raw_before = reader.command('state', address)
                snap_before = decode_dataset_snapshot(raw_before, own=own, allowed_card_levels=allowed_card_levels, schema=schema)
                if snap_before['finalized']:
                    break
                if snap_before['tick'] == last_tick:
                    time.sleep(0.05)
                    continue
                frame = capture.grab(normalize=True)
                raw_after = reader.command('state', address)
                snap_after = decode_dataset_snapshot(raw_after, own=own, allowed_card_levels=allowed_card_levels, schema=schema)
                stable_hand = len(snap_before.get('hand_slots', [])) == 4 and snap_before['hand_slots'] == snap_after.get('hand_slots')
                sample_id = f'live-t{snap_before["tick"]:05d}-{writer.samples:05d}'
                writer.add_sample(
                    sample_id,
                    frame['rgb'],
                    snap_before,
                    stable_hand=stable_hand,
                    extra_meta=dict(
                        capture_ms=round(frame['capture_ms'], 2),
                        tick_span=int(snap_after['tick'] - snap_before['tick']),
                    ),
                )
                last_tick = snap_before['tick']
            except ValueError:
                pass
            time.sleep(max(0.0, interval - (time.monotonic() - t0)))
    finally:
        fast.close()
    return writer.finalize()


def main():
    parser = argparse.ArgumentParser(description='Track 2 auto-labeling paired vision dataset builder.')
    parser.add_argument('--out', type=Path, required=True, help='Output dataset directory')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--from-recordings', type=Path, help='Root folder of existing saved battles')
    group.add_argument('--record-live', action='store_true', help='Record read-only paired frames from live MuMu battle/replay')
    parser.add_argument('--fps', type=float, default=2.0, help='Target FPS for --record-live (default 2.0)')
    parser.add_argument('--seconds', type=float, default=180.0, help='Max recording duration for --record-live')
    parser.add_argument('--own', type=int, choices=(0, 1), default=1, help='Bottom seat orientation (usually 1)')
    parser.add_argument('--max-skew-ms', type=float, default=200.0, help='Max frame/snapshot timestamp skew in ms')
    parser.add_argument('--shadow-hud', action='store_true', help='Also score VisualHudReader against truth')
    args = parser.parse_args()

    if args.from_recordings:
        summary = export_from_recordings(args.from_recordings, args.out, max_skew_ms=args.max_skew_ms, shadow_hud=args.shadow_hud)
    else:
        summary = record_live_paired(args.out, fps=args.fps, seconds=args.seconds, own=args.own)
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
