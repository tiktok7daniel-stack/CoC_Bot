"""One classifier for the screens the game shows between matches, with a spend-safety guard. Sends no input.

Kinds (most important rule first):
  lobby_ready           the selected mode's lobby, ready to play (the caller's own lobby check decides)
  shop_or_spend_danger  a shop, a purchase / top-up / offer dialog, a price on a button, a card upgrade, or an entry
                        fee: NOTHING is ever tapped on it (no button, no neutral tap, no Back key)
  known_reward_claim    a reward that is opened or shown by a tap: a chest, a reward or card reveal (buttonless, on a
                        plain backdrop), or a free Collect / Claim word in a centred dialog with no number beside it
  known_dismiss         a badge / medal / level-up / mastery celebration, a Trophy Road or promotion screen (in every
                        mode), an event pop-up's red close X, a result OK, the challenge 'Collect now!' tooltip, or an
                        OK / Continue / Close word with no price, no confirmation choice and no second button
  unknown_overlay       anything else that is not the lobby

The pixel recognisers come from the modules that already tap these screens (celebration, lucky_chest, navigation,
between_matches, challenge_control). OCR words, when given, decide the spend guard first and add the word-based kinds.
Without OCR words nothing is ever classified as safe to tap by words.

Words are read in every supported game language (English, Spanish, French, German, Portuguese): each English pattern
below keeps its English words exactly and adds the other languages' words from live_client.game_strings. OCR text is
folded first (lower case, accents removed, 'ß' as 'ss'), so "Récupérer" and "Recuperer" read the same.

Every frame is a 1080x1920 capture (a path or a PIL image). Unreadable frames are unknown, never safe."""
from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata

import numpy as np
from PIL import Image

from . import game_strings as gs

LOBBY_READY = 'lobby_ready'
KNOWN_REWARD_CLAIM = 'known_reward_claim'
KNOWN_DISMISS = 'known_dismiss'
SPEND_DANGER = 'shop_or_spend_danger'
UNKNOWN_OVERLAY = 'unknown_overlay'
KINDS = (LOBBY_READY, KNOWN_REWARD_CLAIM, KNOWN_DISMISS, SPEND_DANGER, UNKNOWN_OVERLAY)

FRAME_SIZE = (1080, 1920)
CENTRE = (540, 960)
ROAD_OK_POINT = (540, 1845)

# ---- spend guard (words) ----
# Read anywhere below the player banner (names and clan names live above it) and above the tab bar.
SPEND_WORD_BOX = (0, 560, 1080, 1800)
SPEND_WORD_MIN_SCORE = .50          # a blocking check: faint reads count
# Words that only ever appear on a shop, an offer, a purchase or a top-up. Plain "gems" / "gold" are not here: reward
# reveals name them too. A price on a button is found by the price checks below instead.
STRONG_SPEND = re.compile(
    r'\b(buy|buying|purchase|purchased|shop|store|top ?up|refill|open now|offer|offers|deal|deals|bundle|subscribe|'
    r'subscription|pass|pass royale|royale pass|speed ?up|skip|unlock now|unlock|get more|not enough|insufficient|'
    r'special|sale|value|spend|pay now|payment|checkout)\b|[$€£¥₹]|\b(usd|eur|gbp)\b|' + gs.bounded(gs.SPEND_WORDS))
# Other currencies: any currency symbol (Unicode Sc: ₩ ₽ ₺ ₫ ...) above, plus money codes that are letters.
OTHER_MONEY = re.compile(r'\b(rp|r\$|krw|rub|idr|brl|inr|jpy|cny|try|mxn|cad|aud|php|thb|vnd|pln|sar|aed|zar)\s?\d|'
                         r'\d\s?(krw|rub|idr|brl|inr|jpy|cny|mxn|cad|aud|php|thb|vnd|pln|sar|aed|zar|zł|kr|tl)\b')
