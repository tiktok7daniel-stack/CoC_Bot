"""Zero-root vision observer producing Encoder-compatible Clash Royale snapshots.

Combines:
- VisualHudReader (clock, elixir, deck-scoped 4-card hand, tower HP, ability state)
- OnnxArenaDetector (pure NumPy + onnxruntime YOLO detector, no PyTorch needed)
- EntityTracker (stable object IDs across frames for velocity dx/dy and tower baselines)
- Deterministic 8-card cycle/queue tracker from observed hand transitions

Produces the exact snapshot dictionary contract consumed by memory_policy.Encoder.encode().
"""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import time

from . import fine_clock
import numpy as np
from .monk import visual_deflectors
from PIL import Image

from .data_files import data_path
from .deck_catalog import DECK_CATALOG
from .early_plays import VARIANT_CAST_BY_UNIT
from .install_config import ROOT
from .memory_policy import CARDS, CHAMPION_CARDS, DECK_SLOTS, RELATIVE_LEVEL
from .mouse_input import LOGICAL_HEIGHT, LOGICAL_WIDTH
from .tower_types import ARENA_TOWERS, KING_TOWERS
from .vision_dataset import ARENA_W, ARENA_X0, ARENA_Y0, TILE_PX_Y, load_entity_geometry
from .vision_hud import VisualHudReader


# Exact sub-units, reworks, tokens, and alternate entity names spawned by cards in DECK_CATALOG
# (beyond each card's own row name, VARIANT_CAST_BY_UNIT, and characters/buildings spawn columns).
CARD_EXTRA_ENTITIES: dict[str, tuple[str, ...]] = {
    'AngryBarbarians': ('AngryBarbarian', 'AngryBarbarian_EV1', 'AngryBarbarian_EV1_2'),
    'Balloon': ('Balloon', 'BalloonHero', 'BalloonHero_Bomb'),
    'Barbarians': ('Barbarian', 'Barbarian_EV1'),
    'BarbLog': ('Barbarian', 'BarbLogBarbarianHero'),
    'Bats': ('Bat', 'Bat_EV1'),
    'BattleRam': ('BattleRam', 'BattleRam_EV1', 'Barbarian', 'Barbarian_EV1'),
    'Berserker': ('Berserker', 'BerserkerHero', 'BerserkerHero_BearForm'),
    'BombTower': ('BombTower', 'BombTowerBomb'),
    'DarkWitch': ('DarkWitch', 'Bat'),
    'ElectroDragon': ('ElectroDragon', 'electro_dragon_ev1'),
    'Elixir Collector': ('ElixirCollector',),
    'ElixirGolem': ('ElixirGolem1', 'ElixirGolem2', 'ElixirGolem4'),
    'FirespiritHut': ('Furnace', 'Furnace_rework', 'Furnace_EV1', 'FireSpirits'),
    'Ghost': ('Ghost', 'Ghost_EV1', 'Ghost_EV1_Summon_Left', 'Ghost_EV1_Summon_Right'),
    'GiantSkeleton': ('GiantSkeleton', 'GiantSkeletonBomb'),
    'GoblinBarrel': ('Goblin', 'BarrelGoblin', 'Goblin_Stab', 'GoblinDummy'),
    'GoblinCage': ('GoblinCage', 'GoblinCage_EV1_TEMPNAME', 'GoblinBrawler'),
    'GoblinDrill': ('GoblinDrill', 'GoblinDrillDig', 'GoblinDrill_EV1_Dig', 'Goblin', 'Goblin_Stab'),
    'GoblinGang': ('Goblin', 'Goblin_Stab', 'SpearGoblin', 'SpearGoblin_Dummy'),
    'GoblinGiant': ('GoblinGiant', 'GoblinGiant_EV1', 'SpearGoblin', 'SpearGoblinGiant', 'SpearGoblinGiant_EV1'),
    'GoblinHut': ('GoblinHut', 'GoblinHut_Rework', 'SpearGoblin', 'SpearGoblin_Dummy'),
    'Goblins': ('Goblin', 'Goblin_Stab', 'GoblinHero', 'GoblinHero_Flag_Building'),
    'Goblinstein': ('goblinstein', 'goblinstein_doctor'),
    'Golem': ('Golem', 'Golemite'),
    'Graveyard': ('Skeleton', 'Graveyard_rework_Skeleton'),
    'Heal': ('HealSpirit',),
    'IceWizard': ('IceWizard', 'IceWizardHero', 'IceWizardHeroFloatingCube'),
    'LavaHound': ('LavaHound', 'LavaPups'),
    'MiniSparkys': ('MiniZapMachine',),
    'MinionGiant': ('MinionGiant', 'Minion'),
    'MinionHorde': ('Minion', 'MinionHorde_EV1'),
    'Minions': ('Minion',),
    'Mortar': ('Mortar', 'Mortar_EV1', 'Goblin', 'Goblin_Stab'),
    'MovingCannon': ('MovingCannon', 'BrokenCannon', 'Cannon'),
    'Musketeer': ('Musketeer', 'Musketeer_EV1', 'MusketeerHero', 'MusketeerTurret'),
    'Phoenix': ('Phoenix', 'PhoenixEgg', 'PhoenixNoRespawn'),
    'RamRider': ('RamRider', 'Ram'),
    'Rascals': ('RascalBoy', 'RascalGirl'),
    'RoyalDelivery': ('Recruit', 'DeliveryRecruit'),
    'RoyalHogs': ('RoyalHog', 'RoyalHog_EV1', 'RoyalHog_EV1_Grounded'),
    'RoyalRecruits': ('Recruit', 'Recruit_EV1'),
    'SkeletonArmy': ('Skeleton', 'SkeletonArmy_EV1_General', 'SkeletonArmy_EV1_Soldier'),
    'SkeletonBalloon': ('SkeletonBalloon', 'SkeletonBalloon_EV1', 'Skeleton'),
    'SkeletonDragons': ('SkeletonDragon',),
    'SkeletonKing': ('SkeletonKing', 'SkeletonKingSkeleton'),
    'SkeletonWarriors': ('SkeletonWarrior',),
    'Skeletons': ('Skeleton', 'Skeleton_EV1'),
    'SuspiciousBush': ('SuspiciousBush', 'BushGoblin'),
    'ThreeMusketeers': (
        'Musketeer',
        'ThreeMusketeer_Rework_Character_1',
        'ThreeMusketeer_Rework_Character_2',
        'ThreeMusketeer_Rework_Character_3',
    ),
    'Tombstone': (
        'Tombstone',
        'TombstoneHero',
        'TombstoneHeroSkeleton',
        'TombstoneHero_Monster_Passive',
        'TombstoneHero_visual_dummy',
        'Skeleton',
    ),
    'Wallbreakers': ('Wallbreaker', 'Wallbreaker_EV1'),
    'Witch': ('Witch', 'Witch_EV1', 'Skeleton', 'Witch_EV1_Healing_Skeleton', 'Witch_EV1_Skeleton_Interval'),
}

# Rider entities whose visible health bar belongs to their mount/carrier body.
COMPOUND_BASE_HP: dict[str, str] = {
    'RamRider': 'Ram',
    'SpearGoblinGiant': 'GoblinGiant',
    'SpearGoblinGiant_EV1': 'GoblinGiant_EV1',
}


def allowed_own_entities(deck_id: str, geom: dict[str, dict] | None = None) -> set[str]:
    """Return all entity names that can legally appear on our own side for a catalog deck."""
    allowed: set[str] = set(ARENA_TOWERS)
    if deck_id not in DECK_CATALOG:
        return allowed
    _, _, card_ids, _ = DECK_CATALOG[deck_id]
    card_names: set[str] = set()
    for cid in card_ids:
        entry = CARDS.get(int(cid))
        if not entry:
            continue
        cname = str(entry[0])
        card_names.add(cname)
        allowed.add(cname)
        if cname.endswith('s') and len(cname) > 3:
            allowed.add(cname[:-1])
        allowed.update(CARD_EXTRA_ENTITIES.get(cname, ()))

    # Add every evo/hero variant whose base card is in this deck.
    for unit_name, cast in VARIANT_CAST_BY_UNIT.items():
        base_card = cast.rpartition('_')[0]
        if base_card in card_names or (base_card + 's') in card_names:
            allowed.add(unit_name)

    # Walk spawn/death-spawn links from classic tables when available (e.g. Golem -> Golemite).
    for table_name in ('characters', 'buildings'):
        path = ROOT / f'runtime/classic-tables/{table_name}.json'
        if not path.is_file():
            continue
        rows = json.loads(path.read_text(encoding='utf-8')).get('rows', {})
        for _ in range(2):
            added: set[str] = set()
            for name in list(allowed):
                cols = (rows.get(name) or {}).get('columns', {})
                for col_key in ('DeathSpawnCharacter', 'SpawnCharacter', 'SummonCharacter'):
                    child = cols.get(col_key)
                    if isinstance(child, str) and child and child not in allowed:
                        added.add(child)
            if not added:
                break
            allowed.update(added)
    return allowed


def default_vision_assets() -> dict[str, Path | None]:
    """Locate bundled or development vision detector ONNX, class list, and hand templates."""
    candidates = [
        (ROOT / 'runtime/vision/arena-detector.onnx', ROOT / 'runtime/vision/arena-detector.classes.json'),
        (ROOT / 'outputs/vision-detector-v2/arena-detector-v2.onnx', ROOT / 'outputs/vision-detector-v2/arena-detector-v2.classes.json'),
        (ROOT / 'outputs/vision-detector-v1/arena-detector-v1.onnx', ROOT / 'outputs/vision-detector-v1/arena-detector-v1.classes.json'),
    ]
    model_path = classes_path = None
    for mp, cp in candidates:
        if mp.is_file() and cp.is_file():
            model_path, classes_path = mp, cp
            break
    tpl_candidates = [
        ROOT / 'runtime/vision/hand_templates',
        ROOT / 'outputs/vision-dataset-v1/hand_templates',
    ]
    templates_dir = next((p for p in tpl_candidates if p.is_dir()), None)
    barrel_path = ROOT / 'runtime/vision/barrel-detector.npz'
    return dict(
        model_path=model_path,
        classes_path=classes_path,
        templates_dir=templates_dir,
        barrel_model_path=barrel_path if barrel_path.is_file() else None,
    )


