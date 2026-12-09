"""Fast, deck-aware visual HUD reader for 1080x1920 Clash Royale frames.

Reads fixed HUD elements without root or memory access:
- Match clock (0:00..3:00) and overtime phase
- Own elixir bar (sub-millisecond pixel fill) cross-checked with whole-digit OCR
- Own 4-card hand (deck-scoped template correlation for the confirmed 8-card deck)
- Princess and damaged King tower HP via bounded OCR
- Hero/Champion ability button readiness region

Includes a 1-to-1 shadow comparator against memory_policy.parse_snapshot so
visual HUD accuracy can be measured before replacing the rooted observer.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import threading
import time

import numpy as np
from PIL import Image

from .deck_catalog import DECK_CATALOG
from .install_config import ROOT
from .mouse_input import LOGICAL_HEIGHT, LOGICAL_WIDTH

HAND_X = (245, 450, 650, 855)
HAND_BOXES = tuple((x + 22, 1640, x + 160, 1760) for x in HAND_X)
EVO_BANNER_BOXES = tuple((x + 15, 1595, x + 165, 1638) for x in HAND_X)
NEXT_CARD_BOX = (66, 1808, 134, 1868)
CLOCK_BOX = (905, 42, 1070, 110)
ELIXIR_TEXT_BOX = (290, 1825, 375, 1890)
ELIXIR_BAR_BOX = (291, 1852, 1041, 1864)
ABILITY_BUTTON_BOX = (925, 1385, 1035, 1495)
ABILITY_ELIXIR_DROP_BOX = (875, 1365, 950, 1445)
TOWER_HP_BOXES = {
    'own_left': (200, 1175, 340, 1230),
    'own_right': (765, 1175, 910, 1230),
    'enemy_left': (210, 225, 355, 290),
    'enemy_right': (780, 225, 920, 295),
    'own_king': (440, 1410, 625, 1490),
    'enemy_king': (440, 20, 625, 90),
}
PRINCESS_BADGE_BOXES = {
    'own_left': (168, 1165, 225, 1235),
    'own_right': (730, 1165, 790, 1235),
    'enemy_left': (168, 225, 225, 295),
    'enemy_right': (730, 225, 790, 295),
}
TEMPLATE_SIZE = (60, 52)
# Off-deck hand evidence (screen vision's "hand does not match the selected deck"): see off_deck_probe.
OFF_DECK_MIN_SCORE = 0.80
OFF_DECK_MIN_MARGIN = 0.15


def _grad_feature(gray: np.ndarray) -> np.ndarray:
    """High-pass gradient feature invariant to darkened/unaffordable card curtain."""
    gx = gray[:, 1:] - gray[:, :-1]
    gy = gray[1:, :] - gray[:-1, :]
    return np.concatenate([gx.ravel(), (gy * 0.5).ravel()])


def _norm_rows(mat: np.ndarray) -> np.ndarray:
    """Zero-mean L2-normalize each row of a [N, D] float32 matrix for vectorized correlation."""
    centered = mat - mat.mean(axis=1, keepdims=True)
    norms = np.linalg.norm(centered, axis=1, keepdims=True)
    return np.divide(centered, np.maximum(norms, 1e-9), dtype=np.float32)


def _norm_corr(a: np.ndarray, b: np.ndarray) -> float:
    a0 = a - float(a.mean())
    b0 = b - float(b.mean())
    denom = float(np.linalg.norm(a0) * np.linalg.norm(b0))
    return float(np.dot(a0.ravel(), b0.ravel()) / denom) if denom > 1e-9 else 0.0


def _crop_gray_feature(rgb: np.ndarray, box: tuple[int, int, int, int], dx: int = 0, dy: int = 0) -> np.ndarray:
    x1, y1, x2, y2 = box
    patch = rgb[max(0, y1 + dy):min(LOGICAL_HEIGHT, y2 + dy), max(0, x1 + dx):min(LOGICAL_WIDTH, x2 + dx)]
    resized = Image.fromarray(patch).resize(TEMPLATE_SIZE, Image.Resampling.BILINEAR)
    return np.asarray(resized, dtype=np.float32).mean(axis=2)


def read_elixir_bar_rgb(rgb: np.ndarray) -> float:
    """Estimate elixir (0.0..10.0) from exact 75px/elixir pip grid (<0.3ms).

    Calibrated on live 1080x1920 frames: pip boundaries sit cleanly at x=291 (0.0)
    through x=1041 (10.0) (exactly 75.0 px per elixir). Reading the upper band
    (y=1852..1864) avoids the "Max: 10" text overlay, and scanning right-to-left
    for the rightmost sustained filled run (>=5 cols) prevents the left-side
    whole-number digit from truncating readings at 2-10 elixir.
    """
    x1, y1, x2, y2 = ELIXIR_BAR_BOX
    bar = rgb[y1:y2, x1:x2].astype(np.int16)
    r, g, b = bar[:, :, 0], bar[:, :, 1], bar[:, :, 2]
    # Completed magenta pips / full-bar white-pink flash OR active filling purple-blue pip.
    filled = ((r > 150) & (b > 150)) | ((r > 24) & (b > 135) & ((b - g) > 50))
    col_ok = filled.mean(axis=0) > 0.45
    run = 0
    end_col = 0
    for i in range(len(col_ok) - 1, -1, -1):
        if col_ok[i]:
            run += 1
            if run >= 5:
                end_col = i + run
                break
        else:
            run = 0
    width = max(1, x2 - x1)
    return float(min(10.0, max(0.0, end_col / float(width) * 10.0)))


def read_evo_glow_ratio(rgb: np.ndarray, slot: int) -> float:
    """Fraction of bright purple evolution pixels directly above a hand slot."""
    x1, y1, x2, y2 = EVO_BANNER_BOXES[slot]
    patch = rgb[y1:y2, x1:x2].astype(np.int16)
    purple = (patch[:, :, 0] > 130) & (patch[:, :, 2] > 165) & (patch[:, :, 1] < 130)
    return float(purple.mean())


def read_tower_badges(rgb: np.ndarray) -> dict[str, int]:
    """Count bright gold crown-level badge pixels beside each Princess Tower (<0.1ms).

    An intact Princess Tower always displays its gold level crown (~350-570 gold px);
    destroyed rubble drops immediately to 0 gold px.
    """
    out = {}
    for name, (x1, y1, x2, y2) in PRINCESS_BADGE_BOXES.items():
        patch = rgb[y1:y2, x1:x2].astype(np.int16)
        gold = (patch[:, :, 0] > 205) & (patch[:, :, 1] > 160) & (patch[:, :, 2] < 80)
        out[name] = int(gold.sum())
    return out


def read_ability_button_metrics(rgb: np.ndarray) -> dict:
    """Detect Hero/Champion ability button readiness from its cyan ring and magenta elixir drop (<0.2ms).

    Calibrated across 5,634 live 1080x1920 frames across multiple arenas:
    - Lit & ready button: drop_magenta_px ~ 385-1135, cyan_px ~ 2600-3930, sat ~ 103-114.
    - Present but dimmed/unaffordable button: grayscale (sat < 8, mean_luma > 80, drop_magenta_px < 40).
    - Absent (including bright arena walls) / end screen: drop_magenta_px <= 19 or cyan_px <= 133.
    """
    x1, y1, x2, y2 = ABILITY_BUTTON_BOX
    patch = rgb[y1:y2, x1:x2]
    pf = patch.astype(np.float32)
    mean_luma = float(pf.mean())
    sat = float((pf.max(axis=2) - pf.min(axis=2)).mean())
    pi = patch.astype(np.int16)
    cyan_px = int(((pi[:, :, 2] > 175) & (pi[:, :, 1] > 110) & (pi[:, :, 0] < 120)).sum())

    dx1, dy1, dx2, dy2 = ABILITY_ELIXIR_DROP_BOX
    drop = rgb[dy1:dy2, dx1:dx2].astype(np.int16)
    drop_mag_px = int(((drop[:, :, 0] > 165) & (drop[:, :, 2] > 145) & (drop[:, :, 1] < 110)).sum())

    ready = bool(drop_mag_px >= 250 and cyan_px >= 600 and sat >= 45.0)
    dimmed = bool((not ready) and sat < 8.0 and mean_luma > 80.0 and drop_mag_px < 40)
    return dict(
        mean_luma=round(mean_luma, 2),
        saturation=round(sat, 2),
        drop_magenta_px=drop_mag_px,
        cyan_px=cyan_px,
        ready=ready,
        dimmed=dimmed,
    )


def load_hand_templates(template_dir: Path | None = None, allowed_card_ids: set[int] | None = None) -> dict[int, list[np.ndarray]]:
    """Load calibrated hand-card portrait templates, optionally scoped to one deck."""
    folder = Path(template_dir) if template_dir is not None else (ROOT / 'runtime/official-hand-reference')
    index_path = folder / 'index.json'
    if not index_path.is_file():
        return {}
    records = json.loads(index_path.read_text(encoding='utf-8'))
    templates: dict[int, list[np.ndarray]] = {}
    for rec in records:
        cid = int(rec['card_id'])
        if allowed_card_ids is not None and cid not in allowed_card_ids:
            continue
        img_path = folder / Path(rec['path']).name
        if not img_path.is_file():
            continue
        with Image.open(img_path) as im:
            arr = np.asarray(im.convert('RGB').resize(TEMPLATE_SIZE, Image.Resampling.BILINEAR), dtype=np.float32).mean(axis=2)
            templates.setdefault(cid, []).append(arr)
    return templates


class VisualHudReader:
    """Deck-aware visual HUD reader for 1080x1920 RGB battle frames."""

    def __init__(
        self,
        deck_id: str | None = None,
        template_dir: Path | None = None,
        ocr=None,
        enable_ocr: bool = True,
        async_ocr: bool = False,
        ocr_interval_s: float = 0.75,
    ):
        self.deck_id = deck_id
        self.allowed_card_ids = set(DECK_CATALOG[deck_id][2]) if deck_id and deck_id in DECK_CATALOG else None
        self.templates = load_hand_templates(template_dir, self.allowed_card_ids)
        # Always supplement scoped deck templates with the bundled official hand reference so
        # every card in all catalog/custom decks (including base, evo, and hero art variants
        # not present in harvested frames) is covered.
        if self.allowed_card_ids is not None and template_dir is not None:
            official_dir = (ROOT / 'runtime/official-hand-reference').resolve()
            if Path(template_dir).resolve() != official_dir:
                for cid, tmpls in load_hand_templates(None, self.allowed_card_ids).items():
                    self.templates.setdefault(cid, []).extend(tmpls)
        self.grad_templates = {
            cid: [_grad_feature(t) for t in tmpls]
            for cid, tmpls in self.templates.items()
        }
        # Pre-normalize flattened gray & gradient template matrices once for ~10x faster BLAS matching.
        self._sorted_cids = sorted(self.templates.keys())
        self._gray_mats = {
            cid: _norm_rows(np.asarray([t.ravel() for t in self.templates[cid]], dtype=np.float32)).T
            for cid in self._sorted_cids
        }
        self._grad_mats = {
            cid: _norm_rows(np.asarray([gt.ravel() for gt in self.grad_templates[cid]], dtype=np.float32)).T
            for cid in self._sorted_cids
        }
        # Off-deck templates load in the background so the first battle frame never waits for them.
        self._off_deck_mats: tuple[list[int], dict, dict] | None = None
        self._off_deck_thread: threading.Thread | None = None
        if self.allowed_card_ids:
            self._off_deck_thread = threading.Thread(target=self._load_off_deck_mats, name='off-deck-templates', daemon=True)
            self._off_deck_thread.start()
        self._ocr = ocr
        self._enable_ocr = enable_ocr
        self._async_ocr = bool(async_ocr)
        self._ocr_interval_s = max(0.1, float(ocr_interval_s))
        self._ocr_lock = threading.Lock()
        self._ocr_event = threading.Event()
        self._ocr_stop = threading.Event()
        self._pending_rgb: np.ndarray | None = None
        self._last_ocr_submit = 0.0
        self._cached_clock_text: str | None = None
        self._cached_remaining: int | None = None
        self._cached_towers: dict[str, int | None] = {}
        # Which OCR pass read each cached tower value: a cached value repeats on every frame until the next pass (or
        # through one missed pass), so a reading is only fresh evidence when its pass number is new.
        self._ocr_pass = 0
        self._cached_tower_pass: dict[str, int] = {}
        self._ocr_thread: threading.Thread | None = None

    def close(self) -> None:
        self._ocr_stop.set()
        self._ocr_event.set()
        thread = self._ocr_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=1.0)
        self._ocr_thread = None

    def _ensure_ocr_thread(self) -> None:
        if not self._enable_ocr or self._ocr_stop.is_set():
            return
        if self._ocr_thread is None or not self._ocr_thread.is_alive():
            self._ocr_thread = threading.Thread(target=self._ocr_worker, name='vision-hud-ocr', daemon=True)
            self._ocr_thread.start()

    def _submit_async_ocr(self, rgb: np.ndarray) -> None:
        if not self._enable_ocr or self._ocr_stop.is_set():
            return
        now = time.monotonic()
        with self._ocr_lock:
            if self._pending_rgb is not None:
                return
            if self._last_ocr_submit > 0.0 and (now - self._last_ocr_submit) < self._ocr_interval_s:
                return
            self._pending_rgb = rgb.copy()
            self._last_ocr_submit = now
        self._ensure_ocr_thread()
        self._ocr_event.set()

    def _ocr_worker(self) -> None:
        miss_counts: dict[str, int] = {}
        while not self._ocr_stop.is_set():
            if not self._ocr_event.wait(timeout=0.5):
                continue
            self._ocr_event.clear()
            if self._ocr_stop.is_set():
                break
            with self._ocr_lock:
                rgb = self._pending_rgb
                self._pending_rgb = None
            if rgb is None:
                continue
            with self._ocr_lock:
                self._ocr_pass += 1
                pass_no = self._ocr_pass
            try:
                clock_text = self._ocr_text(rgb, CLOCK_BOX, min_conf=0.88)
                remaining = None
                if clock_text and re.fullmatch(r'[0-3]:[0-5][0-9]', clock_text):
                    remaining = 60 * int(clock_text[0]) + int(clock_text[2:])
                if remaining is not None:
                    with self._ocr_lock:
                        self._cached_clock_text = clock_text
                        self._cached_remaining = remaining
                if self._ocr_stop.is_set():
                    break
                # Read all 6 towers (including awake King Towers) and clear stale cached values on rubble.
                targets = ('own_left', 'own_right', 'enemy_left', 'enemy_right', 'own_king', 'enemy_king')
                for name in targets:
                    if self._ocr_stop.is_set():
                        break
                    txt = self._ocr_text(rgb, TOWER_HP_BOXES[name], min_conf=0.88)
                    cleaned = re.sub(r'[ ,]', '', txt) if txt else ''
                    cap = 8500 if 'king' in name else 5500
                    val = int(cleaned) if cleaned.isdigit() and 0 < int(cleaned) <= cap else None
                    if val is not None:
                        miss_counts[name] = 0
                        with self._ocr_lock:
                            self._cached_towers[name] = val
                            self._cached_tower_pass[name] = pass_no
                    else:
                        miss_counts[name] = miss_counts.get(name, 0) + 1
                        if miss_counts[name] >= 2:
                            with self._ocr_lock:
                                self._cached_towers.pop(name, None)
                                self._cached_tower_pass.pop(name, None)
            except Exception:
                # Never let background OCR errors disrupt the live controller thread.
                continue

    def _get_ocr(self):
        if not self._enable_ocr:
            return None
        if self._ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            self._ocr = RapidOCR(intra_op_num_threads=1, inter_op_num_threads=1, use_cls=False)
        return self._ocr

    def _ocr_text(self, rgb: np.ndarray, box: tuple[int, int, int, int], min_conf: float = 0.88) -> str | None:
        ocr = self._get_ocr()
        if ocr is None:
            return None
        x1, y1, x2, y2 = box
        crop = rgb[y1:y2, x1:x2]
        # 2x upscale + edge pad lifts RapidOCR accuracy on short white-on-red/black Clash digits to >99%.
        up = np.asarray(
            Image.fromarray(crop).resize((crop.shape[1] * 2, crop.shape[0] * 2), Image.Resampling.BILINEAR),
            dtype=np.uint8,
        )
        pad = np.pad(up, ((16, 16), (16, 16), (0, 0)), mode='edge')
        crop_bgr = np.ascontiguousarray(pad[:, :, ::-1])
        try:
            result, _ = ocr(crop_bgr, use_det=True, use_cls=False)
        except TypeError:
            result, _ = ocr(crop_bgr)
        if not result:
            return None
        candidates = []
        for item in result:
            if len(item) >= 3:
                txt, conf = str(item[1]).strip(), float(item[2])
            elif len(item) == 2:
                txt, conf = str(item[0]).strip(), float(item[1])
            else:
                continue
            if conf >= min_conf and any(ch.isdigit() for ch in txt):
                candidates.append((conf, txt))
        if not candidates:
            return None
        candidates.sort(reverse=True)
        return candidates[0][1]

    def identify_hand(self, rgb: np.ndarray) -> list[dict]:
        """Identify the 4 hand slots using vectorized grayscale + gradient templates and distinct assignment."""
        if not self.templates:
            return [dict(slot=i, card_id=None, score=0.0, margin=0.0, confident=False, evo_glow=read_evo_glow_ratio(rgb, i)) for i in range(4)]
        cids = self._sorted_cids
        score_matrix = np.zeros((4, len(cids)), dtype=np.float32)
        for slot, box in enumerate(HAND_BOXES):
            # Include vertical lift (dy=-16, -28) so pre-selected/leaning cards still match cleanly.
            crops = [_crop_gray_feature(rgb, box, dx, dy) for dy in (0, -16, -28) for dx in (-2, 0, 2)]
            c_mat = _norm_rows(np.asarray([c.ravel() for c in crops], dtype=np.float32))
            gc_mat = _norm_rows(np.asarray([_grad_feature(c) for c in crops], dtype=np.float32))
            for ci, cid in enumerate(cids):
                g_score = float((c_mat @ self._gray_mats[cid]).max())
                e_score = float((gc_mat @ self._grad_mats[cid]).max()) * 1.05
                score_matrix[slot, ci] = max(g_score, e_score)

        # Solve optimal distinct 4-card assignment when at least 4 templates exist (<=8 cards per deck -> exact).
        if len(cids) >= 4 and len(cids) <= 12:
            best_total = -1e9
            best_assign = None
            n = len(cids)
            for a in range(n):
                sa = float(score_matrix[0, a])
                for b in range(n):
                    if b == a:
                        continue
                    sab = sa + float(score_matrix[1, b])
                    for c in range(n):
                        if c == a or c == b:
                            continue
                        sabc = sab + float(score_matrix[2, c])
                        for d in range(n):
                            if d == a or d == b or d == c:
                                continue
                            total = sabc + float(score_matrix[3, d])
                            if total > best_total:
                                best_total = total
                                best_assign = (a, b, c, d)
            chosen_indices = list(best_assign)
        else:
            chosen_indices = [int(score_matrix[slot].argmax()) for slot in range(4)]

        results = []
        for slot, ci in enumerate(chosen_indices):
            row = score_matrix[slot]
            best_score = float(row[ci])
            other = [float(row[j]) for j in range(len(cids)) if j != ci]
            second_score = max(other) if other else 0.0
            margin = best_score - second_score
            confident = best_score >= 0.72 and (len(cids) == 1 or margin >= 0.05)
            cid = cids[ci]
            results.append(dict(
                slot=slot,
                card_id=cid if confident else None,
                best_card_id=cid,
                score=round(best_score, 4),
                margin=round(margin, 4),
                confident=bool(confident),
                evo_glow=round(read_evo_glow_ratio(rgb, slot), 4),
            ))
        return results

    def _load_off_deck_mats(self) -> None:
        """Templates of every card NOT in the selected deck, from the bundled official reference only (harvested
        crops carry labels that can be wrong). Runs once; a failed load leaves the probe unavailable for good."""
        try:
            allowed = self.allowed_card_ids or set()
            pool = {cid: tmpls for cid, tmpls in load_hand_templates(None, None).items() if cid not in allowed and tmpls}
            cids = sorted(pool)
            gray = {cid: _norm_rows(np.asarray([t.ravel() for t in pool[cid]], dtype=np.float32)).T for cid in cids}
            grad = {cid: _norm_rows(np.asarray([_grad_feature(t).ravel() for t in pool[cid]], dtype=np.float32)).T for cid in cids}
            self._off_deck_mats = (cids, gray, grad)
        except Exception:
            self._off_deck_mats = ([], {}, {})

    def off_deck_ready(self, timeout: float | None = None) -> bool:
        """Wait up to timeout for the off-deck templates; True once loaded (tests and tools)."""
        if self._off_deck_thread is not None:
            self._off_deck_thread.join(timeout)
        return self._off_deck_mats is not None

    def off_deck_probe(self, rgb: np.ndarray) -> dict:
        """Does a hand slot show a card that is NOT in the selected deck? (screen vision has no deck read)

        For each slot, compares the best match among every other known card with the best match among the
        selected deck's own cards. A slot is evidence only when an off-deck card matches well
        (>= OFF_DECK_MIN_SCORE) and clearly better than any deck card (by >= OFF_DECK_MIN_MARGIN); an unclear
        slot is never evidence. Unavailable (no evidence possible) without a catalog deck whose eight cards all
        have templates. Measured on 4,980 labelled battle frames (outputs/vision-dataset-v1, 6 decks) scored against
        all 82 catalog decks: 8 slots of the correct deck were evidence (never two in one frame), so the caller
        needs two slots, or one far clearer slot, over several frames."""
        allowed = self.allowed_card_ids
        if (not isinstance(rgb, np.ndarray) or rgb.shape != (LOGICAL_HEIGHT, LOGICAL_WIDTH, 3)
                or not allowed or any(cid not in self._gray_mats for cid in allowed)):
            return dict(available=False, slots=[])
        mats = self._off_deck_mats
        if mats is None:   # still loading: no evidence yet, never a delay
            return dict(available=False, slots=[])
        off_cids, off_gray, off_grad = mats
        if not off_cids:
            return dict(available=False, slots=[])
        deck_cids = sorted(allowed)
        slots = []
        for slot, box in enumerate(HAND_BOXES):
            crops = [_crop_gray_feature(rgb, box, dx, dy) for dy in (0, -16, -28) for dx in (-2, 0, 2)]
            c_mat = _norm_rows(np.asarray([c.ravel() for c in crops], dtype=np.float32))
            gc_mat = _norm_rows(np.asarray([_grad_feature(c).ravel() for c in crops], dtype=np.float32))

            def score(gray, grad, cid):
                return max(float((c_mat @ gray[cid]).max()), float((gc_mat @ grad[cid]).max()) * 1.05)
            in_score = max(score(self._gray_mats, self._grad_mats, cid) for cid in deck_cids)
            off_score, off_cid = max((score(off_gray, off_grad, cid), cid) for cid in off_cids)
            margin = off_score - in_score
            slots.append(dict(
                slot=slot,
                off_card_id=off_cid,
                off_score=round(off_score, 4),
                in_score=round(in_score, 4),
                margin=round(margin, 4),
                evidence=bool(off_score >= OFF_DECK_MIN_SCORE and margin >= OFF_DECK_MIN_MARGIN),
            ))
        return dict(available=True, slots=slots)

    def identify_next_card(self, rgb: np.ndarray, exclude_card_ids: set[int] | None = None) -> dict:
        """Identify the bottom-left 'Next:' queue card portrait among deck cards not in hand."""
        if not self.templates:
            return dict(card_id=None, best_card_id=None, score=0.0, margin=0.0, confident=False)
        cids = [cid for cid in self._sorted_cids if not exclude_card_ids or cid not in exclude_card_ids]
        if not cids:
            cids = self._sorted_cids
        crops = [_crop_gray_feature(rgb, NEXT_CARD_BOX, dx, dy) for dy in (-2, 0, 2) for dx in (-2, 0, 2)]
        c_mat = _norm_rows(np.asarray([c.ravel() for c in crops], dtype=np.float32))
        gc_mat = _norm_rows(np.asarray([_grad_feature(c) for c in crops], dtype=np.float32))
        scored = []
        for cid in cids:
            g_score = float((c_mat @ self._gray_mats[cid]).max())
            e_score = float((gc_mat @ self._grad_mats[cid]).max()) * 1.05
            scored.append((max(g_score, e_score), cid))
        scored.sort(reverse=True)
        best_score, best_cid = scored[0]
        second_score = scored[1][0] if len(scored) > 1 else 0.0
        margin = float(best_score - second_score)
        confident = best_score >= 0.72 and (len(scored) == 1 or margin >= 0.08)
        return dict(
            card_id=best_cid if confident else None,
            best_card_id=best_cid,
            score=round(float(best_score), 4),
            margin=round(margin, 4),
            confident=bool(confident),
        )

    def read(
        self,
        rgb: np.ndarray,
        *,
        read_towers: bool = True,
        read_ocr: bool = True,
        ocr_targets: tuple[str, ...] | None = None,
    ) -> dict:
        if not isinstance(rgb, np.ndarray) or rgb.shape != (LOGICAL_HEIGHT, LOGICAL_WIDTH, 3):
            raise ValueError('VisualHudReader expects a 1920x1080x3 RGB frame')
        started = time.perf_counter()

        elixir_bar = read_elixir_bar_rgb(rgb)
        hand = self.identify_hand(rgb)
        in_hand_ids = {h['card_id'] for h in hand if h.get('confident') and h.get('card_id') is not None}
        next_card = self.identify_next_card(rgb, exclude_card_ids=in_hand_ids if len(in_hand_ids) >= 2 else None)

        if self._async_ocr and read_ocr and self._enable_ocr:
            # Non-blocking background OCR: submit at most one frame per interval and return cached values in 0ms.
            self._submit_async_ocr(rgb)
            with self._ocr_lock:
                clock_text = self._cached_clock_text
                remaining_seconds = self._cached_remaining
                towers = dict(self._cached_towers) if read_towers else {}
                tower_passes = dict(self._cached_tower_pass) if read_towers else {}
            elixir_whole = None
            elixir_consistent = False
            elixir_value = elixir_bar
        else:
            want_clock = read_ocr and (ocr_targets is None or 'clock' in ocr_targets)
            clock_text = self._ocr_text(rgb, CLOCK_BOX, min_conf=0.88) if want_clock else None
            remaining_seconds = None
            if clock_text and re.fullmatch(r'[0-3]:[0-5][0-9]', clock_text):
                remaining_seconds = 60 * int(clock_text[0]) + int(clock_text[2:])

            want_elixir_txt = read_ocr and (ocr_targets is None or 'elixir' in ocr_targets)
            elixir_text_raw = self._ocr_text(rgb, ELIXIR_TEXT_BOX, min_conf=0.90) if want_elixir_txt else None
            elixir_whole = int(elixir_text_raw) if elixir_text_raw and elixir_text_raw.isdigit() and 0 <= int(elixir_text_raw) <= 10 else None
            elixir_consistent = (
                elixir_whole is not None and (elixir_whole - 0.45) <= elixir_bar <= (elixir_whole + 1.15)
            )
            elixir_value = elixir_bar if (elixir_consistent or elixir_whole is None) else float(elixir_whole)

            towers = {}
            tower_passes = {}
            if read_towers and read_ocr:
                self._ocr_pass += 1   # every inline read is a pass of its own
                for name, box in TOWER_HP_BOXES.items():
                    if ocr_targets is not None and name not in ocr_targets:
                        continue
                    txt = self._ocr_text(rgb, box, min_conf=0.88)
                    cleaned = re.sub(r'[ ,]', '', txt) if txt else ''
                    cap = 8500 if 'king' in name else 5500
                    towers[name] = int(cleaned) if cleaned.isdigit() and 0 < int(cleaned) <= cap else None
                    if towers[name] is not None:
                        tower_passes[name] = self._ocr_pass

        elixir_raw = int(round(max(0.0, min(10.0, elixir_value)) * 10000))

        return dict(
            clock_text=clock_text,
            remaining_seconds=remaining_seconds,
            elixir_bar=round(elixir_bar, 3),
            elixir_whole=elixir_whole,
            elixir_consistent=bool(elixir_consistent),
            elixir_raw=elixir_raw,
            hand=hand,
            hand_card_ids=[h['card_id'] for h in hand],
            hand_complete=all(h['confident'] for h in hand),
            next_card=next_card,
            towers=towers,
            tower_passes=tower_passes,
            tower_badges=read_tower_badges(rgb),
            ability_button=read_ability_button_metrics(rgb),
            read_ms=round((time.perf_counter() - started) * 1000, 2),
        )


def compare_with_snapshot(hud: dict, snapshot: dict, ladder_timeline: bool = True) -> dict:
    """Compare a VisualHudReader output against a parsed memory_policy snapshot.

    The true clock is worked out from the tick on the ladder's Default timeline (3:00, then 2:00 of overtime). Some
    friendly battles run another timeline (memory_policy.MatchClock): pass ``ladder_timeline=False`` for them and
    the clock is not compared (``clock_abs_error_s`` None). Past the ladder's end (tick 6000) it is never compared."""
    deck = snapshot['deck']
    truth_hand = [int(deck[i]['card_id']) for i in snapshot['hand_slots']]
    vis_hand = hud.get('hand_card_ids', [None] * 4)
    slot_matches = [bool(v == t) for v, t in zip(vis_hand, truth_hand)]
    truth_elixir = float(snapshot['elixir']) / 10000.0
    vis_elixir = float(hud['elixir_raw']) / 10000.0

    elapsed_s = float(snapshot['tick']) * 0.05
    overtime = elapsed_s >= 180.0
    truth_remaining = max(0.0, (300.0 if overtime else 180.0) - elapsed_s)
    vis_remaining = hud.get('remaining_seconds')
    clock_known = ladder_timeline and elapsed_s <= 300.0
    clock_err = abs(float(vis_remaining) - truth_remaining) if vis_remaining is not None and clock_known else None

    return dict(
        tick=int(snapshot['tick']),
        truth_hand=truth_hand,
        visual_hand=vis_hand,
        hand_slot_matches=sum(slot_matches),
        hand_exact_match=all(slot_matches),
        truth_elixir=round(truth_elixir, 3),
        visual_elixir=round(vis_elixir, 3),
        elixir_abs_error=round(abs(vis_elixir - truth_elixir), 3),
        clock_abs_error_s=round(clock_err, 2) if clock_err is not None else None,
        read_ms=hud.get('read_ms'),
    )


def main():
    parser = argparse.ArgumentParser(description='Run deck-aware visual HUD reader on saved 1080x1920 frames.')
    parser.add_argument('images', nargs='+', type=Path)
    parser.add_argument('--deck', dest='deck_id', default=None, help='Optional catalog deck id (e.g. deck-08)')
    parser.add_argument('--templates', type=Path, default=None, help='Optional template directory')
    parser.add_argument('--no-ocr', action='store_true', help='Skip OCR (fast hand + elixir bar only)')
    args = parser.parse_args()
    reader = VisualHudReader(deck_id=args.deck_id, template_dir=args.templates, enable_ocr=not args.no_ocr)
    for path in args.images:
        with Image.open(path) as im:
            rgb = np.asarray(im.convert('RGB'), dtype=np.uint8)
        print(path.name, json.dumps(reader.read(rgb), indent=2))


if __name__ == '__main__':
    main()