PRICE_TOKEN = re.compile(r'\d{1,4}[.,]\d{2}')        # 4.99 / 4,99 (a money price: gem and gold amounts have no cents)
UPGRADE_WORD = re.compile(r'upgrade!?|(?:' + gs.alternation(gs.UPGRADE_WORDS) + r')!?')   # "Upgrade Available!": a banner
ENTRY_WORD = re.compile(r'(join|restart|enter|re-?enter|rejoin|retry|confirm|play)!?|(?:'
                        + gs.alternation(gs.ENTRY_WORDS) + r')!?')
NUMBER_TOKEN = re.compile(r'[\d][\d ,.]*')
# ---- spend guard (price on a coloured button) ----
PRICE_BUTTON_BOX = (0, 300, 1080, 1800)              # below the resource bar (its balances and top-up '+' are not prices)
PRICE_BUTTON_PAD = (10, 22)                          # rows above and below the number, inside the button body
PRICE_BUTTON_FILL = .55

# ---- word-based dismiss / claim ----
WORD_MIN_SCORE = .85
WORD_BOX = (60, 600, 1020, 1780)                     # dialog buttons; never the tab bar, never the resource bar
DISMISS_WORD = re.compile(r'(ok|okay|ok!|continue|tap to continue|tap anywhere to continue|tap to close|close|got it|'
                          r'next|done|great!?|awesome!?|nice!?|cool!?)|(?:' + gs.alternation(gs.DISMISS_WORDS) + r')!?')
CLAIM_WORD = re.compile(r'(collect|claim)( ?now| rewards?)?!?|' + gs.CLAIM_PATTERN)
CLAIM_BOX = (150, 600, 930, 1650)                    # a centred dialog (challenge_control.POPUP_BOX)
BATTLE_SLOT = (330, 1380, 750, 1620)                 # the Battle / Join slot: left to the mode's own controller
# A confirmation or a choice: OK there may agree to something, so no word is pressed on such a frame.
CHOICE_WORD = re.compile(r'\b(cancel|no|yes|leave|quit|exit|delete|remove|decline|sell|accept|change|reset|sure|'
                         r'confirm|report|block|kick|logout|log out|disconnect)\b|' + gs.bounded(gs.CHOICE_WORDS))
# The game's own system screens (loading, connection, update, maintenance): never dismissed by a tap or a Back key
# (Back on these can close the game).
SYSTEM_WORD = re.compile(r'\b(loading|connecting|connection|reconnect|reconnecting|network|internet|offline|error|'
                         r'update|updating|download|downloading|maintenance|server|servers|supercell|retry|'
                         r'out of sync)\b|' + gs.bounded(gs.SYSTEM_WORDS))
NEAR_DX = 110
NEAR_DY = (-40, 150)

# ---- widened celebration / reveal (any single-hue backdrop + a reward word) ----
SAMPLE_SIZE = (135, 240)
SIDE_COLUMNS = ((0, 6), (129, 135))
SIDE_ROWS = (36, 204)
TOP_BAND = (4, 30)
SIDE_SAME_HUE = .80
TOP_SAME_HUE = .60
HUE_TOLERANCE = 18.
REWARD_WORD = re.compile(r'\b(common|rare|epic|legendary|champion|card|cards|level|lvl|gold|gems?|wild|chest|badge|'
                         r'badges|mastery|reward|rewards|unlocked|new|banner|emote|tower|troop|star|points|xp|medal|'
                         r'medals|league|arena|trophy|trophies|wins|challenge|complete|completed|tier|evolution|'
                         r'shards?)\b|^[x+]\d+$|' + gs.bounded(gs.REWARD_WORDS))

# ---- neutral tap ----
NEUTRAL_POINTS = ((540, 300), (60, 960))             # below the resource bar, top centre; the left margin mid-height
NEUTRAL_HALF = (110, 70)                             # half-size of the patch that must be empty around the point
NEUTRAL_BUTTON_MAX = .12                             # share of the patch that may look like a button colour


@dataclass(frozen=True)
class ScreenKind:
    kind: str
    sub_kind: str | None = None
    target: tuple | None = None        # (x, y) on the 1080x1920 frame, or None: nothing to press
    evidence: str = ''                 # a short category for logs (never OCR text)