def create_vision_observer(
    deck_id: str,
    *,
    model_path: Path | None = None,
    classes_path: Path | None = None,
    templates_dir: Path | None = None,
    barrel_model_path: Path | None = None,
    threads: int = 4,
    require_detector: bool = True,
    async_ocr: bool = False,
) -> 'VisionObserver':
    """Construct a ready-to-run VisionObserver from bundled or local vision assets."""
    assets = default_vision_assets()
    mp = Path(model_path) if model_path is not None else assets['model_path']
    cp = Path(classes_path) if classes_path is not None else assets['classes_path']
    td = Path(templates_dir) if templates_dir is not None else assets['templates_dir']
    bp = Path(barrel_model_path) if barrel_model_path is not None else assets['barrel_model_path']
    detector = None
    if mp is not None and cp is not None and mp.is_file() and cp.is_file():
        detector = OnnxArenaDetector(mp, cp, threads=threads)
    elif require_detector:
        raise ValueError('Screen vision arena detector ONNX is missing. Reinstall or build vision assets.')
    barrel_detector = FlyingBarrelDetector(bp) if bp is not None and bp.is_file() else None
    hud = VisualHudReader(deck_id=deck_id, template_dir=td, async_ocr=async_ocr)
    return VisionObserver(deck_id=deck_id, hud=hud, detector=detector, barrel_detector=barrel_detector)


def compare_snapshots(mem_snap: dict, vis_snap: dict) -> dict:
    """Compact telemetry comparing a ground-truth memory snapshot with a vision shadow snapshot."""
    mem_elixir = int(mem_snap.get('elixir', 0))
    vis_elixir = int(vis_snap.get('elixir', 0))
    mem_hand = [mem_snap['deck'][i]['card_id'] for i in mem_snap.get('hand_slots', [])]
    vis_hand = [vis_snap['deck'][i]['card_id'] for i in vis_snap.get('hand_slots', [])]
    hand_matches = sum(1 for a, b in zip(mem_hand, vis_hand) if a == b)
    mem_ents = [u for u in mem_snap.get('entities', []) if u.get('name') not in ARENA_TOWERS]
    vis_ents = [u for u in vis_snap.get('entities', []) if u.get('name') not in ARENA_TOWERS]
    return dict(
        tick=int(mem_snap.get('tick', 0)),
        elixir_err=round(abs(vis_elixir - mem_elixir) / 10000.0, 2),
        hand_matches=hand_matches,
        mem_entities=len(mem_ents),
        vis_entities=len(vis_ents),
        mem_projectiles=len(mem_snap.get('projectiles', [])),
        vis_projectiles=len(vis_snap.get('projectiles', [])),
    )

TOWER_ANCHORS = {
    (0, 'king'): ('KingTower', 1, 9000, 3000),
    (0, 'left'): ('PrincessTower', 2, 3500, 6500),
    (0, 'right'): ('PrincessTower', 3, 14500, 6500),
    (1, 'king'): ('KingTower', 4, 9000, 29000),
    (1, 'left'): ('PrincessTower', 5, 3500, 25500),
    (1, 'right'): ('PrincessTower', 6, 14500, 25500),
}
DEFAULT_KING_MAX_HP = 4824
DEFAULT_PRINCESS_MAX_HP = 3052
DEFAULT_TOWER_LEVEL = 11   # the two defaults above
MAX_TOWER_LEVEL = 16
# A side's tower level is taken from a reading only once a reading from a later OCR pass (the HUD's tower_passes) still
# implies it, so a misread upwards (3052 read as 3652), even one the cache repeats for several frames, cannot raise
# every tower's HP on its own.
TOWER_LEVEL_PENDING_TICKS = 80   # an unconfirmed level is forgotten after this


def tower_max_hp(king: bool, level: int) -> int:
    """A tower's hit points at a level, as crforge's LevelScaling.scale (tower rules, standard globals) gives them:
    base 2400 (King) / 1400 (Princess Tower) from the 16.635.8 tables, compounded with integer rounding per level by
    7% (King) / 8% below the tournament cap (level 9), 10% at and after it. Level 11: 4824 / 3052; 16: 7728 / 4858."""
    multiplier = 100
    for step in range(level - 1):
        percent = 100 + (10 if step >= 8 else 7 if king else 8)
        multiplier = percent * multiplier // 100
    return (2400 if king else 1400) * multiplier // 100


def implied_tower_level(king: bool, hp: int) -> int | None:
    """The lowest level whose full HP covers this reading, or None above level 16 (a misread)."""
    for level in range(1, MAX_TOWER_LEVEL + 1):
        if tower_max_hp(king, level) >= hp:
            return level
    return None
# G-515: a tower box with no HP number can show the tower's level badge (11, 16, ...). Read after a large drop, a
# value this small is that badge, not HP: it repeats every frame, so the second-read confirmation cannot catch it.
TOWER_BADGE_MAX = 18
# A reading with a dropped digit's shape (dropped_digit_shape) that also falls more than this is not damage between
# two reads: in window 3 such misreads (a unit over the number: 4424 -> 442/42, 3514 -> 351) lasted 54-118 ticks across
# several fresh OCR passes, while every real digit-shaped drop fell under 1300. It is held up to TOWER_DIGIT_HOLD_TICKS
# (still there: accepted); any reading without that shape ends the hold at once. Each hold is logged with its length.
# Every other reading keeps the old rules: real big drops are common and urgent (Model Bugs, 2026-12-03).
TOWER_DIGIT_IMPLAUSIBLE_DROP = 2000
TOWER_DIGIT_HOLD_TICKS = 160
TOWER_DIGIT_HOLDS_KEPT = 200   # per match, for the log
# The hidden digit can belong to an HP the tower has reached since the last accepted reading (4034, then 351 while it
# really read 3514): a reading has a dropped digit's shape when x10 or x100 lands within this much below the last HP.
TOWER_DIGIT_WINDOW = 1500


def dropped_digit_shape(last_hp: int, read_hp: int) -> bool:
    """read_hp looks like an HP between last_hp - TOWER_DIGIT_WINDOW and last_hp with its last 1 or 2 digits lost."""
    return read_hp > 0 and any(read_hp * k <= last_hp and read_hp * k + k - 1 >= last_hp - TOWER_DIGIT_WINDOW
                               for k in (10, 100))


def pixel_to_canonical_raw(px: float, py: float, *, air: bool = False, building: bool = False) -> tuple[float, float]:
    """Unclamped inverse of vision_dataset.canonical_to_pixel for arena-bounds validation."""
    y_comp = 58.0 if air else (18.0 if building else 22.0)
    cx = ((float(px) - ARENA_X0) / ARENA_W) * 18000.0
    cy = ((ARENA_Y0 - (float(py) + y_comp)) / TILE_PX_Y) * 1000.0
    return cx, cy


def pixel_to_canonical(px: float, py: float, *, air: bool = False, building: bool = False) -> tuple[int, int]:
    """Inverse of vision_dataset.canonical_to_pixel with sprite anchor compensation."""
    cx, cy = pixel_to_canonical_raw(px, py, air=air, building=building)
    return int(round(max(0.0, min(18000.0, cx)))), int(round(max(0.0, min(32000.0, cy))))


def estimate_unit_hp_ratio(rgb: np.ndarray, bbox_px: list[float], side: int) -> float:
    """Detect Clash Royale's exact horizontal overhead HP bar (y1-62..y1+14) and measure fill ratio."""
    x1, y1, x2, y2 = bbox_px
    bx1 = max(0, int(x1) - 18)
    bx2 = min(LOGICAL_WIDTH, int(x2) + 28)
    by1 = max(0, int(y1) - 62)
    by2 = min(LOGICAL_HEIGHT, int(y1) + 14)
    if bx2 - bx1 < 18 or by2 - by1 < 10:
        return 1.0
    strip = rgb[by1:by2, bx1:bx2].astype(np.int16)
    r, g, b = strip[:, :, 0], strip[:, :, 1], strip[:, :, 2]
    if side == 0:
        # Own HP bar: bright sky-cyan fill (~[114,210,255]), slate-blue empty (~[65,80,113]),
        # and dark navy bottom outline (~[2,46,100]) to reject blue-gray stone arena tiles.
        fill = (r >= 55) & (r <= 165) & (g >= 155) & (b >= 205)
        empty = (r >= 38) & (r <= 92) & (g >= 55) & (g <= 106) & (b >= 85) & (b <= 142) & ((b - r) >= 20)
        border = (r < 45) & (g < 85) & (b >= 60) & (b <= 145)
    else:
        # Enemy HP bar: crimson-pink fill (~[226,38,94]), dark plum-gray empty (~[93,50,73]),
        # and dark wine bottom outline (~[108,1,32]).
        fill = (r >= 185) & (g >= 15) & (g <= 75) & (b >= 60) & (b <= 130) & ((r - g) >= 130)
        empty = (r >= 72) & (r <= 118) & (g >= 32) & (g <= 70) & (b >= 52) & (b <= 95) & ((r - g) >= 22) & ((b - g) >= 8)
        border = (r >= 55) & (r <= 145) & (g < 35) & (b < 65)
    bar = fill | empty

    best_score = 0
    best_ratio = None
    h, w = bar.shape
    for row_i in range(h - 6):
        # Clash Royale HP bars are 6-8 px tall; require 4-row vertical consistency.
        consistent = bar[row_i] & bar[row_i + 1] & bar[row_i + 2] & bar[row_i + 3]
        if int(consistent.sum()) < 22:
            continue
        # Bridge 1px anti-aliased boundary between fill and empty segments.
        bridged = consistent.copy()
        bridged[1:-1] |= (consistent[:-2] & consistent[2:])
        frow = fill[row_i + 1]
        erow = empty[row_i + 1]
        run_start = -1
        best_run = (0, 0, 0)
        for c in range(w + 1):
            if c < w and bridged[c]:
                if run_start < 0:
                    run_start = c
            elif run_start >= 0:
                rlen = c - run_start
                if rlen > best_run[0]:
                    best_run = (rlen, run_start, c)
                run_start = -1
        rlen, s, e = best_run
        if rlen < 24 or rlen > 115:
            continue
        nf = int(frow[s:e].sum())
        ne = int(erow[s:e].sum())
        # Require >= 3 real filled pixels (never accept pure floor/armor background with nf=0).
        if nf < 3 or (nf + ne) < 22:
            continue
        if ne >= 2 and float(np.flatnonzero(frow[s:e]).mean()) >= float(np.flatnonzero(erow[s:e]).mean()):
            continue
        # Verify the dark HP-bar bottom outline sits directly beneath s:e.
        b_band = border[row_i + 4:min(h, row_i + 11), s:e]
        if b_band.size == 0 or float(b_band.any(axis=0).mean()) < 0.55:
            continue
        score = rlen + (25 if ne >= 3 else 0)
        if score > best_score:
            best_score = score
            best_ratio = float(max(0.08, min(1.0, nf / float(nf + ne))))
    return best_ratio if best_ratio is not None else 1.0


