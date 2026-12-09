"""Free play: before each match, keep this installation's free place or wait in the queue for one.

The server counts each free turn's match time. When the turn is used up, the next match boundary refuses
and the session stops with the server's message; a match already under way always finishes.
Paid and local installations skip all of this.
"""
import time
from .access_client import AccessClient, AccessError, clean_user_id, settings


# The regions whose admissions the server pauses only because their servers are busy (full or slow). Waiting there is
# one steady state for the player ("in the queue, <region> is busy"), whether or not admissions are paused this
# minute: at its cap a region's pause flips on and off as single players leave and join (2026-12-06, Europe).
# The main server's region (na) is paused only by the owner, so a pause there still reads as paused.
BUSY_REGIONS = {'fra': 'Europe', 'gru': 'South America', 'sin': 'Asia', 'syd': 'Australia', 'jnb': 'South Africa'}
STICKY_WAIT_SECONDS = 600.        # a busy pause keeps showing the last estimate for at most this long


def queue_view(error):
    """From a 'free_queue' refusal: the place in line, whether this region's admissions are paused, the region, and
    whether a pause is only busy servers (busy: a Fly region, unless the server says the pause is the owner's).
    Queue v2 servers send the waiter's view (state 'queued', queue_position, region, and a message only while its
    region is paused: the same rule as paused_message, which picks the note shown); older servers send no message, so
    they never read as paused."""
    view = (getattr(error, 'details', None) or {}).get('free_play')
    view = view if isinstance(view, dict) else {}
    position = view.get('queue_position')
    position = position if type(position) is int and 0 < position < 100000 else None
    paused = paused_message(view) is not None
    region = busy_region(view)
    return dict(position=position, paused=paused, region=region,
                busy=paused and region is not None and view.get('pause_reason') != 'owner')


def busy_region(view):
    """The view's region when it is one paused only for busy servers (fra, gru, sin), else None."""
    region = view.get('region') if isinstance(view, dict) else None
    return region if isinstance(region, str) and region in BUSY_REGIONS else None


def queue_stage(view):
    """The app's wait stage for a queue_view(): 'paused' only for a pause that is not busy servers (the owner's),
    else 'queue' (a busy region's pause is the same steady wait in line)."""
    return 'paused' if view.get('paused') and not view.get('busy') else 'queue'


def _estimate_seconds(view):
    seconds = view.get('est_wait_seconds') if isinstance(view, dict) else None
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds == seconds and 0 <= seconds < 1e7:
        return float(seconds)
    return None


