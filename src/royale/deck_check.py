"""
The deck in the game, read from its Decks page, before a model may play.

Works on any portrait screen: the page's four columns always span the width, so only the height of its two rows
differs between screens, and it is found from the cards themselves. The eight cards are then named one by one against
every card picture (each Evolution and Hero form is its own picture). Anything not read for sure is a refusal.
"""
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from royale.deck_catalog import signature, variant_key
from royale.training_deck import _templates

WIDTH = 480                                     # px the page is looked at in, as royale.training_deck
COLUMNS = (.128, .377, .624, .872)              # of the width
ROWS_APART = (150, 240)                         # px between the two rows
SURE, MARGIN = .85, .09                         # as royale.training_deck: a card's score, and its lead over the next
SEEN = .75                                      # enough to find the rows with; never enough to name a card


ROUGH = .3                                      # at half size: a picture this far behind the best is not looked at again


class NotReadable(ValueError):
    """The page could not be read (yet); it says nothing about which deck it is."""


def _half(picture):
    import cv2
    return cv2.resize(picture, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)


@lru_cache(maxsize=1)
def _small(bank):
    return {name: [_half(p) for p in pictures] for name, pictures in _templates(bank).items()}


def _best(crop, pictures):
    import cv2
    best = (0., None, None)
    for art in pictures:
        if art.shape[0] <= crop.shape[0] and art.shape[1] <= crop.shape[1]:
            _, score, _, at = cv2.minMaxLoc(cv2.matchTemplate(crop, art, cv2.TM_CCOEFF_NORMED))
            if score > best[0]:
                best = (float(score), at, art.shape)
    return best


def _rows(gray, small, expected):
    """The two rows' centres (px): where the deck's cards, in any form, are seen."""
    top, found = round(.08 * WIDTH), []
    region = _half(gray[top:round(1.35 * WIDTH)])
    for card in expected:
        base = variant_key(card).split("-")[0]
        score, at, shape = _best(region, [a for n, p in small.items() if n.split("-")[0] == base for a in p])
        if score < SEEN:
            continue
        x, y = 2 * at[0] + shape[1], top + 2 * at[1] + shape[0]
        if min(abs(x - c * WIDTH) for c in COLUMNS) < .05 * WIDTH:
            found.append(y)
    if len(found) < 4:
        return None
    found.sort()
    cut = max(range(1, len(found)), key=lambda i: found[i] - found[i - 1])
    upper, lower = found[:cut], found[cut:]
    if any(row[-1] - row[0] > 20 for row in (upper, lower)):
        return None
    rows = tuple(row[len(row) // 2] for row in (upper, lower))
    return rows if ROWS_APART[0] <= rows[1] - rows[0] <= ROWS_APART[1] else None


def read_deck(rgb, expected, bank):
    """The eight cards in slot order (form in the name: "knight-ev1"). Raises NotReadable."""
    import cv2
    h, w = rgb.shape[:2]
    if h <= w:
        raise NotReadable("the game's screen is not portrait")
    gray = cv2.cvtColor(cv2.resize(rgb, (WIDTH, round(h * WIDTH / w)), interpolation=cv2.INTER_AREA),
                        cv2.COLOR_RGB2GRAY)
    templates = _templates(bank)
    small = _small(bank)
    rows = _rows(gray, small, expected)
    if rows is None:
        raise NotReadable("the model's cards are not on the Decks page")

    def two_best(slot):
        y, x = rows[slot // 4], COLUMNS[slot % 4] * WIDTH
        crop = gray[max(0, round(y - 61)):round(y + 57), max(0, round(x - .106 * WIDTH)):round(x + .106 * WIDTH)]
        half = _half(crop)
        rough = {name: _best(half, pictures)[0] for name, pictures in small.items()}
        close = max(rough.values()) - ROUGH             # the pictures that may be the best or the next, at full size
        return sorted(((_best(crop, templates[name])[0], name) for name, score in rough.items() if score >= close
                       ), reverse=True)[:2] + [(0., None)]
    seen = []
    with ThreadPoolExecutor(8) as pool:                 # every card picture at every size
        for (score, name), (second, _), *_ in pool.map(two_best, range(8)):
            if score < SURE or score - second < MARGIN:
                raise NotReadable(f"deck slot {len(seen) + 1} could not be read for sure (best: {name}, {score:.2f})")
            seen.append(name)
    return tuple(seen)


def check(rgb, expected, bank):
    """The deck in the game is exactly `expected`, forms included -> its cards in slot order. Raises ValueError:
    NotReadable when it could not be read, a plain one naming the difference when it is another deck."""
    seen = read_deck(rgb, expected, bank)
    if signature(seen) != signature(expected):
        want = {variant_key(c) for c in expected}
        raise ValueError("missing in the game's deck: " + ", ".join(sorted(want - set(seen)))
                         + " · there instead: " + ", ".join(sorted(set(seen) - want)))
    return seen


def missing_cards(account, cards):
    """The model's cards this account does not own, from the official API; None when the API cannot say."""
    from royale import cr_api, deck_pick
    from royale.crbot_play import card_key
    try:
        have = deck_pick.owned(account)[0]
    except (OSError, ValueError, RuntimeError, cr_api.ApiError):
        return None
    if not have:
        return None
    have = {card_key(c) for c in have}
    return [c for c in cards if card_key(c) not in have]