def _rgb(frame):
    if isinstance(frame, Image.Image):
        image = frame.convert('RGB')
    else:
        from .image_match import open_image
        with open_image(frame) as opened:
            image = opened.convert('RGB')
    if image.size != FRAME_SIZE:
        return None
    return image


def _centre(box):
    return sum(p[0] for p in box) / 4, sum(p[1] for p in box) / 4


def _inside(x, y, box):
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _word(text):
    # Folded (game_strings.fold): lower case, accents removed, 'ß' as 'ss', apostrophes and Spanish opening marks
    # dropped, single spaces. English words read as before.
    return gs.fold(text)


def _mastery(word):
    return any(stem in word for stem in gs.MASTERY_STEMS)


def _items(tokens):
    out = []
    for token in tokens or []:
        try:
            box, text, score = token
            x, y = _centre(box)
            xs = [p[0] for p in box]; ys = [p[1] for p in box]
            out.append(dict(x=x, y=y, w=_word(text), s=float(score),
                            box=(min(xs), min(ys), max(xs), max(ys))))
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _is_number(word):
    clean = re.sub(r'[ ,.]', '', word).lstrip('x+')
    return bool(clean) and clean.isdigit()


def _button_colour(pixels):
    """Green (Join / buy), yellow-orange (paid Battle / gold buttons) or red button bodies."""
    r, g, b = (pixels[..., i].astype(np.int16) for i in range(3))
    green = (g > r + 30) & (g > b + 30) & (g > 110)
    yellow = (r > 170) & (g > 120) & (b < 90) & (r - b > 110)
    red = (r > 150) & (r > g + 70) & (r > b + 70)
    return green | yellow | red


def _price_button(image, items):
    """A bare number (no 'x', '+' or '/') sitting inside a coloured button body: a gem or gold price."""
    if image is None:
        return False
    pixels = np.asarray(image)
    pad_x, pad_y = PRICE_BUTTON_PAD
    for item in items:
        if item['s'] < SPEND_WORD_MIN_SCORE or '/' in item['w'] or not _inside(item['x'], item['y'], PRICE_BUTTON_BOX):
            continue
        word = item['w'].strip()
        if not word or word[0] in 'x+' or not re.fullmatch(r'\d[\d ,.]*', word):
            continue
        x0, y0, x1, y1 = (int(round(v)) for v in item['box'])
        x0 = max(0, x0 - pad_x); x1 = min(FRAME_SIZE[0], x1 + pad_x)
        above = pixels[max(0, y0 - pad_y):max(0, y0 - 4), x0:x1]
        below = pixels[min(FRAME_SIZE[1], y1 + 4):min(FRAME_SIZE[1], y1 + pad_y), x0:x1]
        if above.size == 0 or below.size == 0:
            continue
        if _button_colour(above).mean() >= PRICE_BUTTON_FILL and _button_colour(below).mean() >= PRICE_BUTTON_FILL:
            return True
    return False


def spend_reason(tokens, image=None, entry_allowed=False):
    """The reason this frame must not be touched ('spend_word', 'price', 'upgrade', 'entry_fee', 'price_button'), or
    None. tokens: RapidOCR (box, text, score) triples for the whole frame; image: the frame (for the price-button
    check). entry_allowed: the caller is the challenge's own verified run end with the re-entry permission (its
    controller presses the fee itself; the ladder never does)."""
    items = _items(tokens)
    numbers = [i for i in items if _is_number(i['w']) and i['s'] >= SPEND_WORD_MIN_SCORE]
    for item in items:
        if item['s'] < SPEND_WORD_MIN_SCORE or not _inside(item['x'], item['y'], SPEND_WORD_BOX):
            continue
        word = item['w']
        if STRONG_SPEND.search(word) or OTHER_MONEY.search(word) or any(unicodedata.category(c) == 'Sc' for c in word):
            return 'spend_word'
        if PRICE_TOKEN.fullmatch(re.sub(r'[^\d.,]', '', word) or '-') and re.search(r'[.,]\d{2}$', word.strip()):
            return 'price'
        if UPGRADE_WORD.fullmatch(word):
            banner = any(any(stem in other['w'] for stem in gs.AVAILABLE_STEMS) and abs(other['y'] - item['y']) < 40
                         for other in items)
            if not banner:
                return 'upgrade'
        if ENTRY_WORD.fullmatch(word) and not entry_allowed:
            near = [n for n in numbers if abs(n['x'] - item['x']) < NEAR_DX and NEAR_DY[0] < n['y'] - item['y'] < NEAR_DY[1]]
            if near:
                return 'entry_fee'
    if _price_button(image, items):
        return 'price_button'
    return None