def _nms_xyxy(
    boxes: np.ndarray,
    scores: np.ndarray,
    iou_thresh: float = 0.5,
    iomin_thresh: float | None = None,
) -> list[int]:
    """Pure-NumPy non-maximum suppression on [N, 4] xyxy boxes."""
    if len(boxes) == 0:
        return []
    order = scores.argsort()[::-1]
    keep = []
    areas = np.maximum(0.0, boxes[:, 2] - boxes[:, 0]) * np.maximum(0.0, boxes[:, 3] - boxes[:, 1])
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(boxes[i, 0], boxes[rest, 0])
        yy1 = np.maximum(boxes[i, 1], boxes[rest, 1])
        xx2 = np.minimum(boxes[i, 2], boxes[rest, 2])
        yy2 = np.minimum(boxes[i, 3], boxes[rest, 3])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = areas[i] + areas[rest] - inter + 1e-6
        keep_rest = (inter / union) <= iou_thresh
        if iomin_thresh is not None:
            min_area = np.minimum(areas[i], areas[rest]) + 1e-6
            keep_rest = keep_rest & ((inter / min_area) <= iomin_thresh)
        order = rest[keep_rest]
    return keep


class OnnxArenaDetector:
    """Lightweight YOLO ONNX detector (CPU or DirectML/CUDA) with zero PyTorch dependency."""

    def __init__(
        self,
        model_path: Path,
        classes_path: Path,
        *,
        img_size: int = 640,
        conf_threshold: float = 0.24,
        iou_threshold: float = 0.5,
        threads: int = 4,
        providers: list[str] | None = None,
        arena_crop: tuple[int, int, int, int] | None = None,
    ):
        import onnxruntime as ort

        self.model_path = Path(model_path)
        self.classes = json.loads(Path(classes_path).read_text(encoding='utf-8'))
        self.img_size = int(img_size)
        self.conf_threshold = float(conf_threshold)
        self.iou_threshold = float(iou_threshold)
        if arena_crop is None:
            meta_path = self.model_path.with_suffix('.meta.json')
            if meta_path.is_file():
                meta = json.loads(meta_path.read_text(encoding='utf-8'))
                if isinstance(meta.get('arena_crop'), list) and len(meta['arena_crop']) == 4:
                    arena_crop = tuple(int(v) for v in meta['arena_crop'])
        self.arena_crop = tuple(int(v) for v in arena_crop) if arena_crop is not None else None

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = max(1, int(threads))
        opts.inter_op_num_threads = 1
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        chosen = providers or ['CPUExecutionProvider']
        self.session = ort.InferenceSession(str(self.model_path), opts, providers=chosen)
        self.input_name = self.session.get_inputs()[0].name
        shape = self.session.get_inputs()[0].shape
        if len(shape) == 4 and isinstance(shape[2], int) and isinstance(shape[3], int):
            self.input_h, self.input_w = int(shape[2]), int(shape[3])
        else:
            self.input_h = self.input_w = self.img_size
        self._parsed_classes: list[tuple[str, int]] = []
        for label in self.classes:
            if '__' in label:
                name, side_str = label.rsplit('__', 1)
                side = 1 if side_str == 'enemy' else 0
            else:
                name, side = label, 1
            self._parsed_classes.append((name, side))
        self._own_mask_cache: dict[tuple[frozenset[str], frozenset[str] | None], np.ndarray] = {}

    def _own_class_mask(
        self,
        allowed_own_names: set[str] | frozenset[str],
        entity_names: set[str] | frozenset[str] | None,
    ) -> np.ndarray:
        key = (frozenset(allowed_own_names), frozenset(entity_names) if entity_names is not None else None)
        cached = self._own_mask_cache.get(key)
        if cached is not None:
            return cached
        mask = np.ones(len(self.classes), dtype=np.bool_)
        for cid, (name, side) in enumerate(self._parsed_classes):
            if side != 0 or name in ARENA_TOWERS or name in allowed_own_names:
                continue
            if entity_names is not None and name not in entity_names:
                # Preserve own spell/projectile classes (outside characters/buildings tables).
                continue
            mask[cid] = False
        self._own_mask_cache[key] = mask
        return mask

    def _preprocess(self, rgb: np.ndarray) -> tuple[np.ndarray, float, float, float]:
        h, w = rgb.shape[:2]
        scale = min(self.input_w / w, self.input_h / h)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        resized = np.asarray(Image.fromarray(rgb, mode='RGB').resize((nw, nh), Image.Resampling.BILINEAR), dtype=np.uint8)
        canvas = np.full((self.input_h, self.input_w, 3), 114, dtype=np.uint8)
        pad_x = (self.input_w - nw) // 2
        pad_y = (self.input_h - nh) // 2
        canvas[pad_y:pad_y + nh, pad_x:pad_x + nw] = resized
        tensor = np.ascontiguousarray(canvas.transpose(2, 0, 1)[None], dtype=np.float32) / 255.0
        return tensor, scale, float(pad_x), float(pad_y)

    def detect(
        self,
        rgb: np.ndarray,
        *,
        allowed_own_names: set[str] | frozenset[str] | None = None,
        entity_names: set[str] | frozenset[str] | None = None,
        cross_class_nms_iou: float = 0.50,
    ) -> list[dict]:
        if self.arena_crop is not None:
            ax1, ay1, ax2, ay2 = self.arena_crop
            work_rgb = rgb[ay1:ay2, ax1:ax2]
            max_w, max_h = ax2 - ax1, ay2 - ay1
        else:
            ax1, ay1 = 0, 0
            work_rgb = rgb
            max_w, max_h = LOGICAL_WIDTH, LOGICAL_HEIGHT
        tensor, scale, pad_x, pad_y = self._preprocess(work_rgb)
        raw = self.session.run(None, {self.input_name: tensor})[0]
        pred = raw[0]
        # Ultralytics YOLO ONNX output is [4+C, N]; transpose to [N, 4+C].
        if pred.ndim == 2 and pred.shape[0] == 4 + len(self.classes) and pred.shape[1] != 4 + len(self.classes):
            pred = pred.T
        if pred.shape[0] == 0 or pred.shape[1] < 5:
            return []
        class_scores = pred[:, 4:]
        if allowed_own_names is not None:
            # Zero out impossible own-deck entity classes before argmax so mislabeled
            # own units can recover their legal deck class and noise drops cleanly.
            valid_mask = self._own_class_mask(allowed_own_names, entity_names)
            if not valid_mask.all():
                class_scores = class_scores.copy()
                class_scores[:, ~valid_mask] = 0.0
        cls_ids = class_scores.argmax(axis=1)
        confs = class_scores[np.arange(len(pred)), cls_ids]
        keep_mask = confs >= self.conf_threshold
        if not keep_mask.any():
            return []
        pred = pred[keep_mask]
        cls_ids = cls_ids[keep_mask]
        confs = confs[keep_mask]

        cx, cy, bw, bh = pred[:, 0], pred[:, 1], pred[:, 2], pred[:, 3]
        x1 = np.clip((cx - bw / 2.0 - pad_x) / scale, 0.0, max_w) + ax1
        y1 = np.clip((cy - bh / 2.0 - pad_y) / scale, 0.0, max_h) + ay1
        x2 = np.clip((cx + bw / 2.0 - pad_x) / scale, 0.0, max_w) + ax1
        y2 = np.clip((cy + bh / 2.0 - pad_y) / scale, 0.0, max_h) + ay1
        boxes = np.stack([x1, y1, x2, y2], axis=1)

        out = []
        for cid in np.unique(cls_ids):
            idx = np.flatnonzero(cls_ids == cid)
            kept = _nms_xyxy(boxes[idx], confs[idx], self.iou_threshold)
            label = self.classes[int(cid)]
            name, side = self._parsed_classes[int(cid)]
            for k in kept:
                j = idx[k]
                out.append(dict(
                    name=name,
                    side=side,
                    label=label,
                    confidence=round(float(confs[j]), 4),
                    bbox_px=[round(float(v), 1) for v in boxes[j]],
                ))
        if cross_class_nms_iou > 0.0 and len(out) > 1:
            out = _per_side_cross_class_nms(out, entity_names=entity_names, iou_thresh=cross_class_nms_iou)
        return out


def _per_side_cross_class_nms(
    detections: list[dict],
    *,
    entity_names: set[str] | frozenset[str] | None = None,
    iou_thresh: float = 0.50,
) -> list[dict]:
    """Suppress overlapping cross-class troop/building duplicates on the same side.

    Prevents a single sprite (e.g. RamRider + Ram + HogRider or Mortar + Mortar_EV1)
    from emitting multiple stacked entities, while keeping towers and projectiles untouched.
    """
    passthrough: list[dict] = []
    by_side: dict[int, list[dict]] = {0: [], 1: []}
    for d in detections:
        name = d['name']
        is_tower = name in ARENA_TOWERS
        is_proj = entity_names is not None and name not in entity_names
        if is_tower or is_proj:
            passthrough.append(d)
        else:
            by_side.setdefault(int(d['side']), []).append(d)
    kept_all = list(passthrough)
    for side_dets in by_side.values():
        if len(side_dets) <= 1:
            kept_all.extend(side_dets)
            continue
        boxes = np.asarray([d['bbox_px'] for d in side_dets], dtype=np.float32)
        scores = np.asarray([float(d.get('confidence', 0.0)) for d in side_dets], dtype=np.float32)
        for k in _nms_xyxy(boxes, scores, iou_thresh=iou_thresh, iomin_thresh=0.72):
            kept_all.append(side_dets[k])
    return kept_all


@dataclass
class _Track:
    object_id: int
    name: str
    side: int
    x: int
    y: int
    hp_ratio: float
    confidence: float = 1.0
    missed: int = 0
    pending_drop: float | None = None