class SteadyWait:
    """The estimate shown while waiting in a busy region. The server sends none while the region's admissions are
    paused; the last one it sent in the same region is reused then (counting down; shown as at least a minute, and
    dropped once it has run out or after STICKY_WAIT_SECONDS), so the wait does not flip between a number and
    "unknown" each time the pause flips."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.seconds = None
        self.at = None
        self.region = None

    def note(self, view, busy):
        """The view to word the note from: unchanged, or (busy, no estimate) with the remembered one."""
        seconds = _estimate_seconds(view)
        region = view.get('region') if isinstance(view, dict) else None
        now = self.clock()
        if region != self.region:
            self.seconds = self.at = None                # another region's line: its old estimate does not apply
            self.region = region
        if seconds is not None:
            self.seconds, self.at = seconds, now
            return view
        if not busy or self.seconds is None or now - self.at > STICKY_WAIT_SECONDS:
            return view
        left = self.seconds - (now - self.at)
        return view if left <= 0 else dict(view, est_wait_seconds=max(60., left))


def busy_note(view, region, user_id):
    """The one steady note for a wait in a busy region, paused or not."""
    position = view.get('queue_position')
    place = (f' You are number {position} in the queue.' if type(position) is int and 0 < position < 100000 else
             ' You keep your place in line.')
    return with_user_id(f'All free places in {BUSY_REGIONS[region]} are in use.{place}{wait_note(view)} LarryZero starts '
                        'by itself when a place opens. Keep RoyaleMind open.', user_id)


def _note_queue(on_queue, view):
    if on_queue is None:
        return
    try:
        on_queue(view)
    except Exception:
        pass                                  # status words only: never let them change the queue wait


def wait_for_turn(publish, stop_reason, client_factory=AccessClient, sleep=time.sleep, poll_seconds=10.,
                  rejoin=False, wait=True, refused=None, on_queue=None, clock=time.monotonic):
    """Returns None (not free play) or the server's free-play view once this installation holds a place.
    Raises ValueError with the message to show when it must stop (turn used up, free play off, stop pressed).
    rejoin: the user just pressed Start (a used-up turn may queue again). wait=False: refuse instead of queueing.
    on_queue: called with queue_view() (paused=True while a v2 answer says this region's free play is paused) before
    each queue message is published, so the app can say "waiting in the free queue" or "region paused" rather than
    "connecting". A busy server is not a queue wait: no call (the last queue state stays shown, the place is kept).
    A failing on_queue never changes the wait. In a busy region (queue_view busy, or a queued view of a Fly region)
    the note is one steady sentence (busy_note) whether or not admissions are paused this minute, and the estimate
    survives a pause (SteadyWait); elsewhere the message text is unchanged."""
    if settings() is None:
        return None
    steady = SteadyWait(clock)
    client = client_factory()
    try:
        try:
            if not client.credentials().get('free'):
                return None
        except AccessError:
            return None                       # no activation: the model check reports it as before
        while True:
            stop = stop_reason()
            if stop:
                raise ValueError(stop)
            try:
                view = client.free_turn(rejoin=rejoin, queue=wait).get('free_play') or {}
                if view.get('state') != 'paused':
                    return view
                # Queue v2: this region's free play is paused. Wait like the queue (never play), showing its message.
                paused = paused_message(view) or 'Free play is paused right now.'
                if not wait:
                    raise ValueError(refused or f'{paused} LarryZero did not play this battle.')
                _note_queue(on_queue, dict(position=None, paused=True))
                publish(with_user_id(f'{paused} LarryZero starts by itself when free play resumes. Keep RoyaleMind open.',
                                     _user_id(client, view)))
            except AccessError as error:
                view = error.details.get('free_play') if isinstance(error.details.get('free_play'), dict) else {}
                if error.code == 'rate_limited' and wait:
                    publish('The free-play server is busy. Asking again in a few seconds; keep RoyaleMind open.')
                elif error.code != 'free_queue':
                    raise ValueError(str(error)) from error
                elif not wait:
                    raise ValueError(refused or f'{error} LarryZero did not play this battle. Free play waits in the queue '
                                     'only for automatic matches; start one of those to keep your place.') from error
                else:
                    current = queue_view(error)
                    region = busy_region(view)
                    if region is not None and view.get('pause_reason') != 'owner':
                        shown = steady.note(view, current['busy'])
                        current = dict(current, wait_seconds=_estimate_seconds(shown))
                        note = busy_note(shown, region, _user_id(client, view))
                    else:
                        paused = paused_message(view)
                        note = with_user_id(f'{paused}{wait_note(view)} Keep RoyaleMind open.' if paused
                                            else f'{error}{wait_note(view)} LarryZero starts by itself when a place opens. '
                                            'Keep RoyaleMind open.', _user_id(client, view))
                    _note_queue(on_queue, current)
                    publish(note)
            waited = 0.
            while waited < poll_seconds and not stop_reason():
                sleep(.25)
                waited += .25
    finally:
        client.close()


def settle_turn(client_factory=AccessClient):
    """After a match: if the free turn is used up, give its place back now (not 10 minutes later).
    Returns the free-play state ('used' when the turn is over), or None. Never raises."""
    try:
        if settings() is None:
            return None
        client = client_factory()
        try:
            if client.credentials().get('free'):
                return (client.free_turn(settle=True).get('free_play') or {}).get('state')
        finally:
            client.close()
    except Exception:
        pass
    return None


TIME_UP = 'Your free time is used up. Press Start to join the free queue again.'
PLACE_LOST = ('Your free place went to the next player while the game sat idle. Nothing was pressed. Press Start to '
              'join the free queue again.')


class QueueWatch:
    """How long the free-queue waits before one match took (local numbers only: seconds and places in line).
    note() is called for each queue message; take() returns the summary since the last take(), or None when this
    installation never waited, and starts afresh."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self._reset()

    def _reset(self):
        self.started = None
        self.last = None
        self.paused_seconds = 0.
        self.first_position = None
        self.last_position = None
        self.paused = False
        self.notes = 0

    def note(self, view):
        now = self.clock()
        if self.started is None:
            self.started = now
        elif self.paused and self.last is not None:
            self.paused_seconds += now - self.last
        self.last = now
        self.notes += 1
        self.paused = bool(view.get('paused'))
        position = view.get('position')
        if position is not None:
            if self.first_position is None:
                self.first_position = position
            self.last_position = position

    def take(self):
        if self.started is None:
            return None
        now = self.clock()
        if self.paused and self.last is not None:
            self.paused_seconds += now - self.last
        summary = dict(queue_wait_seconds=round(max(0., now - self.started), 1),
                       queue_paused_seconds=round(self.paused_seconds, 1),
                       queue_first_position=self.first_position, queue_last_position=self.last_position,
                       queue_polls=self.notes)
        self._reset()
        return summary


def turn_note(view):
    """One line for the session status: how much of this free turn is left (and the user ID when the server gave one)."""
    if not view:
        return None
    if view.get('unlimited') is True:       # access tiers: earned access or a Supporter pass
        return with_user_id('Free play: no time limit.', clean_user_id(view.get('user_id')))
    minutes = max(1, int(round(view.get('remaining_seconds', 0) / 60)))
    return with_user_id(f'Free play: about {minutes} min of match time left in this turn.', clean_user_id(view.get('user_id')))


def paused_message(view):
    """Queue v2: the server's short message while this region's free play is paused, or None."""
    message = view.get('message') if isinstance(view, dict) else None
    if not isinstance(message, str):
        return None
    message = ' '.join(message.split())[:300]
    return message or None


def wait_note(view):
    """Access tiers: ' Estimated wait: about N min.' from the server's est_wait_seconds, ' Estimated wait: unknown.' when
    it sends null, and '' from older servers that send neither."""
    if not isinstance(view, dict) or 'est_wait_seconds' not in view:
        return ''
    seconds = view.get('est_wait_seconds')
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds >= 0:
        return f' Estimated wait: about {max(1, int(round(seconds / 60)))} min.'
    return ' Estimated wait: unknown.'


def with_user_id(note, user_id):
    """The note plus 'Your user ID: ...' when one is known (old servers give none: the note is unchanged)."""
    return f'{note} Your user ID: {user_id}.' if user_id else note


def _user_id(client, view):
    """The ID in this answer, else the one saved from an earlier answer. Never raises."""
    found = clean_user_id((view or {}).get('user_id'))
    if found:
        return found
    try:
        return clean_user_id(client.credentials().get('user_id'))
    except Exception:
        return None
