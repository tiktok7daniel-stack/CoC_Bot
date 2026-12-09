"""PII-free high-level / training-loss classification for match replays and history.

Stores only bounded numeric signals (verified Ultimate Champion medals, Grand Challenge
pre-match wins/losses, or global #rank), booleans, and fixed enum tokens. Never reads,
accepts, or stores player names, clans, account tags, or raw screenshots.
"""
from __future__ import annotations

HIGH_LEVEL_MEDALS = 2000  # Matches RoyaleMind's ranked_2000 high-medal bracket
ELITE_MEDALS = 2400       # High Ultimate Champion / near-top-1000 bracket
TOP100_RANK = 100
HIGH_LEVEL_RANK = 1000
MAX_OPPONENT_RANK = 10000
MAX_MEDALS = 20000
MAX_PLAY_AGAIN_CARRYOVER = 6
GC_HIGH_LEVEL_WINS = 8
MAX_GC_WINS = 12
MAX_GC_LOSSES = 3

ALLOWED_REASONS = frozenset({
    'top100_rank',
    'top1000_rank',
    'elite_uc_medals',
    'high_uc_medals',
    'elite_uc_medals_carryover',
    'high_uc_medals_carryover',
})
ALLOWED_LOSS_REASONS = frozenset({
    'ranked_medal_loss',
    'ranked_medal_loss_carryover',
    'gc_8plus_loss',
})
ALLOWED_TIERS = frozenset({'top100', 'elite', 'high'})
ALLOWED_LABELS = frozenset({
    'top100',
    'elite',
    'high_level',
    'gc_8plus_loss',
    'ranked_medal_loss',
    'standard',
})
ALLOWED_MEDAL_SOURCES = frozenset({'verified_lobby', 'play_again_carryover'})

HIGH_LEVEL_META_KEYS = frozenset({
    'opponent_rank',
    'top100',
    'high_level_opponent',
    'high_level_tier',
    'high_level_reasons',
    'high_level_loss',
    'high_level_loss_reasons',
    'replay_label',
    'pre_match_medals',
    'gc_wins',
    'gc_losses',
})


def _valid_int(value, low: int, high: int) -> int | None:
    if type(value) is not int:
        return None
    return value if low <= value <= high else None


def _derive_tier_and_label(
    *,
    rank: int | None,
    verified_medals: int | None,
    reasons: list[str],
    loss_reasons: list[str],
) -> tuple[bool, bool, bool, str | None, str]:
    top100 = rank is not None and rank <= TOP100_RANK
    flagged = bool(reasons)
    high_level_loss = bool(loss_reasons)
    if top100:
        return True, True, high_level_loss, 'top100', 'top100'
    if (
        (rank is not None and rank <= HIGH_LEVEL_RANK)
        or (verified_medals is not None and verified_medals >= ELITE_MEDALS)
        or 'elite_uc_medals_carryover' in reasons
    ):
        return False, True, high_level_loss, 'elite', 'elite'
    if flagged:
        return False, True, high_level_loss, 'high', 'high_level'
    if 'gc_8plus_loss' in loss_reasons:
        return False, False, True, None, 'gc_8plus_loss'
    if high_level_loss:
        return False, False, True, None, 'ranked_medal_loss'
    return False, False, False, None, 'standard'


