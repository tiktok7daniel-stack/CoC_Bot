"""Opponent play history kept consistent with later team evidence."""

# A troop misread as the opponent's shows its own badge within seconds of landing. A track shown ours much later
# was handed to another troop: recorded match, f8679, our Hog Rider landed where the opponent's Witch (#74, recorded at
# f6981) stood and took its track; its badge at f8920 withdrew the Witch play.
WITHDRAW_S = 3.0


class PlayAges:
    """When each recorded opponent play was first seen."""

    def __init__(self):
        self.recorded = {}   # track id -> time

    def update(self, tracker, now):
        for play in tracker.detected_card_plays:
            self.recorded.setdefault(play.track_id, now)

    def fresh(self, tracks, now):
        """The tracks whose play is young enough to be withdrawn on team evidence."""
        return {track for track in tracks if now - self.recorded.get(track, now) <= WITHDRAW_S}


def withdraw_plays(tracker, tracks):
    """Remove recorded opponent plays whose troop was shown to be ours, and refund their elixir.

    tracker: an opponent play tracker with detected_card_plays (track_id, card, cost, event_id),
    confirmed_seen_cards, tracks and elixir (CR-Bot's EnemyCardTracker has this shape).
    tracks: track ids known to be ours (PlayAges.fresh keeps only plays recorded recently). -> the plays removed.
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


# Cards whose troops the detector cannot tell apart, by detector unit name: (card, troops it spawns), fewest first.
# Public game data. A play is first recorded as the smallest card; a larger group born together upgrades it.
SHARED_UNITS = {"skeleton": (("skeletons", 3), ("skeleton-army", 15))}
BORN_WITH_S = (-0.5, 1.0)  # a troop born this long before/after the play's troop belongs to the same deploy
COUNT_S = 2.0              # the group is counted this long after the play's troop was born
NEAR_PX = 260              # in a 1080-wide frame
MARGIN = 2                 # counted troops above a card's spawn count before the next card is chosen


class SwarmCount:
    """Tell apart cards that spawn the same troop by how many of it are born together.

    Recorded Hog 2.6 match: three Skeleton Army deploys showed 11, 5 and 10 newborn skeletons at once (the detector
    misses part of a packed swarm), single-skeleton plays showed 1. Every one was recorded as Skeletons (1 elixir),
    so the opponent's elixir and card history were wrong. Knows no deck: only the public spawn counts above.
    """

    def __init__(self):
        self.born = {}      # track id -> (time, centre)
        self.counts = {}    # play track id -> most same-group newborns seen at once
        self.cards = {}     # play track id -> card decided

    def update(self, tracker, elapsed, units, width):
        """units: tracker units (track_id, name, enemy, box, coasted). -> [(track, old card, new card)] changed now."""
        scale = 1080 / width
        live = [unit for unit in units if unit.track_id is not None and unit.track_id >= 0 and not unit.coasted]
        for unit in live:
            self.born.setdefault(unit.track_id, (elapsed, ((unit.box[0] + unit.box[2]) / 2,
                                                           (unit.box[1] + unit.box[3]) / 2)))
        changed = []
        for play in tracker.detected_card_plays:
            unit = next((u for u in live if u.track_id == play.track_id), None)
            group = SHARED_UNITS.get(unit.name) if unit is not None else None
            if group is None or play.track_id not in self.born or play.card not in dict(group):
                continue
            t0, (x0, y0) = self.born[play.track_id]
            if elapsed - t0 > COUNT_S:
                continue
            count = sum(1 for other in live if other.name == unit.name and other.enemy == unit.enemy
                        and BORN_WITH_S[0] <= self.born[other.track_id][0] - t0 <= BORN_WITH_S[1]
                        and abs(self.born[other.track_id][1][0] - x0) * scale <= NEAR_PX
                        and abs(self.born[other.track_id][1][1] - y0) * scale <= NEAR_PX)
            self.counts[play.track_id] = max(self.counts.get(play.track_id, 0), count)
            card = group[0][0]
            for (small, spawned), (large, _) in zip(group, group[1:]):
                if self.counts[play.track_id] >= spawned + MARGIN:
                    card = large
            if dict(group)[card] > dict(group)[self.cards.get(play.track_id, play.card)]:
                old = play.card
                self.cards[play.track_id] = card
                hold_card(tracker, play.track_id, card)
                changed.append((play.track_id, old, card))
        return changed


def hold_card(tracker, track, card):
    """Relabel a recorded opponent play and keep it: the tracker re-derives each play's card from the troop's
    class votes every frame, which would turn it back."""
    held = getattr(tracker, "farmer_held_cards", None)
    if held is None:
        held = tracker.farmer_held_cards = {}
        derive = tracker._sync_detected_play_from_memory

        def sync(play, memory, **options):
            synced = derive(play, memory, **options)
            if synced and play.track_id in held:
                _relabel(play, held[play.track_id])
            return synced
        tracker._sync_detected_play_from_memory = sync
    held[track] = card
    for play in tracker.detected_card_plays:
        if play.track_id == track and play.card != card:
            old = play.cost
            _relabel(play, card)
            if play.cost > old:
                tracker.elixir.spend(play.cost - old)
            else:
                tracker.elixir.refund(old - play.cost)
    from cr_bot.features.global_features import card_to_id

    tracker.confirmed_seen_cards = {card_id for play in tracker.detected_card_plays
                                    if (card_id := card_to_id(play.card)) is not None}


def _relabel(play, card):
    from cr_bot.trackers.enemy_cards.tracker import CARD_METADATA

    play.card = card
    play.cost = CARD_METADATA[card]["elixir_cost"]