def _hues(pixels):
    """Hue in degrees and a mask of coloured (saturated, not dark) pixels."""
    rgb = pixels.astype(np.float32) / 255.
    mx = rgb.max(axis=-1); mn = rgb.min(axis=-1); delta = mx - mn
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    safe = np.where(delta == 0, 1, delta)
    hue = np.where(mx == r, ((g - b) / safe) % 6, np.where(mx == g, (b - r) / safe + 2, (r - g) / safe + 4)) * 60.
    sat = np.where(mx == 0, 0, delta / np.where(mx == 0, 1, mx))
    return hue, (sat >= .35) & (mx >= .20)


def _hue_share(hue, coloured, centre):
    diff = np.abs(((hue - centre) + 180.) % 360. - 180.)
    return float((coloured & (diff <= HUE_TOLERANCE)).mean())


def uniform_backdrop(image):
    """True when both side strips and the top band are one coloured backdrop (any hue): a full-screen celebration or
    reveal, not a lobby, battle, result or menu (they have menus, buttons, arenas or banners at the edges)."""
    if image is None:
        return False
    pixels = np.asarray(image.resize(SAMPLE_SIZE, Image.Resampling.BILINEAR))
    top, bottom = SIDE_ROWS
    strips = [pixels[top:bottom, a:b] for a, b in SIDE_COLUMNS]
    centres = []
    for strip in strips:
        hue, coloured = _hues(strip)
        if coloured.mean() < SIDE_SAME_HUE:
            return False
        centre = float(np.median(hue[coloured]))
        if _hue_share(hue, coloured, centre) < SIDE_SAME_HUE:
            return False
        centres.append(centre)
    if abs(((centres[0] - centres[1]) + 180.) % 360. - 180.) > HUE_TOLERANCE:
        return False
    hue, coloured = _hues(pixels[TOP_BAND[0]:TOP_BAND[1]])
    return _hue_share(hue, coloured, centres[0]) >= TOP_SAME_HUE


def neutral_point(image, tokens):
    """A point to tap that holds nothing (no word, no button colour), or None when no candidate is clear."""
    if image is None:
        return None
    pixels = np.asarray(image)
    items = _items(tokens)
    hx, hy = NEUTRAL_HALF
    for x, y in NEUTRAL_POINTS:
        box = (x - hx, y - hy, x + hx, y + hy)
        if any(not (i['box'][2] < box[0] or i['box'][0] > box[2] or i['box'][3] < box[1] or i['box'][1] > box[3])
               for i in items):
            continue
        patch = pixels[max(0, box[1]):box[3], max(0, box[0]):box[2]]
        if patch.size == 0 or _button_colour(patch).mean() > NEUTRAL_BUTTON_MAX:
            continue
        return (x, y)
    return None