def classify_match(
    *,
    mode: str | None = None,
    outcome: str | None = None,
    pre_match_medals: int | None = None,
    session_medals: int | None = None,
    medals_source: str | None = None,
    opponent_rank: int | None = None,
    gc_wins: int | None = None,
    gc_losses: int | None = None,
) -> dict:
    """Return a canonical, PII-free high-level & training-loss classification dict for one match."""
    is_ranked = mode == 'ranked'
    is_gc = mode == 'grand_challenge'
    is_loss = outcome == 'loss'

    rank = _valid_int(opponent_rank, 1, MAX_OPPONENT_RANK) if is_ranked else None
    verified = _valid_int(pre_match_medals, 0, MAX_MEDALS) if is_ranked else None
    carryover = (
        _valid_int(session_medals, 0, MAX_MEDALS)
        if is_ranked and verified is None and medals_source == 'play_again_carryover'
        else None
    )
    valid_gc_wins = _valid_int(gc_wins, 0, MAX_GC_WINS) if is_gc else None
    valid_gc_losses = _valid_int(gc_losses, 0, MAX_GC_LOSSES) if is_gc else None

    reasons: list[str] = []
    if rank is not None:
        if rank <= TOP100_RANK:
            reasons.append('top100_rank')
        elif rank <= HIGH_LEVEL_RANK:
            reasons.append('top1000_rank')

    if verified is not None:
        if verified >= ELITE_MEDALS:
            reasons.append('elite_uc_medals')
        elif verified >= HIGH_LEVEL_MEDALS:
            reasons.append('high_uc_medals')
    elif carryover is not None:
        if carryover >= ELITE_MEDALS:
            reasons.append('elite_uc_medals_carryover')
        elif carryover >= HIGH_LEVEL_MEDALS:
            reasons.append('high_uc_medals_carryover')

    loss_reasons: list[str] = []
    if is_loss:
        if is_ranked:
            if verified is not None:
                loss_reasons.append('ranked_medal_loss')
            elif carryover is not None:
                loss_reasons.append('ranked_medal_loss_carryover')
        elif is_gc and valid_gc_wins is not None and valid_gc_wins >= GC_HIGH_LEVEL_WINS:
            loss_reasons.append('gc_8plus_loss')

    top100, flagged, high_level_loss, tier, label = _derive_tier_and_label(
        rank=rank,
        verified_medals=verified,
        reasons=reasons,
        loss_reasons=loss_reasons,
    )
    return dict(
        high_level_opponent=flagged,
        high_level_loss=high_level_loss,
        top100=top100,
        opponent_rank=rank,
        high_level_tier=tier,
        high_level_reasons=reasons,
        high_level_loss_reasons=loss_reasons,
        replay_label=label,
        pre_match_medals=verified,
        gc_wins=valid_gc_wins,
        gc_losses=valid_gc_losses,
    )


def sanitize_high_level_meta(meta: dict) -> dict:
    """Validate and normalize high-level replay metadata fields (client and server).

    Rejects arbitrary text, enforces consistency between numeric signals, mode, outcome,
    and booleans/labels, and returns only canonical HIGH_LEVEL_META_KEYS entries.
    """
    if not isinstance(meta, dict):
        return {}
    mode = meta.get('mode')
    outcome = meta.get('outcome')
    is_ranked = mode == 'ranked'
    is_gc = mode == 'grand_challenge'
    is_loss = outcome == 'loss'

    rank = _valid_int(meta.get('opponent_rank'), 1, MAX_OPPONENT_RANK) if is_ranked else None
    verified = _valid_int(meta.get('pre_match_medals'), 0, MAX_MEDALS) if is_ranked else None
    gc_wins = _valid_int(meta.get('gc_wins'), 0, MAX_GC_WINS) if is_gc else None
    gc_losses = _valid_int(meta.get('gc_losses'), 0, MAX_GC_LOSSES) if is_gc else None

    raw_reasons = meta.get('high_level_reasons')
    carryover_reason: str | None = None
    if is_ranked and verified is None and isinstance(raw_reasons, list):
        valid_raw = {r for r in raw_reasons if isinstance(r, str) and r in ALLOWED_REASONS}
        if 'elite_uc_medals_carryover' in valid_raw:
            carryover_reason = 'elite_uc_medals_carryover'
        elif 'high_uc_medals_carryover' in valid_raw:
            carryover_reason = 'high_uc_medals_carryover'

    reasons: list[str] = []
    if rank is not None:
        if rank <= TOP100_RANK:
            reasons.append('top100_rank')
        elif rank <= HIGH_LEVEL_RANK:
            reasons.append('top1000_rank')
    if verified is not None:
        if verified >= ELITE_MEDALS:
            reasons.append('elite_uc_medals')
        elif verified >= HIGH_LEVEL_MEDALS:
            reasons.append('high_uc_medals')
    elif carryover_reason is not None:
        reasons.append(carryover_reason)

    raw_loss_reasons = meta.get('high_level_loss_reasons')
    valid_raw_loss = (
        {r for r in raw_loss_reasons if isinstance(r, str) and r in ALLOWED_LOSS_REASONS}
        if isinstance(raw_loss_reasons, list)
        else set()
    )
    loss_reasons: list[str] = []
    if is_loss:
        if is_ranked:
            if verified is not None:
                loss_reasons.append('ranked_medal_loss')
            elif carryover_reason is not None or 'ranked_medal_loss_carryover' in valid_raw_loss:
                loss_reasons.append('ranked_medal_loss_carryover')
        elif is_gc and gc_wins is not None and gc_wins >= GC_HIGH_LEVEL_WINS:
            loss_reasons.append('gc_8plus_loss')

    top100, flagged, high_level_loss, tier, label = _derive_tier_and_label(
        rank=rank,
        verified_medals=verified,
        reasons=reasons,
        loss_reasons=loss_reasons,
    )

    out: dict = dict(
        high_level_opponent=flagged,
        high_level_loss=high_level_loss,
        top100=top100,
        replay_label=label,
    )
    if rank is not None:
        out['opponent_rank'] = rank
    if verified is not None:
        out['pre_match_medals'] = verified
    if gc_wins is not None:
        out['gc_wins'] = gc_wins
    if gc_losses is not None:
        out['gc_losses'] = gc_losses
    if tier is not None:
        out['high_level_tier'] = tier
    if reasons:
        out['high_level_reasons'] = reasons
    if loss_reasons:
        out['high_level_loss_reasons'] = loss_reasons
    return out


