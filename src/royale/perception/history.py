"""Opponent play history kept consistent with later team evidence."""


def withdraw_plays(tracker, tracks):
    """Remove recorded opponent plays whose troop was later shown to be ours, and refund their elixir.

    tracker: an opponent play tracker with detected_card_plays (track_id, card, cost, event_id),
    confirmed_seen_cards, tracks and elixir (CR-Bot's EnemyCardTracker has this shape).
    tracks: track ids now known to be ours. -> the plays removed.
    """
    removed = [play for play in tracker.detected_card_plays if play.track_id in tracks]
    if not removed:
        return []
    from cr_bot.features.global_features import card_to_id

    tracker.detected_card_plays = [play for play in tracker.detected_card_plays if play.track_id not in tracks]
    tracker.confirmed_seen_cards = {card for play in tracker.detected_card_plays
                                    if (card := card_to_id(play.card)) is not None}
    for play in removed:
        memory = tracker.tracks.get(play.track_id)
        if memory is not None:
            memory.counted_as_card = True       # never recorded again from this track
        tracker.projectiles.remove_event(play.event_id)
        tracker.elixir.refund(play.cost)
    return removed