class EntityTracker:
    """Assigns persistent object_ids across frames by per-(name, side) nearest match."""

    def __init__(self, max_step_units: int = 3200, max_missed: int = 2):
        self.max_step_units = int(max_step_units)
        self.max_missed = int(max_missed)
        self.next_id = 10000
        self.tracks: dict[int, _Track] = {}

    def update(self, detections: list[dict]) -> list[_Track]:
        unmatched_tracks = set(self.tracks.keys())
        matched_dets = set()
        # Greedy closest-pair assignment within same (name, side).
        pairs = []
        for di, d in enumerate(detections):
            for tid, tr in self.tracks.items():
                if tr.name != d['name'] or tr.side != d['side']:
                    continue
                dist = abs(tr.x - d['x']) + abs(tr.y - d['y'])
                if dist <= self.max_step_units:
                    pairs.append((dist, di, tid))
        pairs.sort(key=lambda item: item[0])
        for _, di, tid in pairs:
            if di in matched_dets or tid not in unmatched_tracks:
                continue
            d = detections[di]
            tr = self.tracks[tid]
            tr.x, tr.y, tr.missed = d['x'], d['y'], 0
            new_hp = float(d['hp_ratio'])
            # Reject single-frame >35% HP plunges (e.g. occlusion/tile glitches like PEKKA 3810->190->3810)
            # until confirmed on a second consecutive frame.
            if tr.hp_ratio - new_hp > 0.35:
                if tr.pending_drop is not None and abs(tr.pending_drop - new_hp) <= 0.25:
                    tr.hp_ratio = new_hp
                    tr.pending_drop = None
                else:
                    tr.pending_drop = new_hp
            else:
                tr.hp_ratio = new_hp
                tr.pending_drop = None
            tr.confidence = max(tr.confidence, float(d.get('confidence', 1.0)))
            matched_dets.add(di)
            unmatched_tracks.discard(tid)

        for di, d in enumerate(detections):
            if di in matched_dets:
                continue
            oid = self.next_id
            self.next_id += 1
            self.tracks[oid] = _Track(
                oid, d['name'], d['side'], d['x'], d['y'], d['hp_ratio'],
                confidence=float(d.get('confidence', 1.0)), missed=0,
            )

        active_tracks = [tr for tid, tr in self.tracks.items() if tid not in unmatched_tracks]
        for tid in list(unmatched_tracks):
            tr = self.tracks[tid]
            # If an active detection on the same side now occupies this sprite's spot
            # (within 0.9 tiles), the sprite's class flipped (e.g. BabyDragon <-> MinionGiant)
            # or death-spawned; drop the stale ghost immediately instead of double-counting it.
            replaced = any(
                act.side == tr.side and (abs(act.x - tr.x) + abs(act.y - tr.y)) <= 900
                for act in active_tracks
            )
            if replaced:
                del self.tracks[tid]
                continue
            tr.missed += 1
            if tr.missed > self.max_missed:
                del self.tracks[tid]
        return list(self.tracks.values())


FLIGHT_PROJECTILES: dict[str, int] = {
    'GoblinBarrelSpell': 1500,
    'GoblinBarrelSpell_EV1': 1500,
    'FireballSpell': 2500,
    'ArrowsSpell': 3500,
    'RocketSpell': 2000,
    'SnowballSpell': 2500,
    'LogProjectile': 3900,
    'LogProjectileRolling': 3900,
    'BarbLogProjectile': 2600,
    'BarbLogProjectileRolling': 2600,
}

AREA_SPELL_RADII: dict[str, int] = {
    'Poison': 3500,
    'Graveyard_rework': 4000,
    'Earthquake': 3500,
    'EarthquakeHiddenDamage': 3500,
    'Rage': 3000,
    'Freeze': 3000,
    'Vines_AeO': 2500,
    'DarkMagicAOE': 2500,
}


class ProjectileTracker:
    """Assigns persistent object_ids to moving projectiles/spells so FlightView computes velocity & aim."""

    def __init__(self, max_step_units: int = 5500):
        self.max_step_units = int(max_step_units)
        self.next_id = 50000
        self.tracks: dict[int, tuple[str, int, int, int, int]] = {}  # id -> (name, side, x, y, spawn_tick)

    def update(self, raw_projectiles: list[dict], tick: int) -> list[dict]:
        used_ids: set[int] = set()
        next_tracks: dict[int, tuple[str, int, int, int, int]] = {}
        out: list[dict] = []
        for p in raw_projectiles:
            name, side, cx, cy = p['name'], int(p['side']), int(p['cx']), int(p['cy'])
            best_id = None
            best_dist = self.max_step_units + 1
            best_spawn = tick
            for oid, (tname, tside, tx, ty, tspawn) in self.tracks.items():
                if oid in used_ids or tname != name or tside != side:
                    continue
                dist = abs(tx - cx) + abs(ty - cy)
                if dist < best_dist:
                    best_dist = dist
                    best_id = oid
                    best_spawn = tspawn
            if best_id is None:
                best_id = self.next_id
                self.next_id += 1
                best_spawn = tick
            used_ids.add(best_id)
            next_tracks[best_id] = (name, side, cx, cy, best_spawn)
            is_flight = name in FLIGHT_PROJECTILES
            radius = FLIGHT_PROJECTILES.get(name, AREA_SPELL_RADII.get(name, 0))
            out.append(dict(
                object_id=best_id,
                name=name,
                owner=1 if side == 0 else 0,
                x=cx,
                y=32000 - cy,
                kind=3 if is_flight else 4,
                radius=radius,
                spawn_tick=best_spawn,
            ))
        self.tracks = next_tracks
        return out


