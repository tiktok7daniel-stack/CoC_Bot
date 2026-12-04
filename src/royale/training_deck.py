"""Verify the eight visible cards on the active portrait Decks page."""
from functools import lru_cache
from pathlib import Path

from royale.deck_catalog import signature, variant_key


@lru_cache(maxsize=2)
def _templates(bank):
    import cv2
    import numpy as np
    from royale.vision.constants import IMAGES_DIR

    groups = {}

    def add(name, img, bounds):
        h, w = img.shape[:2]
        x0, y0, x1, y1 = bounds
        crop = img[round(h*y0):round(h*y1), round(w*x0):round(w*x1)]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        group = groups.setdefault(variant_key(name), [])
        for width in range(50, 81, 5):
            group.append(cv2.resize(gray, (width, round(width * gray.shape[0] / gray.shape[1]))))

    for path in sorted((Path(IMAGES_DIR) / "cards").glob("*.jpg")):
        img = cv2.imread(str(path))
        if img is not None:
            add(path.stem.removesuffix("_user"), img, (.15, .15, .85, .66))
    with np.load(bank, allow_pickle=False) as data:
        for name, img in zip(data["labels"], data["images"], strict=True):
            if name != "empty":
                add(str(name), img, (.12, .08, .89, .64))
    return groups


def verify_training_deck(frame, expected, bank):
    """Require eight strong unique matches, retaining Evolution/Hero variant names."""
    import cv2

    h, w = frame.shape[:2]
    if not .44 <= w / h <= .47:
        raise ValueError("Training deck verification requires the supported portrait layout")
    gray = cv2.cvtColor(cv2.resize(frame, (480, 1061), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
    templates = _templates(bank)
    seen = []
    for y in (.243, .427):
        for x in (.128, .377, .624, .872):
            crop = gray[round((y-.058)*1061):round((y+.054)*1061), round((x-.106)*480):round((x+.106)*480)]
            scores = []
            for name, pictures in templates.items():
                score = max((float(cv2.matchTemplate(crop, art, cv2.TM_CCOEFF_NORMED).max()) for art in pictures
                             if art.shape[0] <= crop.shape[0] and art.shape[1] <= crop.shape[1]), default=0.)
                scores.append((score, name))
            (score, name), (runner_up, _) = sorted(scores, reverse=True)[:2]
            if score < .85 or score - runner_up < .09:
                raise ValueError(f"Deck slot {len(seen) + 1} could not be verified (best: {name}, {score:.2f})")
            seen.append(name)
    if len(set(seen)) != 8 or signature(seen) != signature(expected):
        raise ValueError("The active card art differs from the selected deck: " + ", ".join(seen))
    return tuple(seen)