def normalize_high_level_record(
    raw,
    *,
    mode: str | None = None,
    outcome: str | None = None,
    pre_match_medals: int | None = None,
    gc_wins: int | None = None,
    gc_losses: int | None = None,
) -> dict | None:
    """Normalize local Match History ``highLevel`` payload into camelCase UI form (or None)."""
    src = raw if isinstance(raw, dict) else {}
    # Accept either camelCase (from SQLite history) or snake_case (from result.json / replay.json).
    rank = src.get('opponentRank') if 'opponentRank' in src else src.get('opponent_rank')
    medals = pre_match_medals if pre_match_medals is not None else src.get('pre_match_medals')
    gc_w = gc_wins if gc_wins is not None else (src.get('gcWins') if 'gcWins' in src else src.get('gc_wins'))
    gc_l = gc_losses if gc_losses is not None else (src.get('gcLosses') if 'gcLosses' in src else src.get('gc_losses'))
    raw_reasons = src.get('reasons') if 'reasons' in src else src.get('high_level_reasons')
    raw_loss_reasons = src.get('lossReasons') if 'lossReasons' in src else src.get('high_level_loss_reasons')
    sanitized = sanitize_high_level_meta(dict(
        mode=mode,
        outcome=outcome,
        opponent_rank=rank,
        pre_match_medals=medals,
        gc_wins=gc_w,
        gc_losses=gc_l,
        high_level_reasons=raw_reasons,
        high_level_loss_reasons=raw_loss_reasons,
    ))
    if (
        not sanitized.get('high_level_opponent')
        and not sanitized.get('high_level_loss')
        and sanitized.get('opponent_rank') is None
    ):
        return None
    return dict(
        flagged=bool(sanitized['high_level_opponent']),
        trainingLoss=bool(sanitized['high_level_loss']),
        top100=bool(sanitized['top100']),
        opponentRank=sanitized.get('opponent_rank'),
        tier=sanitized.get('high_level_tier'),
        label=sanitized['replay_label'],
        reasons=list(sanitized.get('high_level_reasons') or ()),
        lossReasons=list(sanitized.get('high_level_loss_reasons') or ()),
    )