class FlyingBarrelDetector:
    """Pure-NumPy (<1.5ms CPU) flying enemy GoblinBarrelSpell detector with 2-frame downward motion gate.

    Inverts Clash Royale's high parabolic arc (y_ground = 0.56 * y_barrel + 675) so FlightView
    receives an accurate ground-plane trajectory before the barrel lands.
    """

    def __init__(self, weights_path: Path, *, threshold: float = 0.80):
        data = np.load(weights_path)
        self.mu = data['mu'].astype(np.float32)
        self.sd = data['sd'].astype(np.float32)
        self.W1 = data['W1'].astype(np.float32)
        self.b1 = data['b1'].astype(np.float32)
        self.W2 = data['W2'].astype(np.float32)
        self.b2 = data['b2'].astype(np.float32)
        self.threshold = float(threshold)
        self._pending: list[tuple[int, int, int]] = []  # (cx, cy, tick)

    @staticmethod
    def _candidates(rgb: np.ndarray, top_k: int = 5) -> list[tuple[int, int]]:
        roi = rgb[180:1120:4, 140:940:4].astype(np.int16)
        r, g, b = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
        wood = (
            (r >= 148) & (r <= 248) & (g >= 102) & (g <= 200)
            & (b >= 18) & (b <= 98) & ((r - b) >= 82) & ((g - b) >= 42)
        ).astype(np.float32)
        iron = ((np.abs(r - g) <= 30) & (np.abs(b - g) <= 38) & (g >= 75) & (g <= 205)).astype(np.float32)
        kh, kw = 24, 24
        if wood.shape[0] < kh or wood.shape[1] < kw:
            return []
        ii_w = np.pad(wood, ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)
        wm = (ii_w[kh:, kw:] - ii_w[:-kh, kw:] - ii_w[kh:, :-kw] + ii_w[:-kh, :-kw]) / float(kh * kw)
        ii_i = np.pad(iron, ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)
        im = (ii_i[kh:, kw:] - ii_i[:-kh, kw:] - ii_i[kh:, :-kw] + ii_i[:-kh, :-kw]) / float(kh * kw)
        sc = np.where((wm >= 0.12) & (im >= 0.04), wm * np.minimum(im / 0.10, 1.0), 0.0)
        out = []
        for _ in range(top_k):
            idx = int(sc.argmax())
            if float(sc.ravel()[idx]) <= 0.0:
                break
            yy, xx = divmod(idx, sc.shape[1])
            out.append((140 + (xx + kw // 2) * 4, 180 + (yy + kh // 2) * 4))
            sc[max(0, yy - 16):min(sc.shape[0], yy + 17), max(0, xx - 16):min(sc.shape[1], xx + 17)] = 0.0
        return out

    @staticmethod
    def _feature(rgb: np.ndarray, cx: int, cy: int, half: int = 64) -> np.ndarray:
        h, w = rgb.shape[:2]
        patch = rgb[max(0, cy - half):min(h, cy + half), max(0, cx - half):min(w, cx + half)]
        if patch.size == 0:
            return np.zeros(438, dtype=np.float32)
        pil = Image.fromarray(patch, mode='RGB')
        small10 = np.asarray(pil.resize((10, 10), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
        small12 = np.asarray(pil.resize((12, 12), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
        gray = small12.mean(axis=2)
        gx = gray[1:-1, 2:] - gray[1:-1, :-2]
        gy = gray[2:, 1:-1] - gray[:-2, 1:-1]
        gmag = np.sqrt(gx * gx + gy * gy + 1e-6)
        p24 = np.asarray(pil.resize((24, 24), Image.Resampling.BILINEAR), dtype=np.float32)
        r, g, b = p24[:, :, 0], p24[:, :, 1], p24[:, :, 2]
        wood = ((r >= 148) & (r <= 248) & (g >= 102) & (g <= 200) & (b >= 18) & (b <= 98) & ((r - b) >= 82)).astype(np.float32)
        iron = ((np.abs(r - g) <= 30) & (np.abs(b - g) <= 38) & (g >= 75) & (g <= 205)).astype(np.float32)
        dark = ((r < 75) & (g < 65) & (b < 65)).astype(np.float32)
        bright_gold = ((r > 205) & (g > 155) & (b < 95)).astype(np.float32)
        stats = []
        for yy in range(3):
            for xx in range(3):
                stats.append(float(wood[yy * 8:(yy + 1) * 8, xx * 8:(xx + 1) * 8].mean()))
                stats.append(float(iron[yy * 8:(yy + 1) * 8, xx * 8:(xx + 1) * 8].mean()))
        center = slice(6, 18)
        for m in (wood, iron, dark, bright_gold):
            cv, av = float(m[center, center].mean()), float(m.mean())
            stats.extend([cv, av, cv - av])
        stats.extend([
            float(small10[:, :, 0].mean()), float(small10[:, :, 1].mean()), float(small10[:, :, 2].mean()),
            float(small10[:, :, 0].std()), float(small10[:, :, 1].std()), float(small10[:, :, 2].std()),
            float(gmag.mean()), float(gmag.std()),
        ])
        return np.concatenate([small10.ravel(), gmag.ravel(), np.asarray(stats, dtype=np.float32)]).astype(np.float32)

    def detect_enemy_barrels(self, rgb: np.ndarray, tick: int) -> list[dict]:
        cands = self._candidates(rgb)
        if not cands:
            self._pending = [p for p in self._pending if (tick - p[2]) <= 12]
            return []
        feats = np.asarray([self._feature(rgb, cx, cy) for cx, cy in cands], dtype=np.float32)
        xn = (feats - self.mu) / self.sd
        h = np.maximum(0.0, xn @ self.W1 + self.b1)
        probs = 1.0 / (1.0 + np.exp(-np.clip((h @ self.W2 + self.b2).ravel(), -20.0, 20.0)))
        hits = [(cx, cy, float(p)) for (cx, cy), p in zip(cands, probs) if float(p) >= self.threshold]
        # Keep recent pending hits within 14 ticks (~0.7s) and confirm downward flight toward our half!
        prev = [p for p in self._pending if 0 < (tick - p[2]) <= 14]
        confirmed = []
        for cx, cy, prob in hits:
            moving_down = any(
                12 <= (cy - py) <= 340 and abs(cx - px) <= 220
                for px, py, _ in prev
            )
            if moving_down:
                # Parabolic inverse calibrated on 26 real GoblinBarrelSpell flights (0.25-tile accuracy).
                gx = cx + (cx - 540.0) * 0.08
                gy = min(1320.0, 0.56 * float(cy) + 675.0)
                canon_x, canon_y = pixel_to_canonical(gx, gy, air=False, building=False)
                confirmed.append(dict(name='GoblinBarrelSpell', side=1, cx=canon_x, cy=canon_y, confidence=round(prob, 4)))
        self._pending = prev + [(cx, cy, tick) for cx, cy, _ in hits]
        if len(self._pending) > 16:
            self._pending = self._pending[-16:]
        return confirmed


# Hero/Champion card row names whose live ability-carrier entity name does not follow `<RowName>Hero`.
HERO_ENTITY_OVERRIDES: dict[str, str] = {
    'BarbLog': 'BarbLogBarbarianHero',
    'Tombstone': 'TombstoneHero_Monster_Passive',
    'Goblins': 'GoblinHero_Flag_Building',
    'Goblinstein': 'goblinstein_doctor',
}
# Carrier-only entity names for Heroes/Champions (excludes summons like MusketeerTurret or SkeletonKingSkeleton).
CARRIER_ENTITY_ALIASES: dict[str, tuple[str, ...]] = {
    'BarbLog': ('BarbLogBarbarianHero',),
    'Berserker': ('BerserkerHero', 'BerserkerHero_BearForm', 'Berserker'),
    'Goblins': ('GoblinHero_Flag_Building', 'GoblinHero'),
    'Goblinstein': ('goblinstein_doctor',),
    'Tombstone': ('TombstoneHero_Monster_Passive', 'TombstoneHero'),
}
_ABILITY_COSTS_CACHE: dict[str, int] | None = None


def _carrier_entity_names(row_name: str, form: int) -> frozenset[str]:
    """Return only the live carrier entity names for a Hero/Champion (never its summons)."""
    if row_name in CARRIER_ENTITY_ALIASES:
        return frozenset(CARRIER_ENTITY_ALIASES[row_name])
    champion = HERO_ENTITY_OVERRIDES.get(row_name, f'{row_name}Hero' if form == 2 else row_name)
    return frozenset({champion, row_name})


def load_ability_costs() -> dict[str, int]:
    """Load exact Hero/Champion ability mana costs from bundled enemy-view game data."""
    global _ABILITY_COSTS_CACHE
    if _ABILITY_COSTS_CACHE is None:
        costs: dict[str, int] = {}
        try:
            ev = json.loads(data_path('enemy-view-16.635.8.json').read_text(encoding='utf-8'))
            for name, row in (ev.get('units') or {}).items():
                cost = int(row.get('ability_mana_cost') or 0)
                if cost > 0:
                    costs[str(name)] = cost
        except Exception:
            pass
        _ABILITY_COSTS_CACHE = costs
    return _ABILITY_COSTS_CACHE


def resolve_deck_ability_specs(deck_id: str) -> list[dict]:
    """Resolve all Hero or Champion ability metadata entries for a catalog deck (up to two)."""
    if deck_id not in DECK_CATALOG:
        return []
    _, _, card_ids, slots = DECK_CATALOG[deck_id]
    costs = load_ability_costs()
    specs: list[dict] = []
    for deck_idx, (cid, form) in enumerate(zip(card_ids, slots)):
        cid_int = int(cid)
        form_int = int(form)
        row_name = CARDS[cid_int][0]
        if form_int == 2:
            champion = HERO_ENTITY_OVERRIDES.get(row_name, f'{row_name}Hero')
        elif cid_int in CHAMPION_CARDS:
            champion = HERO_ENTITY_OVERRIDES.get(row_name, row_name)
        else:
            continue
        cost = int(costs.get(champion, 2))
        if cost <= 0:
            continue
        specs.append(dict(
            slot=0,
            deck_idx=deck_idx,
            champion=champion,
            cost=cost,
            cooldown_ms=15000,
            candidate_names=_carrier_entity_names(row_name, form_int),
        ))
    return specs


def resolve_deck_ability_spec(deck_id: str) -> dict | None:
    """Resolve the primary Hero or Champion ability metadata for a catalog deck."""
    specs = resolve_deck_ability_specs(deck_id)
    return specs[0] if specs else None


class VisionObserver:
    """Produces Encoder.encode()-compatible snapshots from 1080x1920 frames alone."""

    def __init__(
        self,
        deck_id: str,
        *,
        hud: VisualHudReader | None = None,
        detector=None,
        barrel_detector: FlyingBarrelDetector | None = None,
        card_level: int = 11,
        ability_confirm_frames: int = 2,
    ):
        if deck_id not in DECK_CATALOG:
            raise ValueError(f'Unknown catalog deck: {deck_id}')
        self.deck_id = deck_id
        self.hud = hud if hud is not None else VisualHudReader(deck_id=deck_id)
        self.detector = detector
        self.barrel_detector = barrel_detector
        self.geom = load_entity_geometry()
        self.entity_names = frozenset(self.geom.keys())
        self.allowed_own_names = frozenset(allowed_own_entities(deck_id, self.geom))
        self.ability_specs = resolve_deck_ability_specs(deck_id)
        self.ability_spec = self.ability_specs[0] if self.ability_specs else None
        self._ability_spec_active = self.ability_spec
        self._ability_confirm_frames = max(1, int(ability_confirm_frames))
        self._ability_ready_streak = 0
        self._ability_absent_streak = 0
        self._ability_epoch = 0
        self._ability_unit_id = -1
        self.tracker = EntityTracker()
        self.projectile_tracker = ProjectileTracker()
        self.card_level = int(card_level)
        self.pid = 0
        self.state_address = f'vision-state-{time.monotonic_ns()}'
        self.world_address = f'vision-world-{time.monotonic_ns()}'

        _, _, card_ids, slots = DECK_CATALOG[deck_id]
        self.deck = [
            dict(card_id=int(cid), slot_words=[self.card_level - RELATIVE_LEVEL[int(cid)], int(form)])
            for cid, form in zip(card_ids, slots)
        ]
        self.card_to_deck_idx = {int(cid): i for i, cid in enumerate(card_ids)}
        self.cycle_leaving_specs: list[tuple[int, frozenset[str]]] = []
        for deck_idx, (cid, form) in enumerate(zip(card_ids, slots)):
            cid_int = int(cid)
            form_int = int(form)
            if form_int != 2 and cid_int not in CHAMPION_CARDS:
                continue
            row_name = CARDS[cid_int][0]
            self.cycle_leaving_specs.append((deck_idx, _carrier_entity_names(row_name, form_int)))
        self._cycle_leaving_candidates: dict[int, frozenset[str]] = dict(self.cycle_leaving_specs)
        self.deployed_carriers: set[int] = set()
        self._carrier_absent_streak: dict[int, int] = {}
        self._hand_initialized = False
        self.deck_levels = [self.card_level] * 8
        self.hand_slots = [0, 1, 2, 3]
        self.queue_slots = [4, 5, 6, 7]
        self.evolution_progress = [0] * 8
        self.last_tick = 90
        self.last_clock_ns = None
        self.overtime = False
        self.last_remaining = None
        self.tower_hp = {
            (0, 'king'): (DEFAULT_KING_MAX_HP, DEFAULT_KING_MAX_HP),
            (0, 'left'): (DEFAULT_PRINCESS_MAX_HP, DEFAULT_PRINCESS_MAX_HP),
            (0, 'right'): (DEFAULT_PRINCESS_MAX_HP, DEFAULT_PRINCESS_MAX_HP),
            (1, 'king'): (DEFAULT_KING_MAX_HP, DEFAULT_KING_MAX_HP),
            (1, 'left'): (DEFAULT_PRINCESS_MAX_HP, DEFAULT_PRINCESS_MAX_HP),
            (1, 'right'): (DEFAULT_PRINCESS_MAX_HP, DEFAULT_PRINCESS_MAX_HP),
        }
        self.tower_seen = {k: False for k in TOWER_ANCHORS}
        self.tower_missed = {k: 0 for k in TOWER_ANCHORS}
        self.tower_badge_seen = {k: False for k in TOWER_ANCHORS if k[1] != 'king'}
        self.tower_badge_missed = {k: 0 for k in TOWER_ANCHORS if k[1] != 'king'}
        self.tower_destroyed: set[tuple[int, str]] = set()
        # Training plays at tower level 16 while the defaults are level 11: once a side's level is known (a reading
        # above the level-11 max, confirmed on a fresh pass), every tower on that side gets that level's max HP, and a
        # tower never read (no number shown: at full health) gets it as HP too. Read HP itself is never changed.
        self.tower_level = {0: DEFAULT_TOWER_LEVEL, 1: DEFAULT_TOWER_LEVEL}
        self._tower_level_pending: dict[int, tuple[int, int, int]] = {}   # side -> (level, first tick, OCR pass)
        self._tower_read: set[tuple[int, str]] = set()   # towers with an accepted HP reading
        # Pending plunge per tower: value, first tick, held (an implausible dropped digit).
        self._tower_drop_candidate: dict[tuple[int, str], dict] = {}
        self.tower_badge_rejects: dict[str, dict] = {}   # 'enemy_king' etc. (string keys: logged as JSON)
        self.tower_digit_holds: list[dict] = []   # every ended dropped-digit hold, with its length (logged as JSON)
        self.frames_seen = 0
        self.hud_missing_since: int | None = None

    def close(self) -> None:
        if self.hud is not None and hasattr(self.hud, 'close'):
            self.hud.close()

    @staticmethod
    def is_battle_hud(rgb: np.ndarray, hud: dict | None = None) -> bool:
        """Fast check whether a 1080x1920 RGB frame shows an active battle HUD."""
        if rgb.shape[0] != LOGICAL_HEIGHT or rgb.shape[1] != LOGICAL_WIDTH:
            return False
        # Battle bottom tray has dark blue/purple border strip around the elixir bar.
        tray = rgb[1850:1895, 290:1045]
        purple = (tray[:, :, 2] > 120) & (tray[:, :, 1] < 110)
        elixir_present = bool(purple.mean() >= 0.03)
        if hud is not None:
            confident_cards = sum(1 for c in (hud.get('hand') or []) if c.get('confident'))
            if confident_cards >= 2 and (elixir_present or int(hud.get('elixir_raw', 0)) >= 0):
                return True
        return elixir_present

    def _update_tower_presence(self, raw_dets: list[dict], hud: dict | None = None) -> bool:
        """Track tower alive/destroyed state from YOLO + Princess gold-crown badges; return True if a King fell."""
        seen_now: set[tuple[int, str]] = set()
        for d in raw_dets:
            name = d['name']
            if name not in ARENA_TOWERS:
                continue
            side = int(d['side'])
            x1, y1, x2, y2 = d['bbox_px']
            cx_px = (x1 + x2) / 2.0
            cy_px = (y1 + y2) / 2.0
            if name in KING_TOWERS:
                # Validate King Tower vertical anchor band (enemy ~260, own ~1340).
                if (side == 1 and 140.0 <= cy_px <= 420.0) or (side == 0 and 1180.0 <= cy_px <= 1500.0):
                    seen_now.add((side, 'king'))
            else:
                # Reject wall/water phantoms outside real Princess Tower vertical bands (enemy ~410, own ~1200).
                if (side == 1 and 270.0 <= cy_px <= 550.0) or (side == 0 and 1060.0 <= cy_px <= 1340.0):
                    seen_now.add((side, 'left' if cx_px < LOGICAL_WIDTH / 2.0 else 'right'))

        badges = (hud or {}).get('tower_badges') or {}
        king_fell = False
        for key in TOWER_ANCHORS:
            if key in self.tower_destroyed:
                continue
            side, label = key
            if key in seen_now:
                self.tower_seen[key] = True
                self.tower_missed[key] = 0
            elif self.tower_seen[key]:
                self.tower_missed[key] += 1

            destroyed_now = False
            if label == 'king':
                if self.tower_seen[key] and self.tower_missed[key] >= 12:
                    destroyed_now = True
            else:
                field = ('own_' if side == 0 else 'enemy_') + label
                gold_px = badges.get(field)
                if isinstance(gold_px, int):
                    if gold_px >= 90:
                        self.tower_badge_seen[key] = True
                        self.tower_badge_missed[key] = 0
                    elif self.tower_badge_seen[key]:
                        self.tower_badge_missed[key] += 1
                # Destroyed if: (a) badge gone >=6 frames AND YOLO also missed tower,
                # OR (b) badge gone >=12 frames even if YOLO mistakes rubble for a tower,
                # OR (c) YOLO missed tower >=12 frames when badge data is absent.
                badge_dead = (
                    (self.tower_badge_missed.get(key, 0) >= 6 and self.tower_missed[key] >= 4)
                    or self.tower_badge_missed.get(key, 0) >= 12
                )
                yolo_dead = (not isinstance(gold_px, int)) and self.tower_seen[key] and self.tower_missed[key] >= 12
                if badge_dead or yolo_dead:
                    destroyed_now = True

            if destroyed_now:
                self.tower_destroyed.add(key)
                _, max_hp = self.tower_hp[key]
                self.tower_hp[key] = (0, max_hp)
                if label == 'king':
                    king_fell = True
        return king_fell

    def _update_clock(self, remaining: int | None, now_ns: int) -> int:
        # Advance smoothly from real monotonic time so tick NEVER freezes (false clock_paused)
        # and NEVER teleports by +40 ticks in one frame (false 40-tick hand-settle timeout!).
        if self.last_clock_ns is None:
            if remaining is not None:
                elapsed_s = max(0, 180 - remaining)
                self.last_tick = max(self.last_tick, int(round(elapsed_s * 20)))
            else:
                self.last_tick += 2
            self.last_clock_ns = now_ns
            if remaining is not None:
                self.last_remaining = remaining
            return self.last_tick

        dt_ticks = int((now_ns - self.last_clock_ns) / 50_000_000)
        if dt_ticks > 0:
            self.last_tick += min(dt_ticks, 8)
            self.last_clock_ns += min(dt_ticks, 8) * 50_000_000

        if remaining is not None:
            if self.last_remaining is not None and remaining > self.last_remaining + 30:
                self.overtime = True
            self.last_remaining = remaining
            elapsed_s = (300 - remaining) if self.overtime else (180 - remaining)
            ocr_tick = int(round(max(0, elapsed_s) * 20))
            # Gently slew forward by at most +3 ticks per OCR anchor to stay synced with game clock.
            if ocr_tick > self.last_tick:
                self.last_tick += min(3, ocr_tick - self.last_tick)
        return self.last_tick

    def _update_hand_and_queue(self, hud: dict, entities: list[dict] = ()) -> None:
        ids = hud.get('hand_card_ids') or []
        was_initialized = bool(getattr(self, '_hand_initialized', False))
        transitions: list[tuple[int, int]] = []
        hand_changed = False
        if len(ids) == 4:
            new_hand = list(self.hand_slots)
            all_confident = True
            for slot, cid in enumerate(ids):
                if cid is not None and cid in self.card_to_deck_idx:
                    idx = self.card_to_deck_idx[cid]
                    if idx != new_hand[slot]:
                        transitions.append((new_hand[slot], idx))
                        new_hand[slot] = idx
                else:
                    all_confident = False
            # Only commit when all 4 hand slots remain distinct; never mutate queue_slots on a transient duplicate!
            if len(set(new_hand)) != 4:
                transitions = []
            else:
                if transitions:
                    self.hand_slots = new_hand
                    hand_changed = True
                if all_confident:
                    self._hand_initialized = True
        # Replacing the synthetic initial [0, 1, 2, 3] guess on first observed hand (e.g. mid-battle attach)
        # is not a card play: never create phantom carrier deployments or evo-cycle advances from it.
        real_transitions = transitions if was_initialized else []

        nxt = hud.get('next_card')
        nxt_idx = (
            self.card_to_deck_idx[int(nxt['card_id'])]
            if isinstance(nxt, dict) and nxt.get('confident') and nxt.get('card_id') in self.card_to_deck_idx
            else None
        )

        # Track deployed Heroes/Champions so they stay out of queue_slots while alive on the field.
        # Preserve deployment state across transient YOLO detection loss while the ability button
        # remains visible; only return a carrier to the queue once it reappears in hand/Next or
        # after 3 consecutive frames where BOTH the ability button AND that carrier are absent.
        ab = hud.get('ability_button') or {}
        btn_visible = bool(ab.get('ready') or ab.get('dimmed'))

        live_own_names = {
            e.get('name') for e in entities
            if e.get('owner') == 1 and e.get('hp', 0) > 0 and e.get('name')
        }
        prev_deployed = set(getattr(self, 'deployed_carriers', set()))
        deployed = set(prev_deployed)
        cycle_map = getattr(self, '_cycle_leaving_candidates', dict(getattr(self, 'cycle_leaving_specs', ())))
        absent_map = getattr(self, '_carrier_absent_streak', None)
        if absent_map is None:
            absent_map = {}
            self._carrier_absent_streak = absent_map
        for played, _ in real_transitions:
            if played in cycle_map:
                deployed.add(played)
                absent_map[played] = 0
        for deck_idx, candidates in cycle_map.items():
            if deck_idx in self.hand_slots or deck_idx == nxt_idx:
                deployed.discard(deck_idx)
                absent_map.pop(deck_idx, None)
                continue
            if live_own_names & candidates:
                deployed.add(deck_idx)
                absent_map[deck_idx] = 0
            elif btn_visible:
                absent_map[deck_idx] = 0
            elif deck_idx in deployed:
                streak = absent_map.get(deck_idx, 0) + 1
                if streak >= 3:
                    deployed.discard(deck_idx)
                    absent_map.pop(deck_idx, None)
                else:
                    absent_map[deck_idx] = streak
        self.deployed_carriers = deployed

        if hand_changed or deployed != prev_deployed:
            next_queue = list(self.queue_slots)
            for played, idx in real_transitions:
                card_id = self.deck[played]['card_id']
                need = CARDS[card_id][2]
                if self.deck[played]['slot_words'][1] == 1 and need > 0:
                    if self.evolution_progress[played] >= need:
                        self.evolution_progress[played] = 0
                    else:
                        self.evolution_progress[played] += 1
                if idx in next_queue:
                    next_queue.remove(idx)
                if played not in next_queue and played not in self.hand_slots and played not in deployed:
                    next_queue.append(played)
            remaining = [i for i in next_queue if i not in self.hand_slots and i not in deployed]
            for i in range(8):
                if i not in self.hand_slots and i not in deployed and i not in remaining:
                    remaining.append(i)
            self.queue_slots = remaining[:4]

        # Sync next_card (queue_slots[0]) directly from the visible bottom-left "Next:" portrait
        # so the queue head is exact from tick 90 instead of guessing before the first full cycle.
        if nxt_idx is not None and nxt_idx not in self.hand_slots and nxt_idx not in deployed:
            rest = [i for i in self.queue_slots if i != nxt_idx and i not in self.hand_slots and i not in deployed]
            for i in range(8):
                if i != nxt_idx and i not in self.hand_slots and i not in deployed and i not in rest:
                    rest.append(i)
            self.queue_slots = [nxt_idx] + rest[:3]

        # Sync live evolution readiness from the bright purple evo banner above each Evo-slot hand card.
        hand_entries = hud.get('hand') or []
        for slot, entry in enumerate(hand_entries):
            if slot >= 4 or not entry.get('confident'):
                continue
            deck_idx = self.hand_slots[slot]
            if self.deck[deck_idx]['slot_words'][1] != 1:
                continue
            cid = self.deck[deck_idx]['card_id']
            need = CARDS[cid][2]
            if need <= 0:
                continue
            glow = float(entry.get('evo_glow') or 0.0)
            if glow >= 0.12:
                self.evolution_progress[deck_idx] = need
            elif glow <= 0.03 and self.evolution_progress[deck_idx] >= need:
                self.evolution_progress[deck_idx] = max(0, need - 1)

    def _note_unconfirmed_plunge(self, key, field, cand, cur_hp, max_hp) -> None:
        """A plunge that went away unconfirmed: an OCR misread (dropped digit, occluded number). Reported once per
        tower and shape under tower_badge_rejects, beside the level-badge rejects."""
        side, label = key
        kind = 'dropped_digit' if cand['hold'] else 'unconfirmed_plunge'
        seen = self.tower_badge_rejects.setdefault(f'{field}_{kind}', dict(
            side='own' if side == 0 else 'enemy', tower=label, shape=kind, tick=cand['tick'],
            read_hp=cand['value'], kept_hp=cur_hp, kept_max_hp=max_hp, rejected=0))
        seen['rejected'] += 1

    def _end_digit_hold(self, key, cand, cur_hp, outcome) -> None:
        """A held dropped-digit reading ended: 'accepted' (still there after TOWER_DIGIT_HOLD_TICKS), 'ended' (a
        reading without the dropped-digit shape arrived) or 'dropped' (the reading went away: a misread)."""
        if not cand['hold'] or len(self.tower_digit_holds) >= TOWER_DIGIT_HOLDS_KEPT:
            return
        side, label = key
        self.tower_digit_holds.append(dict(
            seq=len(self.tower_digit_holds) + 1, side='own' if side == 0 else 'enemy', tower=label, tick=cand['tick'],
            read_hp=cand['value'], kept_hp=cur_hp, held_ticks=self.last_tick - cand['tick'], outcome=outcome))

    def _update_tower_levels(self, towers_read: dict, passes: dict) -> None:
        """Raise a side's tower level from this frame's accepted readings, once confirmed by a later OCR pass."""
        tick = self.last_tick if self.last_tick is not None else 0
        for side in (0, 1):
            evidence: list[tuple[int, int]] = []   # (implied level, OCR pass) per tower read this frame
            for (s, label), _anchor in TOWER_ANCHORS.items():
                key = (s, label)
                field = ('own_' if s == 0 else 'enemy_') + label
                if s != side or key in self.tower_destroyed or key not in self._tower_read:
                    continue
                hp = self.tower_hp[key][0]
                if towers_read.get(field) != hp or not isinstance(passes.get(field), int):
                    continue   # only a value read and accepted this frame, from a known OCR pass, is evidence
                level = implied_tower_level(label == 'king', hp)
                if level is not None:
                    evidence.append((level, passes[field]))
            pending = self._tower_level_pending.get(side)
            if pending is not None and tick - pending[1] > TOWER_LEVEL_PENDING_TICKS:
                self._tower_level_pending.pop(side, None)
                pending = None
            if pending is None:
                if not evidence:
                    continue
                implied = max(level for level, _ in evidence)
                if implied > self.tower_level[side]:
                    # the newest pass seen: a confirmation must come from a pass after all of this frame's readings
                    self._tower_level_pending[side] = (implied, tick, max(p for _, p in evidence))
                continue
            # Only readings from a later OCR pass than the pending one confirm it; a cached value still
            # held from an older pass is not new evidence, whatever pass a sibling tower was read on.
            fresh = [level for level, p in evidence if p > pending[2]]
            if not fresh:
                continue
            implied = max(fresh)
            if implied <= self.tower_level[side]:
                continue   # this pass doesn't back a higher level; keep waiting (the pending level expires)
            level = min(pending[0], implied)   # what both passes agree on
            self._tower_level_pending.pop(side, None)
            self.tower_level[side] = level
            for (s, label) in TOWER_ANCHORS:
                key = (s, label)
                if s != side or key in self.tower_destroyed:
                    continue
                full = tower_max_hp(label == 'king', level)
                hp, max_hp = self.tower_hp[key]
                if key in self._tower_read:
                    self.tower_hp[key] = (hp, max(max_hp, full))
                else:
                    self.tower_hp[key] = (full, full)   # no number shown yet: a full-health tower

    def _update_towers(self, hud: dict) -> list[dict]:
        towers_read = hud.get('towers') or {}
        for key, (name, oid, cx, cy) in TOWER_ANCHORS.items():
            if key in self.tower_destroyed:
                # Never resurrect a destroyed tower from stale cached OCR or rubble digits!
                _, max_hp = self.tower_hp[key]
                self.tower_hp[key] = (0, max_hp)
                continue
            side, label = key
            field = ('own_' if side == 0 else 'enemy_') + label
            hp_val = towers_read.get(field)
            cur_hp, max_hp = self.tower_hp[key]
            if isinstance(hp_val, int) and hp_val > 0:
                if hp_val > max_hp:
                    max_hp = hp_val
                clamped = min(hp_val, max_hp)
                drop = cur_hp - clamped
                cand = self._tower_drop_candidate.get(key)
                if drop > 1000 and clamped <= TOWER_BADGE_MAX:
                    # The level badge read as HP (G-515): never accept it, keep the last good value.
                    if cand is not None:
                        self._end_digit_hold(key, cand, cur_hp, 'ended')
                    self._tower_drop_candidate.pop(key, None)
                    seen = self.tower_badge_rejects.setdefault(field, dict(
                        side='own' if side == 0 else 'enemy', tower=label, tick=self.last_tick,
                        read_hp=clamped, kept_hp=cur_hp, kept_max_hp=max_hp, rejected=0))
                    seen['rejected'] += 1
                elif drop > TOWER_DIGIT_IMPLAUSIBLE_DROP and dropped_digit_shape(cur_hp, clamped):
                    # A dropped digit, not damage: hold it, even across fresh OCR passes.
                    if cand is not None and cand['hold'] and (abs(cand['value'] - clamped) <= 450
                                                              or clamped <= cand['value']):
                        cand['value'] = clamped
                        if self.last_tick - cand['tick'] >= TOWER_DIGIT_HOLD_TICKS:
                            self._end_digit_hold(key, cand, cur_hp, 'accepted')
                            self._tower_drop_candidate.pop(key, None)
                            self.tower_hp[key] = (clamped, max_hp); self._tower_read.add(key)
                    else:
                        if cand is not None:
                            self._end_digit_hold(key, cand, cur_hp, 'dropped')
                            self._note_unconfirmed_plunge(key, field, cand, cur_hp, max_hp)
                        self._tower_drop_candidate[key] = dict(value=clamped, tick=self.last_tick, hold=True)
                elif drop > 1000:
                    # Guard against 1-frame OCR glitches (e.g. 2242 -> 1224): a sudden >1000 HP plunge needs a
                    # second confirming read. A reading without the dropped-digit shape ends a hold at once.
                    if cand is not None and cand['hold']:
                        self._end_digit_hold(key, cand, cur_hp, 'ended')
                        cand['hold'] = False
                    if cand is not None and (abs(cand['value'] - clamped) <= 450 or clamped <= cand['value']):
                        self._tower_drop_candidate.pop(key, None)
                        self.tower_hp[key] = (clamped, max_hp); self._tower_read.add(key)
                    else:
                        if cand is not None:
                            self._note_unconfirmed_plunge(key, field, cand, cur_hp, max_hp)
                        self._tower_drop_candidate[key] = dict(value=clamped, tick=self.last_tick, hold=False)
                else:
                    self._tower_drop_candidate.pop(key, None)
                    if cand is not None:
                        self._end_digit_hold(key, cand, cur_hp, 'dropped' if clamped > cand['value'] else 'ended')
                        self._note_unconfirmed_plunge(key, field, cand, cur_hp, max_hp)
                    self.tower_hp[key] = (clamped, max_hp); self._tower_read.add(key)
        self._update_tower_levels(towers_read, hud.get('tower_passes') or {})
        entities = []
        for key, (name, oid, cx, cy) in TOWER_ANCHORS.items():
            side, _ = key
            cur_hp, max_hp = self.tower_hp[key]
            if cur_hp <= 0:
                continue
            # Raw coordinates for own=1: canonical(u, 1) == (u['x'], 32000 - u['y'])
            entities.append(dict(
                object_id=oid,
                name=name,
                owner=1 if side == 0 else 0,
                x=cx,
                y=32000 - cy,
                hp=cur_hp,
                max_hp=max_hp,
                shield=0,
                level=self.card_level,
            ))
        return entities

    def observe(
        self,
        rgb: np.ndarray,
        *,
        captured_ns: int | None = None,
        read_towers: bool = True,
        read_ocr: bool = True,
        ocr_targets: tuple[str, ...] | None = None,
    ) -> dict:
        now_ns = captured_ns if captured_ns is not None else fine_clock.now_ns()
        hud = self.hud.read(rgb, read_towers=read_towers, read_ocr=read_ocr, ocr_targets=ocr_targets)
        tick = self._update_clock(hud.get('remaining_seconds'), now_ns)
        raw_dets: list[dict] = []
        king_fell = False
        if self.detector is not None:
            if isinstance(self.detector, OnnxArenaDetector):
                raw_dets = self.detector.detect(
                    rgb,
                    allowed_own_names=self.allowed_own_names,
                    entity_names=self.entity_names,
                )
            else:
                raw_dets = self.detector.detect(rgb)
                if len(raw_dets) > 1:
                    raw_dets = _per_side_cross_class_nms(raw_dets, entity_names=self.entity_names, iou_thresh=0.50)
            king_fell = self._update_tower_presence(raw_dets, hud)
        elif hud.get('tower_badges'):
            king_fell = self._update_tower_presence([], hud)
        deflect_markers = []
        visible_monks = []
        entities = self._update_towers(hud)
        projectiles = []

        if self.detector is not None:
            king_boxes = [
                (int(d['side']), d['bbox_px'])
                for d in raw_dets
                if d['name'] in KING_TOWERS
            ]
            track_inputs = []
            proj_inputs = []
            for d in raw_dets:
                name = d['name']
                if name in ARENA_TOWERS:
                    continue
                x1, y1, x2, y2 = d['bbox_px']
                px, py = (x1 + x2) / 2.0, (y1 + y2) / 2.0
                g = self.geom.get(name, {})
                is_air = bool(g.get('air'))
                is_bldg = bool(g.get('building'))
                raw_cx, raw_cy = pixel_to_canonical_raw(px, py, air=is_air, building=is_bldg)
                cx = int(round(max(0.0, min(18000.0, raw_cx))))
                cy = int(round(max(0.0, min(32000.0, raw_cy))))
                if name == 'Deflect':
                    deflect_markers.append(dict(x=cx, y=32000 - cy))
                    continue
                if name not in self.geom:
                    proj_inputs.append(dict(name=name, side=d['side'], cx=cx, cy=cy))
                    continue
                # Reject stadium/HUD border hallucinations outside the playable 18x32 arena
                # (e.g. top-right arena trophy misread as an ElixirCollector at raw_cy > 32000).
                if raw_cx < -800.0 or raw_cx > 18800.0 or raw_cy < -500.0 or raw_cy > 31600.0:
                    continue
                if is_bldg and (raw_cy < 500.0 or raw_cy > 31000.0):
                    continue
                # Reject low-confidence King Tower skin phantoms (e.g. tower wing misread as WitchMother).
                conf = float(d.get('confidence', 1.0))
                if conf < 0.58 and king_boxes:
                    area = max(1.0, (x2 - x1) * (y2 - y1))
                    is_king_phantom = False
                    for kside, (kx1, ky1, kx2, ky2) in king_boxes:
                        if kside != int(d['side']):
                            continue
                        ix = max(0.0, min(x2, kx2) - max(x1, kx1))
                        iy = max(0.0, min(y2, ky2) - max(y1, ky1))
                        if (ix * iy) / area >= 0.50 and ((kside == 1 and py < 260.0) or (kside == 0 and py > 1280.0)):
                            is_king_phantom = True
                            break
                    if is_king_phantom:
                        continue
                # Defense-in-depth: never emit hallucinated friendly units outside the active 8-card deck.
                if int(d['side']) == 0 and name not in self.allowed_own_names:
                    continue
                if name == 'Monk':
                    visible_monks.append(dict(x=cx, y=32000 - cy, owner=1 - int(d['side'])))
                hp_ratio = estimate_unit_hp_ratio(rgb, d['bbox_px'], d['side'])
                track_inputs.append(dict(name=name, side=d['side'], x=cx, y=cy, hp_ratio=hp_ratio, confidence=conf))

            if self.barrel_detector is not None and not any(p['name'].startswith('GoblinBarrelSpell') and p['side'] == 1 for p in proj_inputs):
                proj_inputs.extend(self.barrel_detector.detect_enemy_barrels(rgb, tick))

            projectiles = self.projectile_tracker.update(proj_inputs, tick)

            for tr in self.tracker.update(track_inputs):
                g = self.geom.get(tr.name, {})
                base_hp = int(g.get('base_hp') or 0)
                mount_name = COMPOUND_BASE_HP.get(tr.name)
                if mount_name:
                    mount_hp = int((self.geom.get(mount_name) or {}).get('base_hp') or 0)
                    base_hp = max(base_hp, mount_hp)
                scale = 1.1 ** max(0, self.card_level - 1)
                max_hp = max(50, int(round(base_hp * scale))) if base_hp > 0 else 800
                cur_hp = max(1, int(round(max_hp * tr.hp_ratio)))
                is_building = bool(g.get('building'))
                entities.append(dict(
                    object_id=tr.object_id,
                    name=tr.name,
                    owner=1 if tr.side == 0 else 0,
                    x=tr.x,
                    y=32000 - tr.y,
                    hp=cur_hp,
                    max_hp=max_hp,
                    shield=0,
                    level=self.card_level,
                    state=0 if is_building else 1,
                    deploy_ms=0,
                    attack_ms=0,
                    load_ms=0,
                    confidence=round(float(tr.confidence), 4),
                ))

            # Assign nearest visible opposite-side target within 6 tiles for active units.
            for ent in entities:
                if ent['name'] in ARENA_TOWERS:
                    ent.setdefault('state', 0)
                    ent.setdefault('deploy_ms', 0)
                    ent.setdefault('attack_ms', 0)
                    ent.setdefault('load_ms', 0)
                    continue
                best_d2 = 6000 * 6000
                best_t = None
                ex, ey, eown = ent['x'], ent['y'], ent['owner']
                for other in entities:
                    if other['owner'] == eown or other['hp'] <= 0:
                        continue
                    dx = other['x'] - ex
                    dy = other['y'] - ey
                    d2 = dx * dx + dy * dy
                    if d2 <= best_d2:
                        best_d2 = d2
                        best_t = other
                if best_t is not None:
                    ent['target'] = best_t['object_id']
                    ent['target_x'] = best_t['x']
                    ent['target_y'] = best_t['y']

        hud_visible = self.is_battle_hud(rgb, hud)
        if hud_visible:
            self.frames_seen += 1
            self.hud_missing_since = None
        elif self.frames_seen >= 5 and self.hud_missing_since is None:
            self.hud_missing_since = now_ns
        hud_gone = (
            self.hud_missing_since is not None
            and (now_ns - self.hud_missing_since) >= 1_200_000_000
        )
        finalized = bool(king_fell or hud_gone)
        self._update_hand_and_queue(hud, entities)
        abilities = [] if finalized else self._update_abilities(hud, entities, update_absence=False)

        return dict(
            pid=self.pid,
            game_version=160635013,
            captured_ns=now_ns,
            ended_ns=fine_clock.now_ns(),
            state_address=self.state_address,
            world_address=self.world_address,
            tick=tick,
            own=1,
            finalized=finalized,
            deck_name=self.deck_id,
            deck=self.deck,
            deck_levels=self.deck_levels,
            hand_slots=list(self.hand_slots[:4]),
            queue_slots=list(self.queue_slots[:4]),
            elixir=int(hud['elixir_raw']),
            evolution_progress=list(self.evolution_progress),
            entities=entities,
            projectiles=projectiles,
            deflectors=visual_deflectors(deflect_markers, visible_monks),
            ignored=[],
            abilities=abilities,
            deployment_queue=None,
            vision_hud=hud,
            tower_badge_rejects={k: dict(v) for k, v in self.tower_badge_rejects.items()},
            tower_digit_holds=[dict(h) for h in self.tower_digit_holds],
        )

    def _update_abilities(self, hud: dict, entities: list[dict], *, update_absence: bool = True) -> list[dict]:
        """Emit live Hero/Champion ability state from the visual ability button + deck metadata."""
        specs = self.ability_specs if getattr(self, 'ability_specs', None) else ([self.ability_spec] if self.ability_spec is not None else [])
        if not specs:
            return []
        ab = hud.get('ability_button') or {}
        btn_ready = bool(ab.get('ready'))
        btn_dimmed = bool(ab.get('dimmed'))
        absent_map = getattr(self, '_carrier_absent_streak', None)
        if absent_map is None:
            absent_map = {}
            self._carrier_absent_streak = absent_map
        if not btn_ready and not btn_dimmed:
            self._ability_ready_streak = 0
            self._ability_absent_streak += 1
            if update_absence:
                live_own_names = {
                    e.get('name') for e in entities
                    if e.get('owner') == 1 and e.get('hp', 0) > 0 and e.get('name')
                }
                for sp in specs:
                    d_idx = sp.get('deck_idx')
                    if d_idx is None:
                        continue
                    if live_own_names & sp['candidate_names']:
                        absent_map[d_idx] = 0
                    elif d_idx in self.deployed_carriers:
                        streak = absent_map.get(d_idx, 0) + 1
                        if streak >= 3:
                            self.deployed_carriers.discard(d_idx)
                            absent_map.pop(d_idx, None)
                        else:
                            absent_map[d_idx] = streak
            if self._ability_absent_streak >= 3:
                self._ability_unit_id = -1
                self._ability_spec_active = self.ability_spec
            return []

        for sp in specs:
            d_idx = sp.get('deck_idx')
            if d_idx is not None:
                absent_map[d_idx] = 0

        if self._ability_unit_id < 0 or self._ability_absent_streak >= 3:
            self._ability_epoch += 1
            self._ability_unit_id = -1
        self._ability_absent_streak = 0

        # When a deck holds two Heroes/Champions, only emit an ability when the visible button
        # can be tied unambiguously to a single deployed + live carrier; keep masked whenever
        # multiple carriers are deployed (even if YOLO temporarily loses sight of one).
        if len(specs) > 1:
            live_by_idx = {
                sp['deck_idx']: [
                    e for e in entities
                    if e.get('owner') == 1 and e.get('hp', 0) > 0 and e.get('name') in sp['candidate_names']
                ]
                for sp in specs
            }
            for sp in specs:
                if live_by_idx[sp['deck_idx']]:
                    self.deployed_carriers.add(sp['deck_idx'])
            possible_specs = [
                sp for sp in specs
                if sp['deck_idx'] in self.deployed_carriers or live_by_idx[sp['deck_idx']]
            ]
            if len(possible_specs) != 1:
                self._ability_ready_streak = 0
                return []
            spec = possible_specs[0]
            own_carriers = live_by_idx[spec['deck_idx']]
            if not own_carriers:
                self._ability_ready_streak = 0
                return []
            if spec is not self._ability_spec_active:
                self._ability_epoch += 1
                self._ability_unit_id = -1
                self._ability_ready_streak = 0
            self._ability_spec_active = spec
            carrier_ids = {int(e['object_id']) for e in own_carriers}
            if self._ability_unit_id not in carrier_ids:
                own_carriers.sort(key=lambda e: (e['name'] != spec['champion'], -float(e.get('confidence', 0.0))))
                self._ability_unit_id = int(own_carriers[0]['object_id'])
        else:
            spec = specs[0]
            self._ability_spec_active = spec
            cands = spec['candidate_names']
            own_carriers = [
                e for e in entities
                if e.get('owner') == 1 and e.get('hp', 0) > 0 and e.get('name') in cands
            ]
            carrier_ids = {int(e['object_id']) for e in own_carriers}
            if self._ability_unit_id in carrier_ids:
                pass
            elif own_carriers and (self._ability_unit_id < 0 or self._ability_unit_id >= 8_500_000):
                # Prefer exact hero entity match over base card name if both appear.
                own_carriers.sort(key=lambda e: (e['name'] != spec['champion'], -float(e.get('confidence', 0.0))))
                self._ability_unit_id = int(own_carriers[0]['object_id'])
            elif self._ability_unit_id < 0:
                self._ability_unit_id = 8_500_000 + self._ability_epoch

        if btn_ready:
            self._ability_ready_streak += 1
        else:
            self._ability_ready_streak = 0
        confirmed_ready = bool(btn_ready and self._ability_ready_streak >= self._ability_confirm_frames)
        elixir_raw = int(hud.get('elixir_raw') or 0)
        # While dimmed solely due to insufficient elixir, the Hero/Champion still holds its charge.
        charges = 1 if (btn_ready or elixir_raw < spec['cost'] * 10000) else 0
        return [
            dict(
                slot=int(spec['slot']),
                controller=f'vision-ability-{self._ability_epoch}',
                champion=str(spec['champion']),
                unit=int(self._ability_unit_id),
                state=2 if confirmed_ready else 1,
                cooldown_ms=0,
                configured_cooldown_ms=int(spec['cooldown_ms']),
                charges=int(charges),
                cost=int(spec['cost']),
                ready=confirmed_ready,
            )
        ]