def _word_target(items):
    """('claim'|'dismiss', (x, y)) for the one free Collect/Claim or OK/Continue word, else None."""
    if any(CHOICE_WORD.search(i['w']) and i['s'] >= SPEND_WORD_MIN_SCORE for i in items):
        return None
    numbers = [i for i in items if re.search(r'\d', i['w'])]
    found = []
    for item in items:
        if item['s'] < WORD_MIN_SCORE or not _inside(item['x'], item['y'], WORD_BOX) or _inside(item['x'], item['y'], BATTLE_SLOT):
            continue
        near = [n for n in numbers if n is not item and abs(n['x'] - item['x']) < NEAR_DX
                and NEAR_DY[0] < n['y'] - item['y'] < NEAR_DY[1]]
        if near:
            continue
        if CLAIM_WORD.fullmatch(item['w']) and _inside(item['x'], item['y'], CLAIM_BOX):
            found.append(('claim', (round(item['x']), round(item['y']))))
        elif DISMISS_WORD.fullmatch(item['w']):
            found.append(('dismiss', (round(item['x']), round(item['y']))))
    return found[0] if len(found) == 1 else None


# The game's loading screen: a full-width progress bar along the bottom (bright blue fill from the left, near-black
# rest) under a tip line. Never a pop-up to tap.
LOADING_BAR_ROWS = (1866, 1904)
LOADING_PERCENT = re.compile(r'^\d{1,3}\s?%$')


def loading_screen(image):
    """True when the bottom rows show the loading progress bar (blue fill from the left edge, dark remainder)."""
    if image is None or image.size != FRAME_SIZE:
        return False
    rows = np.asarray(image.convert('RGB').crop((0, LOADING_BAR_ROWS[0], 1080, LOADING_BAR_ROWS[1]))).astype(np.int16)
    r, g, b = rows[..., 0], rows[..., 1], rows[..., 2]
    blue = ((b >= 170) & (b - r >= 70) & (g >= 90)).mean(axis=0) >= .6
    dark = (rows.max(axis=2) <= 45).mean(axis=0) >= .6
    # Ignore the percentage digits drawn over the bar's middle.
    cols = np.ones(1080, dtype=bool); cols[420:660] = False
    if float((blue | dark)[cols].mean()) < .85:
        return False
    # The fill starts at the left edge (a thin border allowed) and is one run.
    if not blue.any():
        return False
    start = int(np.argmax(blue))
    if start > 24:
        return False
    after = (blue | ~cols)[start:]     # the digits' columns may sit inside the fill
    filled = start + (int(np.argmin(after)) if not after.all() else len(after))
    if filled - start < 30:
        return False
    # The fill is one run from the left edge; everything after it (outside the digits) is dark.
    rest = np.arange(1080) >= filled + 40
    return bool(dark[rest & cols].mean() >= .9) if (rest & cols).any() else True


def challenge_tooltip(image):
    """A white card over the challenge badge area on one of the game's main screens (its resource bar at full
    brightness along the top), not a loading screen and not a battle. The card alone (any white shape in the badge
    area) is not enough: the loading screen's art matched it. This does not prove the challenge page itself (another
    main tab's reward bubble can pass); its only press is the empty background left of the Event box, and the
    recovery ladder never presses on a main screen."""
    try:
        from .challenge_control import reward_tooltip_covering_badge
        from .overlay_recovery import resource_bar_bright
        from .attachment_watch import battle_hud_rgb
        if not (reward_tooltip_covering_badge(image) and resource_bar_bright(image)) or loading_screen(image):
            return False
        return not battle_hud_rgb(np.asarray(image.convert('RGB')))
    except Exception:
        return False


def classify(frame, mode, *, lobby=None, tokens=None, nav=None, entry_allowed=False):
    """ScreenKind for one frame. lobby: callable(frame) -> bool, the caller's own lobby check (a raised error counts as
    False). tokens: OCR triples or None (no word-based kinds then, and no spend guard by words: callers that may tap
    on a classification pass them). nav: an object with _event_popup(frame) and _result_ok(frame), both optional."""
    try:
        image = _rgb(frame)
    except (OSError, ValueError, TypeError):
        image = None
    if image is None:
        return ScreenKind(UNKNOWN_OVERLAY, 'unreadable')
    if lobby is not None:
        try:
            if lobby(frame):
                return ScreenKind(LOBBY_READY, 'lobby')
        except (OSError, ValueError, TypeError):
            pass
    # The game's loading screen first, even before the shop words: its tip line ("deals damage", "Pass", "spend your
    # Elixir") sits inside the spend-word box. A system screen is only ever waited on (no press, no shop stop).
    if loading_screen(image):
        return ScreenKind(UNKNOWN_OVERLAY, 'system', None, 'loading_bar')
    if tokens is not None:
        reason = spend_reason(tokens, image, entry_allowed=entry_allowed)
        if reason:
            return ScreenKind(SPEND_DANGER, reason, None, reason)
    # The game's system screens (loading, connecting, update) before any pixel kind: their art can look like a reward
    # card or a celebration, and they are only ever waited on.
    if tokens is not None:
        early = _items(tokens)
        if any((SYSTEM_WORD.search(i['w']) or LOADING_PERCENT.match(i['w'])) for i in early if i['s'] >= .6):
            return ScreenKind(UNKNOWN_OVERLAY, 'system', None, 'system_word')
    from .celebration import TAP_POINT, celebration_scene, reward_reveal_scene
    from .lucky_chest import lucky_chest_scene
    if celebration_scene(image):
        return ScreenKind(KNOWN_DISMISS, 'celebration', (int(TAP_POINT[0]), int(TAP_POINT[1])), 'celebration')
    if reward_reveal_scene(image):
        return ScreenKind(KNOWN_REWARD_CLAIM, 'reveal', CENTRE, 'reveal')
    path = frame if not isinstance(frame, Image.Image) else None
    if path is not None:
        try:
            scene = lucky_chest_scene(path)
        except Exception:
            scene = None
        if scene == 'chest':
            return ScreenKind(KNOWN_REWARD_CLAIM, 'chest', CENTRE, 'chest')
        if scene == 'reward':
            return ScreenKind(KNOWN_REWARD_CLAIM, 'reveal', CENTRE, 'chest_reveal')
        try:
            from .navigation import ranked_promotion, trophy_road
            if trophy_road(path) or ranked_promotion(path):
                return ScreenKind(KNOWN_DISMISS, 'road', ROAD_OK_POINT, 'road')
        except Exception:
            pass
        if nav is not None:
            try:
                popup = nav._event_popup(path)
            except Exception:
                popup = None
            if popup is not None:
                return ScreenKind(KNOWN_DISMISS, 'event', (int(popup[0]), int(popup[1])), 'event_x')
            try:
                ok = nav._result_ok(path)
            except Exception:
                ok = None
            if ok is not None:
                return ScreenKind(KNOWN_DISMISS, 'result', (int(ok[0]), int(ok[1])), 'result_ok')
    if mode in ('classic_challenge', 'grand_challenge'):
        try:
            from .challenge_control import tooltip_dismiss_point
            if challenge_tooltip(image):
                point = tooltip_dismiss_point(image)
                if point is not None:
                    return ScreenKind(KNOWN_DISMISS, 'tooltip', (int(point[0]), int(point[1])), 'tooltip')
        except Exception:
            pass
    if tokens is not None:
        items = _items(tokens)
        if any(SYSTEM_WORD.search(i['w']) for i in items if i['s'] >= .6):
            return ScreenKind(UNKNOWN_OVERLAY, 'system', None, 'system_word')
        found = _word_target(items)
        if found is not None:
            what, point = found
            if what == 'claim':
                return ScreenKind(KNOWN_REWARD_CLAIM, 'collect_word', point, 'claim_word')
            return ScreenKind(KNOWN_DISMISS, 'ok_word', point, 'dismiss_word')
        if uniform_backdrop(image) and any(REWARD_WORD.search(i['w']) for i in items if i['s'] >= .6):
            point = neutral_point(image, tokens) or CENTRE
            sub = 'mastery' if any(_mastery(i['w']) for i in items) else 'celebration_like'
            return ScreenKind(KNOWN_DISMISS, sub, point, 'backdrop_and_reward_word')
        if any(_mastery(i['w']) for i in items if i['s'] >= .6):
            return ScreenKind(UNKNOWN_OVERLAY, 'mastery', None, 'mastery_word')
    return ScreenKind(UNKNOWN_OVERLAY, 'unknown')
