"""One-match experimental LarryZero controller for the dedicated official MuMu.

Default is observe/shadow only. Assistance requires a separate user confirmation
for one manually started friendly battle. No menu inputs are sent. STOP aborts.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import inspect
import json
from pathlib import Path
import queue
import random
import threading
import time
import subprocess
import numpy as np
from PIL import Image
from . import fine_clock
from .device import PACKAGE
from .memory_state import Reader,ObserverTimeout,SLOW_EVIDENCE_S
from .device import CommandAborted
from .mumu_memory import mumu_host_ram
from .memory_policy import Encoder,IncompleteTowerBaseline,MatchClock,parse_snapshot
from .schema_tables import BASE_SCHEMA
from .monk import unsafe_tiles
from .tower_spells import COMPATIBLE_CONTENT_SHAS, TowerSpells
from .log_depth import LogDepth
from .policy_client import load_policy
from .policy_preload import PolicyPreload,discard_init_policy,host_ram_route
from .opening_probe import correlation,roi
from .hand_check import identify,preload_async as preload_hand_templates
from .memory_policy import CARDS,ARENA_TOWERS
from .attachment_watch import AttachmentWatch,battle_hud,battle_hud_rgb,ATTEMPT_SECONDS,ATTACH_ATTEMPT_SECONDS,ARENA_GRACE_SECONDS,POST_DISCOVERY_READ_SECONDS,SLOW_ARENA_GRACE_SECONDS
from .queue_tips import QueueTips,enabled as queue_tips_enabled,find_tip_panel
from . import live_replay
from .high_level import classify_match
from .match_result import tower_outcome
from .session_limits import is_terminal_battle_error
from .mouse_input import MuMuIpcDriver, input_priority


PENDING_TIMEOUT_TICKS = 40  # live acknowledgement bound, separate from the model's 20-tick schema
# A hero ability press stays in flight in the game for about 23 ticks (the command delay) before it fires or fails.
# Until then the game keeps its cost aside, so a card sent sooner can be refused with "not enough elixir" even
# though the elixir we read covers it (feedback 2026-12-06: the hero died 17 ticks after the press, the 2-elixir
# card sent next with 3.7 elixir was refused). An unpaid press on a dead carrier is held this long before cards resume.
ABILITY_IN_FLIGHT_TICKS = PENDING_TIMEOUT_TICKS  # the same bound as a card's game confirmation
ABILITY_IN_FLIGHT_SECONDS = ABILITY_IN_FLIGHT_TICKS/20
# Fast-tap fallback (2026-12-05): on some devices 24-42% of adb tap-select/tap-place plays never confirm, while a
# healthy device misses up to ~10%. When FAST_TAP_FALLBACK_AFTER of the last FAST_TAP_WINDOW counted adb tap plays
# went unconfirmed (a full window is needed), the session places cards with one synchronous adb drag (input swipe).
# No rule can tell 10% from 25% within a battle and also never fire on a 10% device over hours of play, so a switch
# is not final: after RETRY_TAPS_AFTER drags (about a battle) taps are tried again with a fresh window. If they fail
# again within RETRY_FAILED_WITHIN tap plays the next wait doubles (up to RETRY_TAPS_MAX); otherwise it starts over.
# A healthy device that switched by chance is back on taps after about a battle; a broken one loses a few plays per
# retry, ever more rarely. Simulated in test_fast_tap_fallback.SwitchRuleSimulationTests (numbers there).
# Since G-684 (below) this retry no longer runs on MuMu, which in practice is every adb session: there a switch is
# final unless drags fail too (STAY_ON_DRAG_EMULATORS). The retry applies only when no emulator profile was read.
# A play shown later to have landed (placement_confirmed_late, with no other play sent meanwhile) is taken back out
# of the count: it was slow, not lost. Plays the game itself refuses cannot be told apart from lost inputs here (the
# observer has no rejection signal; the game relocates placements onto blocked tiles, so those confirm).
# Drags are judged by the same rule, plus a quick trial: DRAG_TRIAL_REVERT_AFTER misses among the session's first
# DRAG_TRIAL drags (drags no better than the taps that caused the switch), or the switch rule met by drags, send the
# session back to taps for good.
FAST_TAP_WINDOW = 20
FAST_TAP_FALLBACK_AFTER = 8
DRAG_TRIAL = 6
DRAG_TRIAL_REVERT_AFTER = 3
RETRY_TAPS_AFTER = 30
RETRY_TAPS_MAX = 480
RETRY_FAILED_WITHIN = 200
# Retry thrash (G-646, 2026-12-05; 5,664 replays of v0.5.199-0.5.205): every one of the 12 sessions that fell back to
# drags was MuMu on macOS (80% of that group; in that data no Windows MuMu or PC session did). Inside them taps went unconfirmed
# 27.3% of the time (358 of 1,313) and drags 3.5% (48 of 1,362), yet `fast_tap_retry` handed 10 sessions back to taps
# 19 times, each a new 20-50% miss burst (up to 4 switches in one session). On these emulators a session that has
# switched stays on drags; drags are still judged by the trial and the switch rule, and if they fail the session
# goes back to taps for good as before. v0.5.207 did this for MuMu (macOS) only; other emulators kept the retry.
# Windows MuMu too (G-684, 2026-12-05; 6,836 replays of v0.5.199-0.5.221): 9 Windows MuMu adb sessions fell back as
# well, and none of the 43 fallback sessions on either platform ever had drags revert. On v0.5.207+ the macOS rule held
# MuMu (macOS) at 3.7% unconfirmed over 1,907 drags with no retry, while Windows MuMu still retried at 30/60/120 drags:
# one 14-game v0.5.216 session went from 3.6% unconfirmed on drags (9 of 252) to 44.3% on the retried taps (27 of 61).
# Only sessions with no emulator profile keep the retry now (the Official PC game uses the mouse, never this path).
# Trade-off: a healthy MuMu device (10% taps lost) that switches by chance stays on drags (synchronous, slower
# gestures); simulated it plays ~11% of 3000 plays by drag instead of 0.3% (SwitchRuleSimulationTests).
STAY_ON_DRAG_EMULATORS = frozenset({'MuMu (macOS)','MuMu'})
# Held taps (support ticket, 2026-12-06 UTC): `input tap` sends down and up in the same instant. In 146 MuMu (macOS)
# adb replays of 2026-12-05, 17.4% of two-tap plays went unconfirmed (115 of 662) at any pace (17.0% with 2 s+ since
# the previous play), which fits about 9% of single taps lost independently, while 200 ms drags missed 2.9%
# (103 of 3,530). Hypothesis (not yet measured on held taps): the game misses a press that starts and ends between
# two of its frames. So on these emulators every adb tap is a short held press with no movement, long enough to span
# a few frames. The fast-tap fallback still judges these taps and switches to drags if they keep failing; check the
# first sessions' unconfirmed rate (the fast_io event logs press_ms).
HELD_TAP_EMULATORS = frozenset({'MuMu (macOS)'})
HELD_TAP_MS = 80
# Touch-stream taps (2026-12-08): each `input tap`/`input swipe` starts a new app_process on Android (on MuMu macOS
# arm64-v8a the 80 ms held swipe plus that start cost ~150-245 ms over a two/three-tap play). When the bundled touch
# helper (touch_stream.TouchStream) is running, an adb tap is DOWN, a 34 ms hold, UP on that one live process: the
# press spans at least two 60 fps frame boundaries, so the game sees it as held across a whole frame. Any helper
# failure closes it for the battle and that same tap, and every later one, goes through FastIO / `input` as before.
# The fast-tap fallback judges these taps exactly like the old ones (they are adb tap plays).
TOUCH_TAP_HOLD_MS = 34
# Between two taps of one play (other card, card, arena) on a channel that has no travel time of its own, wait one
# 60 fps frame so Clash Royale renders the selection before the next tap.
TAP_FRAME_GAP_S = (0.016, 0.020)
# MuMu cursor-free (IPC) plays (2026-12-08): a drag-place took 113 ms p50 against 65 ms for two IPC taps and 30 ms
# for a held-preview release. Normal plays now use two taps most of the time (drag only with this probability; a
# preselected or uncertain selection still drags, which is right whatever card is selected). The drag itself keeps
# its 70-105 ms travel (mouse_input: shorter drags lost 2 of 45 in a live check). If IPC taps go unconfirmed in a
# session (IPC_TAP_REVERT_AFTER of the last IPC_TAP_WINDOW two-tap plays), the session returns to the old drag mix.
IPC_TAP_DRAG_PROB = 0.20
IPC_TAP_WINDOW = 20
IPC_TAP_REVERT_AFTER = 3
# Reactive decisions (2026-12-08): the loop asks the model at most every 2 ticks (100 ms). When the board changed in
# a way that matters since the last decision (a new enemy unit or projectile, an enemy unit crossing into our half,
# any tower's hp, or our elixir reaching the cheapest card in hand) it asks after 1 tick instead. Quiet ticks keep 2.
REACTIVE_RIVER_Y = 15000      # raw y seen from our side: below this an enemy unit is on our half (as urgent_threat)
# Pipelined fresh read (2026-12-08): while a decision that may PLAY is in flight, a background thread reads the game
# (raw reader commands only; parsing, events and every check stay on the loop's thread). After the decision, the
# read in flight is waited for, or the last one is used if it finished at most FRESH_PREFETCH_MAX_AGE_MS ago;
# otherwise the usual synchronous read runs. Reads are serialized by a lock: two never run at once.
FRESH_PREFETCH_MAX_AGE_MS = 40
FRESH_PREFETCH_WAIT_S = 0.25
SESSION_STORE_IDLE_S = 1800  # per-device session record kept between battles without a shared session device
DRAIN_TIMEOUT_S = 1.5
ADB_TAP_METHODS = frozenset({'tap-select/tap-place','preselected/tap-place','reset-selection/tap-place','reselect/tap-place'})
# A different hand slot must stay changed for this many reads in a row before a play counts as a wrong-slot cast (G-639).
WRONG_SLOT_CONFIRM_READS = 2
# The card tapped before our own on a re-selecting play (see other_card_slot): a card needing more than this much
# elixir above the current amount cannot be cast by a lost tap in between (about one elixir of regrowth during the gesture).
RESELECT_ELIXIR_MARGIN = 10000
ADB_DRAG_MS = 200
LATE_WATCH_TICKS = 200  # how long an unconfirmed play is still watched for a late landing (telemetry only)
CLOCK_PAUSE_WARNING_SECONDS = 2
MATCH_WAIT_SECONDS = 90             # how long a non-friendly Battle press may take to reach a verified arena
SEARCHING_MAX_WAIT_SECONDS = 900    # ...unless the game is still on its "Searching for opponent" screen (long queues: 15 min;
                                    # 300 s stopped real 5+ minute Ranked/challenge queues, then the match started unplayed)
FREE_SEARCHING_MAX_WAIT_SECONDS = 300   # a limited free-play turn keeps the old limit: its place goes back after 10 minutes
                                        # with no move, and a match needs 3 of them left (access_service/freeplay.py)
LOADING_EXTRA_SECONDS = 120         # a battle seen loading near that limit still gets this long to reach its arena
SEARCHING_FRESH_SECONDS = 8         # a searching screen seen this recently means the queue is still running
QUEUE_ATTACH_SECONDS = 25           # after a long queue: time from the last searching/loading/arena sign to attach
CLOCK_PAUSE_TIMEOUT_SECONDS = 12
CLOCK_BACKWARD_MAX_ROLLBACK = 120   # up to 6s lockstep rollback; larger jumps indicate corrupt state/new match
CLOCK_BACKWARD_GRACE_SECONDS = 6.0  # bounded wait for a transient dip or steady rolled-back clock to recover
CLOCK_BACKWARD_MAX_RESYNCS = 5      # hard cap on mid-battle lockstep resyncs so corrupt streams cannot loop
PERSISTENT_INVALID_OBS_SECONDS = 8.0
# Per-battle backstops (the old 330 s / 90-input "Bounded session limit" cut live Ranked matches). The clock starts when the battle is
# verified, never during the queue. A 3:00 match plus 2:00 overtime, a slow attach and the 12 s clock-pause grace fit
# easily in 15 minutes; a frozen game, a lost foreground, Stop or bad reads end a battle long before this. Only a
# battle whose clock keeps advancing for 15 minutes without finishing reaches it.
MATCH_HARD_CEILING_SECONDS = 900
# Inputs: a long overtime match with a cheap cycle deck can pass 90 real plays, so the total cap is only a runaway
# backstop. Plays and hero-ability presses the game never confirmed (taps not landing: about one try every 2-3 s)
# keep the old limit of 90.
MAX_BATTLE_INPUTS = 300
MAX_UNCONFIRMED_INPUTS = 90
MATCH_TIME_LIMIT_MESSAGE = 'Safety stop: this battle passed the 15-minute safety limit for one match.'
INPUT_LIMIT_MESSAGE = 'Safety stop: too many card plays in one battle.'
UNCONFIRMED_LIMIT_MESSAGE = ("Safety stop: the game did not register LarryZero's card plays many times in this battle, so it "
                             'stopped rather than keep tapping. Check that the game window is not covered and the game or emulator '
                             'settings match the setup guide.')
# Battle loop poll period. A host-RAM read takes about 4 ms, so polling every 20 ms notices a new 50 ms game tick
# sooner without keeping a core busy. ADB and in-guest reads take about 20 ms each, so those keep the 50 ms period
# rather than reading back to back.
CYCLE_SECONDS = 0.05
HOST_RAM_CYCLE_SECONDS = 0.02
STALE_DECISION_MS = 900  # a decision whose source snapshot is older than this is never sent (unchanged limit)
DEPLOYING_STATE = 4  # combat_fields.STATES: a hero's ability command is held while its unit is still deploying
# Fixed stage names for per-decision timing. Only these names and integer microsecond durations are logged:
# no addresses, screen content or account data. Loop: source snapshot start -> encoder start (read, parse and
# observer bookkeeping), encode, pre_policy, policy (local or remote inference), log. Send: handoff (decision
# event write), entry_checks, fresh_read, checks, prepare (method choice, consumed event), gesture.
TIMING_STAGES = ('read_observe','encode','pre_policy','policy','log',
                 'handoff','entry_checks','fresh_read','checks','prepare','gesture')


def _settle_waited(gestures):
    """True when the emote gate just waited out a closing panel (EmoteUI.before_play records it)."""
    waited=getattr(gestures,'settle_waited',0.0)
    return type(waited) is float and waited>0


class StageTimes:
    """Monotonic stage marks for one decision. Each stage runs from the previous mark to its own, so stages never
    overlap and their microseconds add up exactly to total_us (each mark is floored to whole microseconds first)."""
    __slots__=('origin_us','last_us','spans')

    def __init__(self,origin_ns):
        self.origin_us=self.last_us=int(origin_ns)//1000;self.spans={}

    def mark(self,stage,now_ns=None):
        if stage not in TIMING_STAGES:raise ValueError('Unknown timing stage '+repr(stage))
        now_us=max(self.last_us,(fine_clock.now_ns() if now_ns is None else int(now_ns))//1000)
        self.spans[stage+'_us']=self.spans.get(stage+'_us',0)+now_us-self.last_us
        self.last_us=now_us
        return self

    def fields(self):
        return dict(self.spans,total_us=self.last_us-self.origin_us)


_ASYNC_EVENT_KINDS=frozenset(('observation','model_input','decision','rejected_snapshot','snapshot_read_retry'))


def _serialize_event_line(data):
    if data.get('kind')=='model_input':
        obs=data.get('observation')
        if hasattr(obs,'tolist'):
            data['observation']=obs.tolist()
        bits=data.get('mask_bits')
        if hasattr(bits,'tolist'):
            data['mask_bits']=bits.tolist()
    return json.dumps(data,separators=(',',':'))+'\n'


class _AsyncEventWriter:
    """Bounded background JSONL writer for high-volume telemetry events.

    Preserves strict FIFO order with synchronous control events: every non-telemetry event,
    flush, and close drains the queue completely before returning.
    """
    _FLUSH=object()
    _STOP=object()

    def __init__(self,stream,maxsize=512):
        self.stream=stream
        self._queue=queue.Queue(maxsize=maxsize)
        self._closed=False
        self._error=None
        self._thread=threading.Thread(target=self._run,name='royalemind-event-log',daemon=True)
        self._thread.start()

    def _run(self):
        while True:
            item=self._queue.get()
            try:
                if item is self._STOP:
                    try:
                        self.stream.flush()
                    except Exception as exc:
                        self._error=exc
                    return
                if isinstance(item,tuple) and len(item)==2 and item[0] is self._FLUSH:
                    try:
                        self.stream.flush()
                    except Exception as exc:
                        self._error=exc
                    item[1].set()
                    continue
                try:
                    line=_serialize_event_line(item)
                except Exception as exc:
                    line=json.dumps(
                        dict(kind='log_error',time_ns=fine_clock.now_ns(),
                             failed_kind=item.get('kind') if isinstance(item,dict) else None,
                             error=f'{type(exc).__name__}: {exc}'),
                        separators=(',',':'),
                    )+'\n'
                try:
                    self.stream.write(line)
                except Exception as exc:
                    self._error=exc
            finally:
                self._queue.task_done()

    def enqueue(self,data):
        if self._closed or not self._thread.is_alive():
            self.flush()
            self.stream.write(_serialize_event_line(data))
            return
        try:
            self._queue.put_nowait(data)
        except queue.Full:
            self.flush()
            self.stream.write(_serialize_event_line(data))

    def flush(self):
        if not self._closed and self._thread.is_alive():
            done=threading.Event()
            self._queue.put((self._FLUSH,done))
            done.wait()

    def close(self):
        if self._closed:
            return
        self._closed=True
        if self._thread.is_alive():
            self._queue.put(self._STOP)
            self._thread.join(timeout=5.0)


SLOW_ATTACH_ATTENTION=('LarryZero is still connecting to the game. Your PC or MuMu looks busy: close other programs or give MuMu more CPU/RAM. '
                       'Be ready to take control while it retries.')   # translated in desktop-ui/src/lib/i18n.ts: change both together


def attach_recovering_attention(target_mode='mumu',slow_pc=False):
    if slow_pc:return SLOW_ATTACH_ATTENTION
    target='Clash Royale' if target_mode=='pc' else 'MuMu'
    return f'LarryZero is not connected yet. Check {target} and be ready to take control while it retries the read-only observer.'
def scan_stats(reader):
    """How big and how long the attach's search was (MB, s), from the reader's discovery report; {} when it has none."""
    try:
        scan=(getattr(reader,'discovery_report',None) or {}).get('scan') or {}
        summary=next(r for r in scan['rows'] if r.get('kind')=='search_summary' and r.get('mode')=='scan')
        out=dict(scanned_mb=summary['scanned_bytes']//(1024*1024))
        if type(scan.get('started_ns')) is int and type(scan.get('ended_ns')) is int:out['scan_s']=round((scan['ended_ns']-scan['started_ns'])/1e9,2)
        return out
    except Exception:
        return {}


ATTACH_FAILURE='AI could not attach to the visible arena promptly. Take control in MuMu. Autoplay stopped; no next match will start.'
# The reader's own words for "no battle in memory yet": while the game is still queueing or loading every read says this,
# so it explains nothing when the wait ends (players saw "Expected exactly two current kings, saw 0" after a long queue).
NO_BATTLE_YET_READS=('Expected exactly two current kings','No verified arena was found.')
NO_MATCH_SEARCHING=('the game was still searching for an opponent when the waiting time ran out, '
                    'so LarryZero stopped waiting. No battle input was sent.')
NO_MATCH_STARTED='no match started after Battle was pressed, so LarryZero stopped waiting. No battle input was sent.'


def wait_end_reason(waiting_reason,searching):
    """The reason when the wait for a battle ends with no battle on screen. A real reader problem keeps its words (as
    before); the "nothing in memory yet" reads say instead what happened: the queue ran past its limit, or no match came."""
    reason=str(waiting_reason or '')
    if reason and not any(reason.startswith(w) for w in NO_BATTLE_YET_READS):return 'Could not verify battle: '+reason
    return 'Could not verify battle: '+(NO_MATCH_SEARCHING if searching else NO_MATCH_STARTED)
UNSUPPORTED_DECK_READ='Unsupported eight-card combination'   # parse_snapshot's reason for a full deck with no RoyaleMind deck
# Modes that hand out their own cards (Mirror, random decks) give such a deck: LarryZero plays only a confirmed deck for now.
GIVEN_DECKS_NOTE='Battles that hand out their own cards, such as Mirror, are not supported yet. '
UNSAVED_DECK=("The battle deck in Clash Royale is not one of RoyaleMind's decks, so LarryZero did not play. "
              +GIVEN_DECKS_NOTE+'Use the deck selected in RoyaleMind, or add yours under Change deck as a custom deck. ')


UNPLAYABLE_DECK=("The deck in Clash Royale is not the one selected in RoyaleMind, so LarryZero cannot play this match. "
                 "Take control in MuMu now. "+GIVEN_DECKS_NOTE+"Switch to the selected deck in the game, or add yours under Change deck as a custom deck.")


# Waiting reasons Screen vision would not get past either, even with the arena on screen: setup's list plus deck/card.
def _arena_not_vision():
    from .memory_state import _VISION_DOES_NOT_FIX
    return _VISION_DOES_NOT_FIX+('deck','card')


HOST_RAM_SLOW_ATTEMPT_MAX_SECONDS=75.0   # = pc_memory.HOST_RAM_ATTEMPT_MAX_SECONDS: the lobby check's ceiling is built from it
HOST_RAM_ATTEMPT_SECONDS=10.0       # PC RAM observer: one attach attempt (scan, world and state passes, state reads)


def host_ram_attempt_seconds(reader):
    """PC RAM observer: how long one attach attempt may take. 10 s, unless this PC's own last search pace (lobby
    check or an earlier attempt) says a discovery's passes need longer: then that, up to a bound. Time only: what is
    accepted as the battle does not change."""
    try:
        per_pass=reader.expected_pass_seconds()
    except Exception:
        per_pass=None
    if type(per_pass) not in (int,float) or not per_pass>0:return HOST_RAM_ATTEMPT_SECONDS
    # A discovery reads the heap twice (entity scan, then the world/state pass) and then reads the battle state.
    return float(min(HOST_RAM_SLOW_ATTEMPT_MAX_SECONDS,max(HOST_RAM_ATTEMPT_SECONDS,2.5*per_pass+2)))


def attach_failure_message(waiting_reason,mac_root=False,arena_seen=False):
    """Name the deck when the only thing that kept LarryZero out was an eight-card set it has no deck for. Mac with
    Root memory (mac_root): the Screen vision hint when a reader failure Screen vision gets past kept it out, or when the
    arena was on screen and memory found nothing usable (no kings, an ambiguous world, a failed read): exactly when Screen
    vision would play."""
    reason=str(waiting_reason or '')
    if UNSUPPORTED_DECK_READ in reason:return UNSAVED_DECK+ATTACH_FAILURE
    if mac_root:
        from .memory_state import MAC_VISION_HINT,mac_vision_hint,screen_vision_fixes
        base=reason.replace(MAC_VISION_HINT,'').strip()
        memory_found_nothing=arena_seen and not any(w in base.lower() for w in _arena_not_vision())
        if (base and screen_vision_fixes(base)) or memory_found_nothing:return mac_vision_hint(ATTACH_FAILURE)   # text and stop code stay as before
    return ATTACH_FAILURE


def _verify_adb_build_with_auto_heal(reader, early_deployments):
    """Verify rooted ADB build, auto-pushing missing/stale observer helpers once on helper mismatch."""
    from .memory_state import ObserverHelperError
    try:
        return reader.verify_build()
    except Exception as ex:
        msg=str(ex).lower()
        is_helper_err=isinstance(ex,ObserverHelperError) or any(
            tok in msg for tok in ('helper identity changed','memory observer helper','combat observer','early deployment helper')
        )
        if not is_helper_err:
            raise
        dev=getattr(reader,'device',None)
        if dev is None:
            raise
        from .setup_check import verify_bundle,verify_observer_files
        verify_bundle()
        verify_observer_files(dev,early=bool(early_deployments),auto_update=True)
        return reader.verify_build()


# How long a key-based session keeps playing (skipping moves) while the AI server is unreachable.
OFFLINE_GRACE_SECONDS = 20

RETRYABLE_READS = (
    'Snapshot crossed simulation tick',
    'Object vector changed during read',
    'Native observation was incomplete; discard snapshot',
    'Entity health transitioning',
    'Hand transitioning',
    'Queue transitioning',
)

def raw_full_deck(snap,own):
    """A seat's deck read from its snapshot's raw world row, apart from the full battle parse: eight different cards
    of this game data, seen from ``own``. Returns {deck, hand_slots} (hand_slots None when the hand is not four
    distinct slots, e.g. mid-transition), or None when the row holds no such deck (an opponent's deck is unknown
    until played: 127 of 127 recorded attach waits). Evidence only: such a seat is never chosen."""
    from .memory_policy import CARDS
    rows=snap.get('rows') if isinstance(snap,dict) else None
    worlds=[r for r in rows if isinstance(r,dict) and r.get('kind')=='world'] if isinstance(rows,list) else []
    if len(worlds)!=1 or worlds[0].get('own')!=own:return None
    deck,hand=worlds[0].get('deck'),worlds[0].get('hand_slots')
    if not (isinstance(deck,list) and len(deck)==8 and all(isinstance(c,dict) and c.get('card_id') in CARDS for c in deck)):return None
    if len({c['card_id'] for c in deck})!=8:return None
    if not (isinstance(hand,list) and len(hand)==4 and len(set(hand))==4 and all(type(i) is int and 0<=i<8 for i in hand)):hand=None
    return dict(deck=deck,hand_slots=hand)


class DeckMismatchError(ValueError):
    """A known deck/hand contradiction must stop, not wait for another hand."""


# Screen vision's off-deck check (Run._vision_deck_check): frames in a row, their minimum span, the longest pause
# between two of them, and when a single off-deck slot is clear enough to count on its own.
VISION_OFF_DECK_FRAMES=3
VISION_OFF_DECK_SECONDS=2.0
VISION_OFF_DECK_GAP_SECONDS=5.0
VISION_OFF_DECK_CLEAR_SCORE=0.85
VISION_OFF_DECK_CLEAR_MARGIN=0.25


class _QueueTipAborted(Exception):
    """Raised inside before_click when the searching screen disappears before release."""


def _accepts_before_click(tap_fn):
    try:
        sig=inspect.signature(tap_fn)
    except (TypeError,ValueError):
        return False
    return any(name=='before_click' or p.kind==inspect.Parameter.VAR_KEYWORD for name,p in sig.parameters.items())


# 2026-11-27: a play under pressure goes down by click-select/tap-place (no drag: quicker), while the other
# plays keep the usual drag mix. Pressure = an enemy troop on our half within URGENT_RANGE of one of our standing towers.
URGENT_RANGE = 5000          # game units (1000 = one tile): 11% of 1,351 recorded plays (40 games) had such a troop
NO_CARD = 4294967295         # towers carry no card id


def urgent_threat(s):
    """The name of an enemy troop pressing one of our towers, or None. Raw y: own 0 holds the low half. Towers are
    known by name (screen-vision snapshots carry no card id) or by the missing card id; buildings (a Goblin Drill
    before it spawns) do not count, the troops they spawn do."""
    from .tower_types import ARENA_TOWERS
    from .memory_policy import CARD_KIND
    own = s['own']
    flip = (lambda y: y) if own == 0 else (lambda y: 32000 - y)
    is_tower = lambda u: u.get('name') in ARENA_TOWERS or u.get('card_id') == NO_CARD
    towers = [(u['x'], flip(u['y'])) for u in s.get('entities', []) if u.get('owner') == own and is_tower(u) and u.get('hp', 0) > 0]
    for u in s.get('entities', []):
        building = CARD_KIND.get(u.get('card_id')) == 'building' or ('card_id' not in u and u.get('state') == 0)  # vision: state 0
        if u.get('owner') == own or is_tower(u) or u.get('hp', 0) <= 0 or building:
            continue
        x, y = u['x'], flip(u['y'])
        if y >= 15000:
            continue                                   # still on their half of the river
        if any((x - tx) ** 2 + (y - ty) ** 2 <= URGENT_RANGE ** 2 for tx, ty in towers):
            return u.get('name') or 'enemy'
    return None


def board_signature(s):
    """What the reactive decision wakeup compares between decisions (see REACTIVE_RIVER_Y), or None when the snapshot
    cannot be summarized (then only the ordinary 2-tick rule applies)."""
    try:
        from .tower_types import ARENA_TOWERS
        own=s['own']
        flip=(lambda y:y) if own==0 else (lambda y:32000-y)
        enemies=set();crossed=set();towers=set()
        for u in s.get('entities') or ():
            if u.get('name') in ARENA_TOWERS or u.get('card_id')==NO_CARD:
                towers.add((u.get('owner'),u.get('object_id'),u.get('hp')));continue
            if u.get('owner')==own:continue
            key=u.get('object_id')
            enemies.add(key)
            if flip(u['y'])<REACTIVE_RIVER_Y:crossed.add(key)
        projectiles=sum(1 for p in s.get('projectiles') or () if p.get('owner')!=own)
        costs=[c for c in Run.hand_costs(s) if c is not None]
        affordable=bool(costs) and s['elixir']>=min(costs)*10000
        return dict(enemies=frozenset(enemies),crossed=frozenset(crossed),projectiles=projectiles,
                    towers=frozenset(towers),affordable=affordable)
    except (KeyError,TypeError,ValueError,AttributeError,IndexError):
        return None


def board_changed(before,now):
    """The reasons a decision may come one tick early (empty when nothing that matters changed)."""
    if before is None or now is None:return []
    reasons=[]
    if now['enemies']-before['enemies']:reasons.append('enemy_unit')
    if now['crossed']-before['crossed']:reasons.append('enemy_crossed')
    if now['projectiles']>before['projectiles']:reasons.append('enemy_projectile')
    if now['towers']!=before['towers']:reasons.append('tower_hp')
    if now['affordable'] and not before['affordable']:reasons.append('elixir_ready')
    return reasons


class FreshReadPrefetch:
    """Raw game reads on a background thread while the policy decides (see FRESH_PREFETCH_MAX_AGE_MS). `read` takes
    the reader lock itself, so a read here never overlaps one on the loop's thread."""

    def __init__(self,read,now_ns=None):
        self.read=read;self.now_ns=now_ns or fine_clock.now_ns
        self.cond=threading.Condition();self.stopped=False;self.busy=False
        self.latest=None;self.error=None;self.reads=0
        self.thread=threading.Thread(target=self._run,daemon=True,name='fresh-read-prefetch')
        self.thread.start()

    def _run(self):
        while True:
            with self.cond:
                if self.stopped:return
                self.busy=True
            raw=error=None
            try:raw=self.read()
            except Exception as ex:error=ex
            with self.cond:
                self.busy=False
                if error is None:self.latest=(raw,self.now_ns());self.reads+=1
                else:self.error=error;self.stopped=True
                self.cond.notify_all()
            if error is not None:return

    def stop(self,wait=0.0):
        with self.cond:self.stopped=True
        if wait>0:self.thread.join(wait)

    def take(self,max_age_ms=FRESH_PREFETCH_MAX_AGE_MS,timeout=FRESH_PREFETCH_WAIT_S):
        """Stop reading and return (raw, age_ms) of a read fresh enough for the input checks, or None. A read in
        flight is waited for (it finishes now, so it is as fresh as a new one); otherwise the last finished read is
        used only when it is at most max_age_ms old."""
        with self.cond:
            self.stopped=True
            waited=self.busy
            if self.busy:self.cond.wait_for(lambda:not self.busy,timeout)
            if self.busy or self.latest is None:return None
            raw,done_ns=self.latest
            age_ms=(self.now_ns()-done_ns)/1e6
            if not waited and age_ms>max_age_ms:return None
            return raw,age_ms


def screen_xy(row,col):
    if not 0<=row<32 or not 0<=col<18:raise ValueError('Bad action coordinate')
    return round(80+(col+.5)*920/18),round(1488-(row+.5)*41.4)


_PRACTICE_LOCK=threading.Lock()
_PRACTICE_REF={}


def _practice_reference():
    """The reference's header crop, loaded once per process; reloaded if the file changes."""
    ref=Path('runtime/memory-next/observe-002-samples/frame-0000.png')
    stat=ref.stat()
    key=(str(ref.resolve()),stat.st_mtime_ns,stat.st_size)
    with _PRACTICE_LOCK:
        cached=_PRACTICE_REF.get(key)
        if cached is None:
            with Image.open(ref) as a:
                cached=roi(a.convert('RGB'),(105,6,830,126),(240,40))
            _PRACTICE_REF.clear();_PRACTICE_REF[key]=cached
        return cached


def practice_header(source):
    """source: the screenshot file, or the captured RGB array itself."""
    reference=_practice_reference()
    if isinstance(source,np.ndarray):
        b=Image.fromarray(source)
        if b.size!=(1080,1920):return 0.
        return correlation(reference,roi(b,(105,6,830,126),(240,40)))
    with Image.open(source) as b:
        if b.size!=(1080,1920):return 0.
        return correlation(reference,roi(b.convert('RGB'),(105,6,830,126),(240,40)))


_EVIDENCE_LOCK=threading.Lock()
_EVIDENCE_POOL=None


def save_evidence_png(destination,rgb,record,*,require_existing_dir=False):
    """Write a verification screenshot (PNG + JSON record) off the battle path. One writer thread per process keeps
    the writes in submission order, so a later capture of the same file always lands last. When require_existing_dir
    is True, skips writing if the session folder was already pruned/removed before the writer ran. The writer gets its
    own copy of rgb and record, so a caller that later changes its frame or record in place cannot alter the file."""
    global _EVIDENCE_POOL
    dest=Path(destination)
    rgb=np.array(rgb,copy=True);record=dict(record)
    def write():
        try:
            if require_existing_dir:
                if not dest.parent.exists():return
            else:
                dest.parent.mkdir(parents=True,exist_ok=True)
            Image.fromarray(rgb).save(dest,format='PNG')
            dest.with_suffix('.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
        except Exception:
            pass
    with _EVIDENCE_LOCK:
        if _EVIDENCE_POOL is None:
            _EVIDENCE_POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix='evidence-png')
        return _EVIDENCE_POOL.submit(write)


def flush_evidence_png(timeout=5.0):
    """Wait for queued background evidence writes to finish so session cleanup cannot race a pending write."""
    with _EVIDENCE_LOCK:
        pool=_EVIDENCE_POOL
    if pool is None:return
    try:pool.submit(lambda: None).result(timeout=timeout)
    except Exception:pass


def _cleanup_failed_reader_init(initialize):
    from functools import wraps

    @wraps(initialize)
    def guarded(self,*args,**kwargs):
        try:
            initialize(self,*args,**kwargs)
        except BaseException:
            try:self._close_reader()
            except Exception:pass
            try:discard_init_policy(self)   # pending preload cancelled; a policy this Run loaded is released once
            except Exception:pass
            raise
    return guarded


# Kill switch for Official PC (Google Play Games) friendly emotes. False turns them off there for every build, including
# the older 160635013, and it is checked before anything else. MuMu is not affected.
OFFICIAL_PC_EMOTES=True


def emote_unsupported_reason(version,target_mode,observer_mode,has_mouse):
    """None when friendly emotes have a verified calibration for this combination, else why not.
    Verified (2026-12-01): the older build 160635013 on memory, or the current build 172612006 on the MuMu emulator
    with mouse (Windows mouse or Cursor-free) input. Official PC on 172612006 needs the PC game-memory reader and the
    Windows mouse, and is switched off by OFFICIAL_PC_EMOTES."""
    if target_mode=='pc' and not OFFICIAL_PC_EMOTES:return 'Friendly emotes are turned off on the Official PC game'
    if observer_mode=='vision':return 'Friendly emotes need the game-memory observer; screen vision has no emote calibration'
    if version==160635013:return None
    if version!=172612006:return f'This game build ({version}) has no reviewed emote calibration'
    if target_mode=='pc':
        if observer_mode!='memory':return 'Friendly emotes on the Official PC game need the game-memory observer'
        if not has_mouse:return 'Friendly emotes on the Official PC game need the Windows mouse input'
        return None
    if target_mode!='mumu':return f'Friendly emotes are not verified on this target ({target_mode})'
    if not has_mouse:return 'Friendly emotes on this game build need the Windows mouse or Cursor-free input method on MuMu'
    return None


_SESSION_STORES = {}


def session_store_for(device, now=None):
    """Per-session record for a device (fast-tap state, device profile) when the caller shares no session device:
    some observer paths make a new Device for each battle, so it is keyed by the emulator (type, serial, index) and
    forgotten after SESSION_STORE_IDLE_S without a battle. The key never leaves this process."""
    import types
    serial=getattr(device,'serial',None)
    if device is None or not isinstance(serial,str) or not serial:return device
    key=(type(device).__name__,serial,str(getattr(device,'index',None)))
    now=time.monotonic() if now is None else now
    store=_SESSION_STORES.get(key)
    if store is None or now-store.last_used>SESSION_STORE_IDLE_S:
        store=_SESSION_STORES[key]=types.SimpleNamespace(last_used=now)
    store.last_used=now
    return store


_OBSERVER_FALLBACK_REASON_MAX=240
def _fallback_reason_text(reason):
    if isinstance(reason,BaseException):
        text=(str(reason) or '').strip() or type(reason).__name__
    else:
        text=(str(reason) if reason is not None else '').strip() or 'unknown'
    return text[:_OBSERVER_FALLBACK_REASON_MAX]


class Run:
    @_cleanup_failed_reader_init
    def __init__(self,folder,arm=False,mode='friendly',control_lock=None,early_deployments=False,combat_fields=True,manual_friendly_confirmed=False,
                 fast_io=True,preselect=True,cycle_seconds=None,lean_every=.4,deck_id=None,automatic_mode_confirmed=False,
                 drag_cards=False,friendly_emotes=False,input_mode='adb',observer_mode='memory',target_mode='mumu',
                 record_only=False,exclude_world_address=None,joined_running=False,deck_slots=None,
                 emote_max_per_battle=None,emote_slot_odds='default',emote_slot_weights=None,*,
                 shared_device=None,shared_calibration=None,shared_mouse=None,shared_window_capture=None,shared_policy=None,shared_queue_tips=None,
                 shared_reader_session=None,high_level_context=None,emote_style='standard'):
        # joined_running: the battle was already running (or followed one by Play Again) with no lobby check, so its
        # mode is recorded as unknown. Play and inputs are unchanged.
        self.joined_running=bool(joined_running)
        self.high_level_context=dict(high_level_context) if isinstance(high_level_context,dict) else {}
        self.opponent_rank=None
        from .abilities import ARM64_SKIPPED_SLOTS
        self._ability_skips_base=dict(ARM64_SKIPPED_SLOTS)   # skips counted before this run are not its own
        self._reader_session=shared_reader_session
        self.folder=folder;folder.mkdir(parents=True,exist_ok=False)
        self.record_only=bool(record_only)
        self.exclude_world_address=exclude_world_address
        self.last_world_address=None
        if self.record_only:
            arm=False;drag_cards=False;friendly_emotes=False;deck_id=None
        self.arm=arm
        from .session_limits import MODES
        if mode not in ('friendly',*MODES.values()):raise ValueError('Unsupported game mode.')
        if target_mode not in ('pc','mumu'):raise ValueError('Target mode must be Official PC or MuMu emulator.')
        if input_mode not in ('adb','mouse','window'):raise ValueError('Input method must be Windows mouse, Cursor-free or ADB.')
        if observer_mode not in ('memory','vision_shadow','vision'):raise ValueError('Observer method must be Root memory, Vision shadow, or Screen vision.')
        if target_mode=='pc' and input_mode!='mouse':
            raise ValueError('Official PC mode uses Windows mouse directly (no ADB).')
        self.target_mode=target_mode
        self.input_mode=input_mode
        self.observer_mode=observer_mode
        self.vision_off_deck_reads=None   # screen vision off-deck evidence (_vision_deck_check)
        confirmed=manual_friendly_confirmed is True if mode=='friendly' else automatic_mode_confirmed is True
        if arm and not confirmed:raise ValueError('Confirm the selected battle mode before enabling inputs.')
        self._policy_owned=False
        # First policy loads while the host-RAM observer attaches (own thread). Not for a shared policy, screen
        # vision or the rooted ADB observer. Ownership: PolicyPreload (cancelled on any ctor failure) until taken below.
        self._policy_preload=(PolicyPreload(lambda:load_policy(async_edge_probe=True,start_heartbeat=False))
                              if shared_policy is None and host_ram_route(target_mode,observer_mode,mumu_host_ram) else None)
        self.mode_evidence=dict(source=('user_confirmation' if mode=='friendly' else 'verified_lobby') if confirmed else 'unavailable',independently_verified=confirmed and mode!='friendly')
        if self.joined_running:self.mode_evidence=dict(source='joined_running_battle',independently_verified=False)
        self.mode=mode
        self.fast_io,self.preselect,self.cycle_seconds,self.lean_every=fast_io,preselect,cycle_seconds,lean_every
        # deck_id 'any' (mirror / given decks): any eight cards LarryZero knows, no Setup deck to match.
        self.any_deck=deck_id=='any' and not self.record_only
        self.deck_id=None if deck_id=='any' else deck_id
        # deck_slots ([card id, slot] x 8, slot 0 normal, 1 Evo, 2 Hero): the setup the battle must hold, checked
        # before inputs are armed (the showcase: its score belongs to one Evo/Hero setup). None: any slots.
        self.deck_slots=None if deck_slots is None or self.deck_id is None else {int(c):int(k) for c,k in deck_slots}
        # Friendly battles' card levels are not settled (training plays level 16): every real level is
        # accepted and written as it is, and recorded (deck_levels in match_verified) for the planning session.
        self.allowed_card_levels=tuple(range(1,17))
        from .platform_os import lock_file
        self.owns_control_lock=control_lock is None
        self.control_lock=control_lock or Path('runtime/live-client-control.lock').open('a+b')
        if self.owns_control_lock:
            lock_file(self.control_lock)
        self.early_deployments=early_deployments
        self.combat_fields=combat_fields
        self.host_ram=False
        self.observer_fallback=None
        self._host_ram_fallback_tried=False
        self._owns_mouse=True
        self.window_capture=None
        self.vision_observer=None
        self.last_shadow_tick=-100
        if self.observer_mode=='vision':
            if not deck_id:raise ValueError('Choose and confirm your active trained deck in Setup before using screen vision.')
            from .window_capture import WindowCapture
            from .vision_observer import create_vision_observer
            self.reader=None
            if shared_device is not None and (self.target_mode=='pc' or getattr(shared_device,'require_adb',True) or self.input_mode in ('mouse','window')):
                self.device=shared_device
            elif self.target_mode=='pc':
                from .pc_window import PCDevice
                self.device=PCDevice()
            else:
                from .device import Device
                self.device=Device(require_adb=(self.input_mode not in ('mouse','window')))
            self.window_capture=shared_window_capture if shared_window_capture is not None else WindowCapture(self.device)
            self.vision_observer=create_vision_observer(deck_id,require_detector=True,async_ocr=True)
            self.stopped=False
            self.mouse=None
            if self.input_mode in ('mouse','window'):
                if shared_mouse is not None:
                    self.mouse=shared_mouse
                    self._owns_mouse=False
                    self.window_capture.screen_fallback=self.input_mode!='window'
                else:
                    from .mouse_input import MouseController
                    self.mouse=MouseController(self.device,window=self.window_capture.window,background=self.input_mode=='window')
                    self.window_capture.screen_fallback=self.input_mode!='window'
                    self.window_capture.calibrate()
                    self.mouse.verify_ready()
            self.calibration=shared_calibration if shared_calibration is not None else self.device.verify_calibration(require_root=False)
            self.build=dict(version=160635013,source='windows-pc-screen-vision' if self.target_mode=='pc' else 'screen-vision')
        elif self.target_mode=='pc':
            from .pc_window import PCDevice
            from .pc_memory import PCMemoryReader
            from .window_capture import WindowCapture
            from .mouse_input import MouseController
            self.device=shared_device if shared_device is not None else PCDevice()
            factory=lambda:PCMemoryReader(early_deployments=early_deployments,combat_fields=combat_fields,device=self.device)
            self.reader=(shared_reader_session.acquire(('pc',early_deployments,combat_fields),factory)
                         if shared_reader_session is not None else factory())
            self.stopped=False
            self.window_capture=shared_window_capture if shared_window_capture is not None else WindowCapture(self.device)
            if shared_mouse is not None:
                self.mouse=shared_mouse
                self._owns_mouse=False
            else:
                self.mouse=MouseController(self.device,window=self.window_capture.window)
                self.window_capture.calibrate()
                self.mouse.verify_ready()
            self.calibration=shared_calibration if shared_calibration is not None else self.device.verify_calibration(require_root=False)
            self.build=self.reader.verify_build()
            if self.observer_mode=='vision_shadow' and deck_id:
                from .vision_observer import create_vision_observer
                self.vision_observer=create_vision_observer(deck_id,require_detector=False)
        elif mumu_host_ram(self.observer_mode):
            # MuMu read from the PC's own RAM, like Official PC: no Android root and no ADB for the observer.
            from .device import Device
            from .pc_memory import PCMemoryReader
            from .mumu_memory import (
                MuMuPhysicalMemory,
                clear_mumu_host_ram_fallback,
                mumu_host_ram_cached_fallback,
                note_mumu_host_ram_fallback,
            )
            need_adb=self.input_mode not in ('mouse','window')
            if shared_device is not None and (not need_adb or getattr(shared_device,'require_adb',True)):
                self.device=shared_device
            else:
                self.device=Device(require_adb=need_adb)
            phys=None
            def _attach_mumu_host_ram():
                nonlocal phys
                index=getattr(self.device,'index',None)
                def factory():
                    nonlocal phys
                    phys=MuMuPhysicalMemory(index=index)
                    return PCMemoryReader(early_deployments=early_deployments,combat_fields=combat_fields,
                                          device=self.device,phys=phys,owns_phys=True)
                def current(reader):
                    from .mumu_memory import current_mumu_vm_pid
                    return current_mumu_vm_pid(index)==reader.phys.host_pid
                self.reader=(shared_reader_session.acquire(('mumu',index,early_deployments,combat_fields),factory,current=current)
                             if shared_reader_session is not None else factory())
                phys=self.reader.phys
                self.host_ram=True;self.stopped=False
                self.mouse=None
                if self.input_mode in ('mouse','window'):
                    if shared_mouse is not None and shared_window_capture is not None:
                        self.window_capture=shared_window_capture
                        self.mouse=shared_mouse
                        self._owns_mouse=False
                        self.window_capture.screen_fallback=self.input_mode!='window'
                    else:
                        from .window_capture import WindowCapture
                        from .mouse_input import MouseController
                        self.window_capture=shared_window_capture if shared_window_capture is not None else WindowCapture(self.device)
                        if shared_mouse is not None:
                            self.mouse=shared_mouse
                            self._owns_mouse=False
                            self.window_capture.screen_fallback=self.input_mode!='window'
                        else:
                            self.mouse=MouseController(self.device,window=self.window_capture.window,background=self.input_mode=='window')
                            self.window_capture.screen_fallback=self.input_mode!='window'
                            self.window_capture.calibrate();self.mouse.verify_ready()
                self.calibration=shared_calibration if shared_calibration is not None else self.device.verify_calibration(require_root=False)
                self.build=self.reader.verify_build()
                clear_mumu_host_ram_fallback()
                if self.observer_mode=='vision_shadow' and deck_id:
                    from .vision_observer import create_vision_observer
                    if self.window_capture is None:
                        from .window_capture import WindowCapture
                        self.window_capture=WindowCapture(self.device)
                    self.vision_observer=create_vision_observer(deck_id,require_detector=False)
            def _close_mumu_host_ram():
                nonlocal phys
                if getattr(self,'reader',None) is not None:
                    try:self._close_reader()
                    except Exception:pass
                    self.reader=None
                elif phys is not None:
                    try:phys.close()
                    except Exception:pass
                phys=None
            cached_reason=mumu_host_ram_cached_fallback(getattr(self.device,'index',None))
            ram_err=None
            host_pid=None
            if cached_reason is None:
                try:
                    _attach_mumu_host_ram()
                except Exception as ex:
                    ram_err=ex
                    host_pid=getattr(phys,'host_pid',None)
                    _close_mumu_host_ram()
            orig_device=self.device
            if ram_err is not None or cached_reason is not None:
                # Hyper-V off / 6 GB+ VM RAM layout / kernel-driver MuMu: fall back automatically to rooted ADB observer.
                try:
                    self.host_ram=False
                    self.reader=Reader(early_deployments=early_deployments,combat_fields=combat_fields);self.device=self.reader.device;self.stopped=False
                    self.mouse=None
                    if self.input_mode in ('mouse','window'):
                        if shared_mouse is not None:
                            self.mouse=shared_mouse
                            self._owns_mouse=False
                            if shared_window_capture is not None:
                                self.window_capture=shared_window_capture
                            else:
                                from .window_capture import WindowCapture
                                self.window_capture=WindowCapture(self.device,window=getattr(shared_mouse.window,'base',shared_mouse.window))
                            self.window_capture.screen_fallback=self.input_mode!='window'
                        else:
                            from .window_capture import WindowCapture
                            from .mouse_input import MouseController
                            self.window_capture=WindowCapture(self.device)
                            self.mouse=MouseController(self.device,window=self.window_capture.window,background=self.input_mode=='window')
                            self.window_capture.screen_fallback=self.input_mode!='window'
                            self.window_capture.calibrate();self.mouse.verify_ready()
                    self.calibration=self.device.verify_calibration();self.build=_verify_adb_build_with_auto_heal(self.reader,early_deployments)
                    fallback_reason=_fallback_reason_text(ram_err if ram_err is not None else cached_reason)
                    if ram_err is not None:
                        note_mumu_host_ram_fallback(getattr(self.device,'index',None),fallback_reason,pid=host_pid)
                    if self.observer_mode=='vision_shadow' and deck_id:
                        from .vision_observer import create_vision_observer
                        if self.window_capture is None:
                            from .window_capture import WindowCapture
                            win=getattr(self.mouse.window,'base',self.mouse.window) if self.mouse is not None else None
                            self.window_capture=WindowCapture(self.device,window=win)
                        self.vision_observer=create_vision_observer(deck_id,require_detector=False)
                    self.observer_fallback=fallback_reason
                except Exception as adb_err:
                    if cached_reason is not None:
                        clear_mumu_host_ram_fallback()
                        self.device=orig_device;self.reader=None
                        try:
                            _attach_mumu_host_ram()
                        except Exception as retry_err:
                            _close_mumu_host_ram()
                            raise RuntimeError(f'{retry_err} (Rooted ADB fallback also unavailable: {adb_err})') from retry_err
                    else:
                        raise RuntimeError(f'{ram_err} (Rooted ADB fallback also unavailable: {adb_err})') from ram_err
        else:
            self.reader=Reader(early_deployments=early_deployments,combat_fields=combat_fields);self.device=self.reader.device;self.stopped=False
            self.mouse=None
            if self.input_mode in ('mouse','window'):
                if shared_mouse is not None:
                    self.mouse=shared_mouse
                    self._owns_mouse=False
                else:
                    from .mouse_input import MouseController
                    self.mouse=MouseController(self.device,background=self.input_mode=='window')
                    self.mouse.verify_ready()
            self.calibration=self.device.verify_calibration()
            self.build=_verify_adb_build_with_auto_heal(self.reader,early_deployments)
            if self.observer_mode=='vision_shadow':
                from .window_capture import WindowCapture
                win=getattr(self.mouse.window,'base',self.mouse.window) if self.mouse is not None else None
                self.window_capture=WindowCapture(self.device,window=win)
                if deck_id:
                    from .vision_observer import create_vision_observer
                    self.vision_observer=create_vision_observer(deck_id,require_detector=False)
        if self.input_mode=='window' and getattr(self,'window_capture',None) is not None:
            self.window_capture.screen_fallback=False   # MuMu may be covered: frames from its window, never the screen
        if shared_policy is not None:
            self.policy=shared_policy
        elif self._policy_preload is not None:
            preload,self._policy_preload=self._policy_preload,None
            self.policy=preload.take();self._policy_owned=True    # ownership transferred; a loader error propagates here
        else:
            self.policy=load_policy(async_edge_probe=True,start_heartbeat=False);self._policy_owned=True
        if shared_policy is not None:
            if hasattr(self.policy,'set_match_active'):
                self.policy.set_match_active(False)
            if hasattr(self.policy,'verify_active'):
                self.policy.verify_active(check_model=True)
            elif hasattr(self.policy,'client') and hasattr(self.policy.client,'status'):
                self.policy.client.status()
            elif hasattr(self.policy,'assert_active'):
                self.policy.assert_active()
        (folder/'metadata.json').write_text(self.policy.metadata_json,encoding='utf-8')
        self.encoder=Encoder(self.policy.metadata,early_deployments=early_deployments,classic_profile=True)
        content_sha=self.policy.metadata.get('vocabulary',{}).get('content_sha')
        self.tower_spells=(TowerSpells(self.encoder) if self.observer_mode!='vision' and
                           content_sha in COMPATIBLE_CONTENT_SHAS else None)
        self.log_depth = (LogDepth(self.policy.metadata) if self.observer_mode != 'vision' and
                          content_sha in LogDepth.COMPATIBLE_CONTENT_SHAS else None)
        if self.observer_mode!='vision':preload_hand_templates()     # match verification's hand check, loaded once per process
        self.log=(folder/'events.jsonl').open('a',buffering=1)
        self._log_lock=threading.Lock()
        self._log_writer=None
        self._async_log_enabled=True
        if self.observer_mode!='vision' and (self.tower_spells is None or self.log_depth is None):
            # A model on game data these rules were not checked for: they stay off, and the log says so.
            self.event('play_rules_skipped',content_sha=content_sha,tower_spells=self.tower_spells is not None,
                       log_depth=self.log_depth is not None)
        if self.observer_fallback:
            self.event('observer_fallback',from_source='windows-pc-host-ram',to_source='mumu-adb-root',reason=self.observer_fallback,at='session_start')
        # Per-session state (fast-tap record, device profile) lives on the session's device. Some observer paths
        # make a new Device for each battle, so prefer the one the session passes in.
        self.session_device=shared_device if shared_device is not None else session_store_for(getattr(self,'device',None))
        try:
            from .device import device_profile
            self.device_profile=device_profile(self.device,target_mode=self.target_mode,input_mode=self.input_mode,observer_mode=self.observer_mode,
                                               cache_owner=self.session_device)
        except Exception as error:
            self.device_profile=dict(errors=[f'profile: {type(error).__name__}'])
        self.save('manifest.json',dict(model=self.policy.manifest,game=self.build,calibration=self.calibration,armed=arm,record_only=self.record_only,any_deck=bool(getattr(self,'any_deck',False)),requested_mode=mode,actual_game_mode=mode if confirmed and not getattr(self,'joined_running',False) else 'unknown',
          mode_evidence=dict(source='joined_running_battle',independently_verified=False) if getattr(self,'joined_running',False) else self.mode_evidence,
          source=('windows pc screen vision (no emulator)' if self.target_mode=='pc' else 'windows screen vision (no root)') if self.observer_mode=='vision' else ('windows pc host ram (no emulator/root)' if self.target_mode=='pc' else ('mumu rooted adb fallback ('+self.observer_fallback+')' if self.observer_fallback else 'mumu host ram (no root)' if self.host_ram else 'official-client read-only memory')),
          target_mode=self.target_mode,
          observer_mode=self.observer_mode,
          observation_profiles=['screen-vision-v2'] if self.observer_mode=='vision' else ['common-combat-v1','spell-flight-v1','barrel-trajectory-prediction-v1']+(['targeting-v1'] if combat_fields else []),full_observation_parity_verified=False,
          training_touched=False,early_deployments=early_deployments,combat_fields=combat_fields,allowed_card_levels=self.allowed_card_levels,limits='Pinned eight-card deck; common combat states/deployment countdown; measured targets and attack/load timers when combat observer enabled; hero abilities; projectiles/effects/buffs and visibility parity incomplete; enemy elixir estimated; competitive parity unverified',
          timing='Pinned rule in model.play_rule; deterministic card/tile; frozen weights',
          live_input_pending=dict(confirmation='hand-cycle, payment or new own entity; wait for hand settlement',timeout_ticks=PENDING_TIMEOUT_TICKS,serialized=True),
          placement='Tap-select/tap-place, or matching held-preview release when enabled. No hold added after PLAY. Screen tile centres; blocked placements may be relocated by game.',
          emote_style=emote_style,
          input_mode=input_mode,
          input_gestures=dict(drag_cards=drag_cards,friendly_emotes=friendly_emotes,emote_max_per_battle=emote_max_per_battle,emote_slot_odds=emote_slot_odds,emote_slot_weights=emote_slot_weights),
          max_seconds=MATCH_HARD_CEILING_SECONDS,max_inputs=MAX_BATTLE_INPUTS,max_unconfirmed_inputs=MAX_UNCONFIRMED_INPUTS))
        self.last_tick=None;self.last_advance=time.monotonic();self.last_decision=-100;self.pending=None;self.plays=0;self.confirmed=0;self.unconfirmed=0;self.abilities_confirmed=0;self.abilities_unconfirmed=0
        self.miner_ability_press=None
        self.fast=None;self.waiting=[];self.late_watch=[];self.settle_watch=[];self.selected=None;self.last_select=0.;self.selection_uncertain=False
        self.drag=None;self.gestures=None;self.friendly_emotes=friendly_emotes
        self.queue_tips=None
        if self.arm and not self.record_only and self.mode!='friendly':
            if shared_queue_tips is not None:self.queue_tips=shared_queue_tips
            elif queue_tips_enabled():self.queue_tips=QueueTips()
        version=self.build.get('version_code',self.build.get('version'))
        current_mumu_mouse=(version==172612006 and self.target_mode=='mumu' and self.mouse is not None)
        emote_block=emote_unsupported_reason(version,self.target_mode,self.observer_mode,self.mouse is not None)
        if friendly_emotes and emote_block is None:
            from .emote_ui import EmoteUI
            try:self.gestures=EmoteUI(lambda x,y:self.tap(x,y,relaxed=False),self.guard_gesture,self.event,self.folder,
                                      max_per_battle=emote_max_per_battle,slot_odds=emote_slot_odds,slot_weights=emote_slot_weights)
            except Exception as error:self.event('friendly_emotes_disabled',reason=str(error))
            if self.gestures is not None:self.gestures.schedule.use_emote_style(emote_style)   # Streamer Mode reaction style
        elif friendly_emotes:
            # The setting is on but this target/build has no verified emote calibration: say so once in this run's log
            # instead of silently skipping (as drag_preview_disabled does for card previews).
            self.event('friendly_emotes_disabled',reason=emote_block,target_mode=self.target_mode,
                       observer_mode=self.observer_mode,input_mode=self.input_mode,game_version=version)
        # Drag-to-place is ordinary card input, not the optional "hold back cards" preview: on MuMu it only needs a
        # mouse on a build whose card and arena positions are calibrated, whether or not previews are on. Official PC
        # keeps its taps until drags there have been checked in real matches.
        self.drag_play_ok=bool(self.mouse is not None and self.observer_mode!='vision' and hasattr(self.mouse,'drag_play')
                               and self.target_mode=='mumu' and version in (160635013,172612006))
        if drag_cards:
            from .drag_preview import DragPreview
            if self.observer_mode!='vision' and (version==160635013 or current_mumu_mouse):
                try:
                    if self.mouse is not None:
                        from .mouse_input import MouseTouchStream
                        stream=MouseTouchStream(self.mouse)
                    else:
                        from .touch_stream import TouchStream
                        stream=TouchStream(self.device)
                    self.drag=DragPreview(stream,self.guard_gesture,self.event,continuous=(self.mouse is not None),
                                          hand_preview_point=self.mouse.card_press_point if current_mumu_mouse else None,
                                          stationary_hand=isinstance(getattr(self.mouse,'driver',None),MuMuIpcDriver))
                except Exception as error:self.event('drag_preview_disabled',reason=str(error))
            else:self.event('drag_preview_disabled',reason='This game build has no reviewed drag calibration')

    def save(self,name,data):
        (self.folder/name).write_text(json.dumps(data,indent=2))

    def log_unknown_skipped(self,details):
        """Once per name in a match: an object a new game update added that the model has no row for, left out of the
        observation (or, for an own card, its slot kept closed) while the match goes on."""
        logged=self.__dict__.setdefault('logged_unknown_skipped',set())
        for name,rec in (details.get('unknown_skipped') or {}).items():
            if name not in logged:
                logged.add(name)
                self.event('unknown_entity_skipped',**{k:v for k,v in rec.items() if k!='skipped'})

    def log_tower_hp_faults(self,s,details):
        """G-515: the first rejected tower HP misread per tower and source in a match (encoder guard or vision badge)."""
        for source,faults in (('encoder',details.get('tower_hp_faults')),('vision',s.get('tower_badge_rejects'))):
            for where,fault in (faults or {}).items():
                logged=self.__dict__.setdefault('logged_tower_faults',set())
                if (source,where) not in logged:
                    logged.add((source,where))
                    self.event('tower_hp_misread_rejected',source=source,**{k:v for k,v in fault.items() if k!='rejected'})
        # Every ended dropped-digit hold (vision), once each, with its length: how often the long hold happens.
        done=self.__dict__.get('logged_digit_holds',0)
        for hold in s.get('tower_digit_holds') or ():
            if hold.get('seq',0)>done:
                self.event('tower_hp_digit_hold',source='vision',**{k:v for k,v in hold.items() if k!='seq'})
                done=hold['seq']
        self.logged_digit_holds=done

    def _trim_model_input(self,raw):
        enc=getattr(self,'encoder',None)
        header_ints=getattr(enc,'_header_ints',None)
        entity_ints=getattr(enc,'_entity_ints',None)
        h_scalar=getattr(enc,'_h_scalar',None)
        count_idx=h_scalar.get('entity_count') if isinstance(h_scalar,dict) else None
        if (getattr(raw,'ndim',0)==1 and isinstance(header_ints,int) and isinstance(entity_ints,int)
                and entity_ints>0 and isinstance(count_idx,int) and 0<=count_idx<raw.size):
            count=int(raw[count_idx])
            if count>=0:
                trim=header_ints+max(1,count)*entity_ints
                if header_ints<=trim<raw.size and not raw[trim:].any():
                    return raw[:trim]
        return raw

    def _flush_log_writer(self):
        writer=getattr(self,'_log_writer',None)
        if writer is not None:
            writer.flush()

    def _close_log_writer(self):
        writer=getattr(self,'_log_writer',None)
        if writer is not None:
            self._log_writer=None
            writer.close()

    def _emit_event(self,kind,data):
        writer=getattr(self,'_log_writer',None)
        if writer is not None and writer.stream is not self.log:
            self._log_writer=None
            try:writer.close()
            except Exception:pass
            writer=None
        is_async=(getattr(self,'_async_log_enabled',False) and kind in _ASYNC_EVENT_KINDS
                  and not (kind=='observation' and isinstance(data.get('snapshot'),dict) and 'rows' not in data['snapshot']))
        if is_async:
            if kind=='decision' and isinstance(data.get('details'),dict):
                details=dict(data['details'])
                if isinstance(details.get('early_history'),list):
                    details['early_history']=list(details['early_history'])
                data['details']=details
            if writer is None:
                writer=_AsyncEventWriter(self.log)
                self._log_writer=writer
            writer.enqueue(data)
            return
        if writer is not None:
            writer.flush()
        line=_serialize_event_line(data)
        self.log.write(line)
        if kind not in _ASYNC_EVENT_KINDS:
            print(line[:-1],flush=True)

    def _ability_skip_counts(self):
        """Mac (arm64): champion slots the decoder skipped during this run, by reason (counts since the run's first read)."""
        from .abilities import ARM64_SKIPPED_SLOTS
        base=getattr(self,'_ability_skips_base',None)
        if base is None:base=self._ability_skips_base=dict(ARM64_SKIPPED_SLOTS)
        out={}
        for reason,count in list(ARM64_SKIPPED_SLOTS.items()):
            n=count-base.get(reason,0)
            if n>0:out[reason]=n
        return out

    def mac_root_memory(self):
        from .platform_os import IS_MACOS
        return bool(IS_MACOS and getattr(self,'observer_mode','memory')!='vision')

    def note_ability_skips(self):
        """Log the first skipped champion slot of each reason in this run; the totals go out once, at finish()."""
        logged=getattr(self,'_ability_skips_logged',None)
        if logged is None:logged=self._ability_skips_logged=set()
        for reason,n in self._ability_skip_counts().items():
            if reason not in logged:
                logged.add(reason)
                self.event('ability_slot_skipped',reason=reason,first=True)

    def ability_skip_summary(self):
        counts=self._ability_skip_counts()
        if counts and not getattr(self,'_ability_skips_summarized',False):
            self._ability_skips_summarized=True   # once per run, even if finish() runs twice
            self.event('ability_slot_skip_summary',counts=counts,total=sum(counts.values()))
        return counts

    def event(self,kind,**fields):
        data=dict(kind=kind,time_ns=fine_clock.now_ns(),**fields)
        held=self.__dict__.get('_held_events')
        if held is not None and held[0]==threading.get_ident():
            # Written, in order and with their own timestamps, as soon as the gesture ends (events_after_gesture).
            held[1].append((kind,data))
            return
        self._write_event(kind,data)

    def _write_event(self,kind,data):
        lock=getattr(self,'_log_lock',None)
        if lock is not None:
            with lock:
                self._emit_event(kind,data)
        else:
            self._emit_event(kind,data)

    @contextmanager
    def events_after_gesture(self):
        """Hold this thread's log events while a card gesture runs, then write them in order and flush the log.
        Writing and flushing the log can take several milliseconds on a busy disk; the play itself is already
        counted in memory before the gesture starts, so nothing here can make it be sent twice."""
        if self.__dict__.get('_held_events') is not None:
            yield
            return
        stale=self.__dict__.pop('_held_log_error',None)
        if stale is not None:raise stale     # nothing is sent yet: report an earlier log failure now
        self._held_events=(threading.get_ident(),[])
        failed=False
        try:
            yield
        except BaseException:
            failed=True
            raise
        finally:
            _,held=self._held_events
            self._held_events=None
            # A card may already be on its way: a log failure here must neither stop the play being tracked for
            # confirmation nor hide an error from the gesture itself. It is kept and raised after the send.
            first_error=None
            for kind,data in held:
                try:self._write_event(kind,data)
                except Exception as error:     # keep writing the rest; report the first failure
                    if first_error is None:first_error=error
            try:
                log=getattr(self,'log',None)
                if log is not None:log.flush()
            except Exception as error:
                if first_error is None:first_error=error
            if first_error is not None and not failed:self._held_log_error=first_error

    def no_adb(self):
        """True when memory is read from the PC's own RAM (Official PC, or MuMu through its VM process)."""
        return getattr(self,'target_mode','mumu')=='pc' or getattr(self,'host_ram',False)

    @property
    def cycle_seconds(self):
        """Battle loop poll period: an explicit setting, else by observer (cheap host-RAM reads poll faster)."""
        value=self.__dict__.get('_cycle_seconds')
        if value is not None:return value
        # Screen vision decodes a whole frame per read, so it keeps the 50 ms period on every target.
        if getattr(self,'observer_mode','memory')=='vision':return CYCLE_SECONDS
        return HOST_RAM_CYCLE_SECONDS if self.no_adb() else CYCLE_SECONDS

    @cycle_seconds.setter
    def cycle_seconds(self,value):
        self.__dict__['_cycle_seconds']=value

    def fast_io_plan(self):
        """FastIO options for this battle, or None when it must not start. An ADB observer gets its root shell;
        a host-RAM observer reads no game memory through ADB, so it gets only the tap shell and the foreground watcher
        (needed when its taps still go through ADB). Official PC and mouse input on host RAM use no ADB at all."""
        if not getattr(self,'fast_io',True):return None
        vision=getattr(self,'observer_mode','memory')=='vision'
        mouse=getattr(self,'mouse',None)
        if vision and mouse is not None:return None
        adb_observer=not self.no_adb()
        if not adb_observer and not self.host_ram_adb_taps():return None
        return dict(enable_taps=mouse is None,enable_root=adb_observer and not vision)

    def host_ram_adb_taps(self):
        """MuMu read through host RAM while taps still go through ADB (no mouse): the tap shell and the
        foreground watcher are needed even though the observer itself uses no ADB."""
        return (getattr(self,'host_ram',False) and getattr(self,'target_mode','mumu')!='pc'
                and getattr(self,'mouse',None) is None and getattr(getattr(self,'device',None),'require_adb',True))

    def pointer_on_game(self):
        """Cursor-free input: a play is not started while the user's own pointer is on MuMu's display; the decision is
        dropped and the next tick decides afresh, so no stale play is sent and the session goes on."""
        mouse=getattr(self,'mouse',None)
        check=getattr(mouse,'pointer_on_game',None)
        return bool(callable(check) and check() is True)

    def sync_pointer_blocked(self):
        """Report cursor-free pointer blocking transitions so the UI can warn the user immediately."""
        blocked=self.pointer_on_game() if getattr(self,'arm',False) and not getattr(self,'record_only',False) else False
        if blocked!=getattr(self,'_pointer_blocked',False):
            self._pointer_blocked=blocked
            self.event('pointer_on_game',blocked=blocked)
        return blocked

    def unconfirmed_inputs(self):
        """Card plays plus hero-ability presses the game never confirmed this battle (the runaway guard's count)."""
        return getattr(self,'unconfirmed',0)+getattr(self,'abilities_unconfirmed',0)

    def battle_limit_reason(self):
        """Why a battle's backstop ended it (shown to the player; the battle may still be running)."""
        if self.unconfirmed_inputs()>=MAX_UNCONFIRMED_INPUTS:return UNCONFIRMED_LIMIT_MESSAGE
        if getattr(self,'plays',0)>=MAX_BATTLE_INPUTS:return INPUT_LIMIT_MESSAGE
        return MATCH_TIME_LIMIT_MESSAGE

    def stopped_now(self):
        return (self.folder/'STOP').exists() or (Path('runtime')/'STOP-LARRYZERO').exists()

    def guard_policy(self):
        policy=getattr(self,'policy',None)
        if hasattr(policy,'assert_active'):policy.assert_active()

    def snapshot(self,address,*,deadline=None):
        if getattr(self,'observer_mode','memory')=='vision':
            rgb=self.window_capture.grab_rgb()
            # Background OCR thread updates clock & towers off the main loop -> zero OCR stalls.
            snap=self.vision_observer.observe(rgb,read_towers=True,read_ocr=True)
            self.event('observation',snapshot=snap)
            self.note_game_meta(None,snap)
            return snap
        # A reader can straddle one game tick. Retry the READ, never the input.
        # Every accepted read still goes through all identity and timing gates.
        for attempt in range(3):
            try:
                return self._accept_state(self._read_state(address,deadline=deadline))
            except ValueError as ex:
                if str(ex) not in RETRYABLE_READS or attempt==2:raise
                self.event('snapshot_read_retry',reason=str(ex),attempt=attempt+1)

    def _reader_lock(self):
        lock=self.__dict__.get('_reader_lock_obj')
        if lock is None:lock=self.__dict__.setdefault('_reader_lock_obj',threading.Lock())
        return lock

    def _read_state(self,address,*,deadline=None):
        """One raw memory read. Serialized: the pipelined fresh read (FreshReadPrefetch) and the loop never overlap."""
        with self._reader_lock():
            return self.reader.command('state',address,deadline=deadline) if deadline is not None else self.reader.command('state',address)

    def _accept_state(self,snap):
        """Parse a raw read and write its observation line (once per tick), on the loop's thread."""
        schema_id=getattr(getattr(self,'encoder',None),'schema_id',None)
        schema_kw={'schema':schema_id} if schema_id and schema_id!=BASE_SCHEMA else {}
        try:
            s=parse_snapshot(snap,self.reader.own,self.allowed_card_levels,
                             allow_any_deck=getattr(self,'record_only',False) or getattr(self,'any_deck',False),
                             **schema_kw)
        except Exception:
            self.event('observation',snapshot=snap)
            raise
        # One observation line per game tick: the loop polls faster than the game's 50 ms tick, and a
        # repeated read of the same tick holds nothing new for the replay.
        seen=(s.get('world_address'),s.get('tick'),bool(s.get('finalized')))
        if seen!=self.__dict__.get('_last_observation_key'):
            self._last_observation_key=seen
            self.event('observation',snapshot=snap)
        self.note_game_meta(snap,s)
        self.note_ability_skips()
        return s

    def start_fresh_prefetch(self,address,mask):
        """Begin reading the game in the background while a decision that may PLAY or use an ability is in flight.
        None when there is nothing to pipeline (vision, record-only, unarmed, or only WAIT is legal)."""
        self.stop_fresh_prefetch()
        if not getattr(self,'pipeline_fresh_read',True) or not getattr(self,'arm',False) or getattr(self,'record_only',False):
            return None
        if getattr(self,'observer_mode','memory')=='vision' or getattr(self,'reader',None) is None:return None
        # The pipelined read must be exactly what snapshot() would read: not when snapshot() was replaced on this run.
        if 'snapshot' in self.__dict__ or getattr(type(self),'snapshot',None) is not Run.snapshot:return None
        try:
            if not bool(np.asarray(mask,dtype=bool)[1:].any()):return None
        except Exception:
            return None
        self._fresh_prefetch=FreshReadPrefetch(lambda:self._read_state(address))
        return self._fresh_prefetch

    def stop_fresh_prefetch(self,wait=0.0):
        prefetch=self.__dict__.pop('_fresh_prefetch',None)
        if prefetch is not None:prefetch.stop(wait=wait)

    def note_game_meta(self,snap,s):
        """Once per game, at its first accepted read: a 'replay_meta' event with the app's version (window 4
        request 1: meta app_version was null) and whether the combat-state decode is active for this read's game
        build and ABI (request 2: a silent decode failure could not be told from an old client). Every accepted read
        (loop reads, the fresh re-reads before an input and clock-recovery reads alike) also counts extended combat
        states seen and decoded, written to result.json and the 'stopped' event as combat_decode at the end. A decode
        that is on but failing shows as extended_native_rows > 0 with extended_decoded_rows == 0."""
        try:
            self._count_combat_decode(s)
        except Exception:
            pass
        if getattr(self,'game_meta_logged',False):return
        self.game_meta_logged=True
        try:
            from .app_version import app_version
            version=app_version()
        except Exception:
            version=None
        try:
            if snap is None:
                status=dict(active=False,game_build=None,abi=None,extended_states=False,charge_flag=False,
                            reason='screen vision observer (no memory read)')
            else:
                from .combat_fields import decode_status
                status=decode_status(snap.get('game_version',160635010),snap.get('abi'))
            status.update(observer=getattr(self,'observer_mode','memory'),target=getattr(self,'target_mode','mumu'),
                          host_ram=bool(getattr(self,'host_ram',False)),combat_fields=bool(getattr(self,'combat_fields',False)))
        except Exception as error:
            status=dict(active=False,reason='status unavailable: '+type(error).__name__)
        self.combat_decode_status=status
        self.event('replay_meta',app_version=version,tick=s.get('tick') if isinstance(s,dict) else None,combat_decode=status)

    def _count_combat_decode(self,s):
        from .combat_fields import CHARGE_UNITS,STATES
        c=self.__dict__.setdefault('combat_decode_counts',dict(accepted_reads=0,charge_unit_rows=0,charged_rows=0,
                                                                extended_native_rows=0,extended_decoded_rows=0))
        c['accepted_reads']+=1
        for e in s.get('entities') or ():
            native=e.get('native_state')
            if e.get('name') in CHARGE_UNITS:c['charge_unit_rows']+=1
            if e.get('charged'):c['charged_rows']+=1
            if isinstance(native,int) and native>=0 and native not in STATES:
                c['extended_native_rows']+=1
                if e.get('state',-1)!=-1:c['extended_decoded_rows']+=1

    def combat_decode_summary(self):
        status=getattr(self,'combat_decode_status',None)
        counts=getattr(self,'combat_decode_counts',None)
        if status is None and counts is None:return None
        return dict(status or {},**(counts or {}))

    def _capture_screen_file(self,destination):
        if (getattr(self,'observer_mode','memory')=='vision' or self.no_adb()) and getattr(self,'window_capture',None) is not None:
            started=time.monotonic_ns()
            rgb=self.window_capture.grab_rgb()
            ended=time.monotonic_ns()
            destination.parent.mkdir(parents=True,exist_ok=True)
            Image.fromarray(rgb).save(destination,format='PNG')
            record=dict(path=str(destination),width=int(rgb.shape[1]),height=int(rgb.shape[0]),
                        capture_started_ns=started,capture_ended_ns=ended,capture_ms=(ended-started)/1e6,source='window_capture')
            destination.with_suffix('.json').write_text(json.dumps(record,indent=2),encoding='utf-8')
            return record
        return self.device.capture(destination)

    def _capture_start_screen(self,destination):
        """Match-verification capture: (record, rgb). With window capture the checks run on the captured array and
        the PNG + JSON evidence is written in the background (one writer, in order); ADB capture still writes the
        file first and returns rgb None, so callers read the file as before."""
        if (getattr(self,'observer_mode','memory')=='vision' or self.no_adb()) and getattr(self,'window_capture',None) is not None:
            started=time.monotonic_ns()
            rgb=self.window_capture.grab_rgb()
            ended=time.monotonic_ns()
            record=dict(path=str(destination),width=int(rgb.shape[1]),height=int(rgb.shape[0]),
                        capture_started_ns=started,capture_ended_ns=ended,capture_ms=(ended-started)/1e6,source='window_capture')
            save_evidence_png(destination,rgb,record,require_existing_dir=True)
            return record,rgb
        return self.device.capture(destination),None

    def _shadow_compare(self,mem_snap):
        if getattr(self,'observer_mode','memory')!='vision_shadow':return
        if getattr(self,'window_capture',None) is None or getattr(self,'vision_observer',None) is None:return
        if mem_snap['tick']-getattr(self,'last_shadow_tick',-100)<10:return
        self.last_shadow_tick=mem_snap['tick']
        try:
            from .vision_observer import compare_snapshots
            t0=time.monotonic()
            rgb=self.window_capture.grab_rgb()
            vis_snap=self.vision_observer.observe(rgb,read_towers=False)
            metrics=compare_snapshots(mem_snap,vis_snap)
            metrics['latency_ms']=round((time.monotonic()-t0)*1000.0,1)
            self.event('vision_shadow',**metrics)
        except Exception as error:
            self.event('vision_shadow_error',error=str(error))

    def preflight(self):
        self.guard_policy()
        if self.stopped_now() or self.foreground()!=PACKAGE:raise ValueError('Stopped or game lost foreground before matchmaking')
        if getattr(self,'observer_mode','memory')=='vision':
            rgb=self.window_capture.grab_rgb()
            report=dict(observer_mode='vision',frame_shape=list(rgb.shape),detector=bool(self.vision_observer.detector),
                        deck_id=self.deck_id)
            if getattr(self,'mouse',None) is not None:
                report['mouse_viewport']=self.mouse.verify_ready()
            self.save('observer-preflight.json',report);self.event('observer_preflight_passed',**report)
            return report
        if not self.no_adb():
            from .setup_check import verify_observer_files
            verify_observer_files(self.device,self.early_deployments)
        report=self._reader_preflight()
        if getattr(self,'mouse',None) is not None:
            report=dict(report,mouse_viewport=self.mouse.verify_ready())
        self.save('observer-preflight.json',report);self.event('observer_preflight_passed',**report)
        return report

    def _reader_preflight(self):
        """The reader's lobby search. On the PC RAM observer a slow PC's search may run up to about 30 s: Stop ends it
        at once (no input is sent during it), and a search that runs longer than a few seconds logs how far it got."""
        if not self.no_adb():return self.reader.preflight()
        reader=self.reader
        def progress(scanned,planned):
            self.event('observer_search_progress',scanned_mb=int(scanned)//(1024*1024),planned_mb=int(planned)//(1024*1024))
        try:
            reader.abort_check=self.stopped_now;reader.search_progress_cb=progress
        except AttributeError:
            return reader.preflight()
        try:
            return reader.preflight()
        except CommandAborted:
            raise ValueError('Stopped or game lost foreground before matchmaking') from None
        finally:
            try:reader.abort_check=None;reader.search_progress_cb=None
            except AttributeError:pass

    def note_matchmaking_route(self,route,previous_game):
        if route!='play_again' or self.mode not in ('ranked','seasonal') or self.last_tick is not None:
            raise ValueError('Result continuation is unavailable for this controller.')
        if type(previous_game) is not int or previous_game<1:raise ValueError('Missing previous completed game.')
        if getattr(self,'joined_running',False):
            # Play Again after a battle whose mode was never seen in a lobby: still unknown.
            self.event('matchmaking_route_verified',route=route,mode_evidence=self.mode_evidence);return
        self.mode_evidence=dict(source='verified_result_continuation',independently_verified=True,
                                inherited_from='verified_lobby',previous_game=previous_game,route=route)
        manifest=json.loads((self.folder/'manifest.json').read_text(encoding='utf-8'))
        manifest['mode_evidence']=self.mode_evidence;self.save('manifest.json',manifest)
        self.event('matchmaking_route_verified',route=route,mode_evidence=self.mode_evidence)

    def mode_seen_in_lobby(self):
        """The verified lobby was passed before this battle (Play Again was unavailable): restore verified_lobby evidence."""
        was_play_again=(self.mode_evidence or {}).get('source')=='verified_result_continuation'
        if not getattr(self,'joined_running',False) and not was_play_again:return
        self.joined_running=False
        self.mode_evidence=dict(source='verified_lobby',independently_verified=self.mode!='friendly')
        manifest=json.loads((self.folder/'manifest.json').read_text(encoding='utf-8'))
        manifest.update(actual_game_mode=self.mode,mode_evidence=self.mode_evidence);self.save('manifest.json',manifest)
        self.event('mode_verified_in_lobby',mode_evidence=self.mode_evidence)

    def _refresh_host_ram_map(self):
        self._cached_discovery=None
        phys=getattr(self.reader,'phys',None)
        if phys is not None and hasattr(phys,'refresh_regions'):
            try:phys.refresh_regions()
            except Exception:pass
        proc=getattr(self.reader,'proc',None)
        if proc is not None and hasattr(proc,'clear_cache'):
            try:proc.clear_cache()
            except Exception:pass

    def _fallback_host_ram_to_adb(self,reason):
        """Hot-swap a stuck MuMu host-RAM observer to the rooted ADB reader before attach timeout."""
        if not getattr(self,'host_ram',False) or getattr(self,'target_mode','mumu')=='pc':
            return False
        if getattr(self,'_host_ram_fallback_tried',False):
            return False
        self._host_ram_fallback_tried=True
        new_reader=None
        try:
            new_reader=Reader(
                early_deployments=getattr(self,'early_deployments',True),
                combat_fields=getattr(self,'combat_fields',True),
            )
            if getattr(new_reader,'device',None) is not None:
                new_reader.device.verify_calibration()
            new_build=_verify_adb_build_with_auto_heal(new_reader,getattr(self,'early_deployments',True))
        except Exception:
            if new_reader is not None:
                try:new_reader.close()
                except Exception:pass
            return False
        old_reader=self.reader
        host_pid=getattr(getattr(old_reader,'phys',None),'host_pid',None)
        if old_reader is not None:
            try:self._close_reader()
            except Exception:pass
        self.reader=new_reader
        if getattr(new_reader,'device',None) is not None:
            self.device=new_reader.device
        self.host_ram=False
        self._cached_discovery=None
        self.build=new_build
        reason_text=_fallback_reason_text(reason)
        try:
            from .mumu_memory import note_mumu_host_ram_fallback
            note_mumu_host_ram_fallback(getattr(self.device,'index',None),reason_text,pid=host_pid)
        except Exception:
            pass
        self.observer_fallback=reason_text
        self.event('observer_fallback',from_source='windows-pc-host-ram',to_source='mumu-adb-root',reason=reason_text,at='mid_session')
        try:
            manifest=json.loads((self.folder/'manifest.json').read_text(encoding='utf-8'))
            manifest.update(source='mumu rooted adb fallback ('+reason_text+')');self.save('manifest.json',manifest)
        except Exception:
            pass
        return True

    def _vision_deck_check(self,rgb,now=None,confident=0):
        """Screen vision: raise the same "hand does not match the selected deck" error memory reading gives.

        Vision reads no deck, and its hand reader knows only the selected deck's cards, so a battle with another
        deck used to wait silently. Here every other known card is compared too (VisualHudReader.off_deck_probe).
        Conservative so a correct-deck battle is never stopped or delayed: a frame counts only with two off-deck
        slots, or one very clear one while the hand reader is not confident about three slots (confident: the
        number of hand slots it read confidently); it takes VISION_OFF_DECK_FRAMES such frames in a row over at
        least VISION_OFF_DECK_SECONDS, and any frame without that evidence clears the count. While counting, the
        battle is not attached yet."""
        probe_fn=getattr(getattr(self.vision_observer,'hud',None),'off_deck_probe',None)
        if probe_fn is None:return
        try:
            probe=probe_fn(rgb)
            ev=[s for s in probe.get('slots') or [] if s.get('evidence')]
            strong=bool(probe.get('available')) and (len(ev)>=2 or (confident<3 and any(
                s['off_score']>=VISION_OFF_DECK_CLEAR_SCORE and s['margin']>=VISION_OFF_DECK_CLEAR_MARGIN for s in ev)))
            cards={int(s['off_card_id']) for s in ev}
        except Exception as error:   # never block a battle on a probe fault
            self.vision_off_deck_reads=None
            self.event('vision_off_deck_error',error=str(error));return
        if not strong:
            self.vision_off_deck_reads=None;return
        now=time.monotonic() if now is None else now
        prev=self.__dict__.get('vision_off_deck_reads')
        if prev is None or now-prev['last']>VISION_OFF_DECK_GAP_SECONDS:
            prev=dict(first=now,count=0,cards=[])
        reads=dict(first=prev['first'],last=now,count=prev['count']+1,cards=sorted(set(prev['cards'])|cards))
        self.vision_off_deck_reads=reads
        self.event('vision_off_deck',count=reads['count'],slots=ev,deck_id=self.deck_id)
        if reads['count']>=VISION_OFF_DECK_FRAMES and now-reads['first']>=VISION_OFF_DECK_SECONDS:
            self.save('hand-rejection.json',dict(observer_mode='vision',deck_id=self.deck_id,off_deck_cards=reads['cards'],probe=probe))
            raise DeckMismatchError('The visible hand does not match the selected deck. Select the same deck in Play and Clash Royale before starting.')
        raise ValueError('Checking the visible hand against the selected deck (screen vision)')

    def find_match(self,*,deadline=None):
        if getattr(self,'observer_mode','memory')=='vision':
            rgb=self.window_capture.grab_rgb()
            hud=self.vision_observer.hud.read(rgb,read_towers=False,read_ocr=False)
            confident=sum(1 for c in (hud.get('hand') or []) if c.get('confident'))
            if not self.vision_observer.is_battle_hud(rgb,hud):
                self.vision_off_deck_reads=None
                raise ValueError('Waiting for visible Clash Royale battle screen (screen vision)')
            self._vision_deck_check(rgb,confident=confident)
            if confident<2:
                raise ValueError('Waiting for visible Clash Royale battle screen (screen vision)')
            start_png=self.folder/'start-screen.png'
            now_ns=time.monotonic_ns()
            save_evidence_png(start_png,rgb,dict(path=str(start_png),width=int(rgb.shape[1]),height=int(rgb.shape[0]),
                capture_started_ns=now_ns,capture_ended_ns=now_ns,capture_ms=0.0,source='window_capture'),require_existing_dir=True)
            score=practice_header(rgb)
            if score>=.97:raise ValueError('This is a training screen. Start a friendly battle with a friend yourself.')
            s=self.vision_observer.observe(rgb,read_towers=True)
            seen=[s['deck'][i]['card_id'] for i in s['hand_slots']]
            self.save('hand-verification.json',dict(own=1,cards=hud.get('hand'),practice_header_score=score,observer_mode='vision'))
            self.event('match_verified',requested_mode=self.mode,mode_evidence=self.mode_evidence,own=1,tick=s['tick'],hand=seen,
                       deck_levels=s['deck_levels'],practice_header_score=score,observer_mode='vision')
            return 'vision'
        cached=getattr(self,'_cached_discovery',None)
        if cached is not None and getattr(self,'exclude_world_address',None) is not None and cached.get('address')==self.exclude_world_address:
            cached=None;self._cached_discovery=None

        def probe_discovered(discovered):
            root=discovered['address'];candidates=[];reasons=[];unlisted=[];live_unfinalized=False;last_snap=None;last_live_snap=None
            if getattr(self,'exclude_world_address',None) is not None and root==self.exclude_world_address:
                return root,candidates,reasons,unlisted,False,None,None
            for own in (1,0):
                self.reader.own=own
                snap=None;s=None;last_err=None
                for attempt in range(4):
                    snap=self.reader.command('state',root,deadline=deadline)
                    last_snap=snap
                    try:
                        schema_id=getattr(getattr(self,'encoder',None),'schema_id',None)
                        schema_kw={'schema':schema_id} if schema_id and schema_id!=BASE_SCHEMA else {}
                        s=parse_snapshot(snap,own,self.allowed_card_levels,allow_any_deck=allow_any,**schema_kw)
                        last_err=None
                        break
                    except ValueError as ex:
                        last_err=ex
                        if str(ex) not in RETRYABLE_READS or attempt==3 or (deadline is not None and time.monotonic()>=deadline):
                            break
                        time.sleep(.03)
                if isinstance(snap,dict) and isinstance(snap.get('rows'),list):
                    w_rows=[r for r in snap['rows'] if isinstance(r,dict) and r.get('kind')=='world']
                    st_rows=[r for r in snap['rows'] if isinstance(r,dict) and r.get('kind')=='state' and type(r.get('tick')) is int]
                    if w_rows and st_rows and any(r.get('finalized_candidate')==0 for r in w_rows) and any(0<=r['tick']<6600 for r in st_rows):
                        live_unfinalized=True;last_live_snap=snap
                if last_err is not None:
                    reasons.append(f'seat {own}: {last_err}')
                    full_deck=raw_full_deck(snap,own)
                    if full_deck:unlisted.append((own,snap,full_deck))
                    continue
                if not s['finalized'] and 0<=s['tick']<6600:
                    live_unfinalized=True;last_live_snap=snap
                if s['finalized'] or not 80<s['tick']<6600:
                    reasons.append(f'seat {own}: tick {s["tick"]}, finalized {s["finalized"]}')
                    full_deck=raw_full_deck(snap,own)
                    if full_deck:unlisted.append((own,snap,full_deck))
                    continue
                candidates.append((own,snap,s))
            return root,candidates,reasons,unlisted,live_unfinalized,last_snap,last_live_snap

        allow_any=getattr(self,'record_only',False) or getattr(self,'any_deck',False)
        discovered=None;root=None;candidates=[];reasons=[];unlisted=[];live_unfinalized=False;snap=None;last_live_snap=None
        if cached is not None:
            try:
                discovered=cached
                root,candidates,reasons,unlisted,live_unfinalized,snap,last_live_snap=probe_discovered(discovered)
                if not live_unfinalized:
                    self._cached_discovery=None;discovered=None
            except (ValueError,RuntimeError):
                self._cached_discovery=None;discovered=None
        if discovered is None:
            discovered=self.reader.discover(deadline=deadline)
            # The searches may have used up the attempt (a busy PC): the state reads that verify the battle still get a
            # short, finite time of their own instead of failing the whole discovery for lack of it. This can run a few
            # seconds past the arena grace; the loop's next pass stops the session then.
            # Time only: every read below still goes through the same parsing, seat and deck checks.
            if deadline is not None:deadline=max(deadline,time.monotonic()+POST_DISCOVERY_READ_SECONDS)
            # Determine local seat from the calibrated deck AND the actual visible
            # hand. Never feed the other player's private state to the policy.
            root=discovered['address']
            if getattr(self,'exclude_world_address',None) is not None and root==self.exclude_world_address:
                self._cached_discovery=None
                raise ValueError('Waiting for next battle')
            root,candidates,reasons,unlisted,live_unfinalized,snap,last_live_snap=probe_discovered(discovered)
        # Keep the live battle root across early-tick (tick <= 80) or transient retries so we
        # poll state directly (~10 ms) instead of repeating full multi-second heap scans.
        self._cached_discovery=discovered if live_unfinalized else None
        reports=getattr(self.reader,'discovery_report',None)
        if isinstance(reports,dict) and last_live_snap is not None:
            reports['state']=last_live_snap
        if getattr(self,'any_deck',False) and len(candidates)!=1:
            self.mirror_seat_reads=(None,0)      # an unclear read breaks the run of agreeing reads
        if not candidates:
            # Neither seat holds a deck LarryZero can play, in a battle already under way: say so at once
            # (twice in a row, so one torn read cannot stop a session) instead of idling to the attach timeout.
            deck_only=(len(reasons)==2
                       and any('Unsupported eight-card combination' in r for r in reasons)
                       and all(('Unsupported eight-card combination' in r or 'Deck not calibrated' in r) for r in reasons))
            rows=snap.get('rows') if deck_only and isinstance(snap,dict) else None
            ticks=[r.get('tick') for r in rows if isinstance(r,dict) and r.get('kind')=='state'] if isinstance(rows,list) else []
            fresh=bool(ticks) and type(ticks[0]) is int and 80<ticks[0]<6600
            streak=self.__dict__.get('unplayable_deck_reads',(None,0))
            streak=(root,streak[1]+1) if fresh and deck_only and streak[0]==root else ((root,1) if fresh and deck_only else (None,0))
            self.unplayable_deck_reads=streak
            if not allow_any and streak[1]>=2:raise DeckMismatchError(UNPLAYABLE_DECK)
            raise ValueError('Waiting for fresh calibrated battle: '+'; '.join(reasons))
        if getattr(self,'any_deck',False) and len(candidates)!=1:
            # The game holds the full eight-card deck of this side only (the opponent's cards stay unknown until
            # played, also in a mirror). Two full decks would mean the seat cannot be told: never guess.
            raise ValueError('Both sides read as full decks; your side cannot be identified')
        if getattr(self,'record_only',False):
            hand=[];score=0.0
            try:
                start_png=self.folder/'start-screen.png'
                _,start_rgb=self._capture_start_screen(start_png)
                start_screen=start_png if start_rgb is None else start_rgb
                hand=identify(start_screen)
                score=practice_header(start_screen)
            except Exception:pass
            seen=[c['card_id'] for c in hand]
            if len(candidates)>1 and hand:
                confident=[(i,c['card_id']) for i,c in enumerate(hand) if c.get('confident')]
                if confident:
                    scored=[(sum(c[2]['deck'][c[2]['hand_slots'][i]]['card_id']==cid for i,cid in confident),c) for c in candidates]
                    best=max(sc for sc,_ in scored)
                    top=[c for sc,c in scored if sc==best]
                    if best>0 and len(top)==1:candidates=top
            if len(candidates)>1:
                own1=[c for c in candidates if c[0]==1]
                candidates=own1 if len(own1)==1 else [candidates[0]]
            own,snap,s=candidates[0];self.reader.own=own;discovered['state']=snap
            self.last_world_address=root
            discovered.pop('world',None);discovered.pop('scan',None)
            self.save('discovery.json',discovered);self.save('hand-verification.json',dict(own=own,cards=hand,practice_header_score=score,record_only=True))
            self.event('match_verified',requested_mode=self.mode,mode_evidence=self.mode_evidence,own=own,tick=s['tick'],hand=seen,deck_levels=s['deck_levels'],practice_header_score=score,record_only=True)
            self._cached_discovery=None
            return root
        full=candidates+[u for u in unlisted if all(u[0]!=c[0] for c in candidates)]
        if self.deck_id is not None:
            from .deck_catalog import DECK_CATALOG
            entry=DECK_CATALOG.get(self.deck_id)
            expected_ids=set(entry[2]) if entry else None
            if self.deck_id.startswith('custom-'):
                mine=[c for c in candidates if {card['card_id'] for card in c[2]['deck']}==expected_ids]
            else:
                mine=[c for c in candidates if c[2]['deck_name']==self.deck_id
                      or (expected_ids and {card['card_id'] for card in c[2]['deck']}==expected_ids)]
            if not mine:
                self._cached_discovery=None
                raise DeckMismatchError('Neither side plays the selected deck ('+(entry[0] if entry else self.deck_id)+'). Use the same deck in Clash Royale, or choose the deck you play on the Decks page, then start again.')
            candidates=mine
        start_png=self.folder/'start-screen.png'
        verify_ns=[time.perf_counter_ns()]
        _,start_rgb=self._capture_start_screen(start_png)
        start_screen=start_png if start_rgb is None else start_rgb
        verify_ns.append(time.perf_counter_ns())
        hand=identify(start_screen)
        verify_ns.append(time.perf_counter_ns())
        seen=[c['card_id'] for c in hand]
        if self.deck_id is not None and len(candidates)==1 and len(full)>1:
            # J-105 (Astra P1 a): both seats read as full decks and one of them holds the selected deck. Normally only
            # this side's deck is known (the opponent's cards stay unknown until played: 127 of 127 recorded attach
            # waits), so the deck tells the seats apart; here it does not, the opponent may hold the selected deck.
            # The visible hand has to prove the seat: a confidently recognised card in its slot, none against it, and
            # the other full deck contradicted. Otherwise read again, with inputs off.
            known=[(i,c['card_id']) for i,c in enumerate(hand) if c.get('confident')]
            # A seat whose hand slots could not be read cannot be contradicted: it counts as agreeing.
            agree=lambda st:[st['hand_slots'] is None or st['deck'][st['hand_slots'][i]]['card_id']==card for i,card in known]
            chosen=agree(candidates[0][2])
            others=[agree(c[2]) for c in full if c[0]!=candidates[0][0]]
            # A card against the selected deck's seat stops below (deck mismatch), as with one full deck.
            if all(chosen) and not (known and all(not all(o) for o in others)):
                self.save('hand-rejection.json',hand)
                raise ValueError('Both sides read as full decks; the visible hand does not yet prove which side is yours. Reading again')
        if getattr(self,'any_deck',False):
            # One seat read as a full deck, which may still be the other side when this side's read failed once.
            # No confidently recognised hand card may differ (the recogniser knows few cards, so an empty match
            # is allowed), and the same seat must be the only full deck on two reads in a row.
            chosen=candidates[0][2]
            known=[(i,c['card_id']) for i,c in enumerate(hand) if c.get('confident')]
            if any(chosen['deck'][chosen['hand_slots'][i]]['card_id']!=card for i,card in known):
                self.mirror_seat_reads=(None,0)
                self.save('hand-rejection.json',hand)
                raise ValueError('The visible hand does not match the side read as yours (mirror); reading again')
            seat=(root,candidates[0][0])
            previous=self.__dict__.get('mirror_seat_reads',(None,0))
            self.mirror_seat_reads=(seat,previous[1]+1 if previous[0]==seat else 1)
            if self.mirror_seat_reads[1]<2:
                raise ValueError('Mirror: reading your side once more to be sure')
        if self.deck_id is not None and len(candidates)==1:
            # A deck choice alone must not override a contradictory visible
            # hand (for example, the opponent plays our old selected deck).
            chosen=candidates[0][2]
            known=[(i,c['card_id']) for i,c in enumerate(hand) if c['confident']]
            if any(chosen['deck'][chosen['hand_slots'][i]]['card_id']!=card for i,card in known):
                raise DeckMismatchError('The visible hand does not match the selected deck. Select the same deck in Play and Clash Royale before starting.')
        if (len(candidates)>1 or self.deck_id is None) and not getattr(self,'any_deck',False):
            # Both sides play the chosen deck (a mirror), or no deck was chosen: the visible hand decides.
            if not all(c['confident'] for c in hand):
                self.save('hand-rejection.json',hand)
                raise ValueError('Visible hand still loading or unrecognized: '+str([round(c['score'],3) for c in hand]))
            candidates=[c for c in candidates if [c[2]['deck'][i]['card_id'] for i in c[2]['hand_slots']]==seen]
        if len(candidates)!=1:raise ValueError('Visible hand does not uniquely identify local seat')
        own,snap,s=candidates[0]
        self.check_battle_deck(s)
        self.reader.own=own;discovered['state']=snap
        # Discard candidate snapshots for other seats before saving evidence.
        discovered.pop('world',None);discovered.pop('scan',None)
        score=practice_header(start_screen)
        if score>=.97:raise ValueError('This is a training screen. Start a friendly battle with a friend yourself.')
        verify_ns.append(time.perf_counter_ns())
        ms=lambda a,b:round((verify_ns[b]-verify_ns[a])/1e6,2)
        timing=dict(capture_ms=ms(0,1),identify_ms=ms(1,2),checks_ms=ms(2,3),total_ms=ms(0,3),from_memory=start_rgb is not None)
        self.save('discovery.json',discovered);self.save('hand-verification.json',dict(own=own,cards=hand,practice_header_score=score,timing=timing))
        self.event('match_verified',requested_mode=self.mode,mode_evidence=self.mode_evidence,own=own,tick=s['tick'],hand=seen,deck_levels=s['deck_levels'],practice_header_score=score)
        if getattr(self,'observer_mode','memory')=='vision_shadow' and getattr(self,'vision_observer',None) is None and s.get('deck_name'):
            try:
                from .vision_observer import create_vision_observer
                self.vision_observer=create_vision_observer(s['deck_name'],require_detector=False)
            except Exception as error:
                self.event('vision_shadow_error',error=str(error))
        self._cached_discovery=None
        return root

    def check_battle_deck(self,s):
        """The deck seen in the battle, before inputs are armed: LarryZero must be able to read it to the end (one
        rule with the deck lists, deck_catalog.playability), and a session given deck_slots needs exactly that
        Evo/Hero setup. A card with no Evolution in this game data plays the same in an Evo slot, so 0 and 1 are
        one setup for it."""
        from .deck_catalog import playability
        from .memory_policy import CARDS
        ids=[c['card_id'] for c in s['deck']]
        forms=[(c.get('slot_words') or (0,0))[1] for c in s['deck']]
        problem=playability(ids,forms)
        if problem:raise DeckMismatchError(f'LarryZero cannot play the deck in this battle: {problem}.')
        expected=getattr(self,'deck_slots',None)
        if expected:
            same=lambda cid,a,b:a==b or (a in (0,1) and b in (0,1) and CARDS.get(cid,('',0,0))[2]<=0)
            if set(expected)!=set(ids) or not all(same(cid,form,expected[cid]) for cid,form in zip(ids,forms)):
                label={0:'normal',1:'Evo',2:'Hero'}
                wrong=', '.join(f"{CARDS.get(cid,(str(cid),))[0]} is {label.get(form,form)}, not {label.get(expected.get(cid),'in the deck')}"
                                for cid,form in zip(ids,forms) if cid not in expected or not same(cid,form,expected[cid]))
                raise DeckMismatchError(f'The Evo and Hero slots in this battle are not the selected setup ({wrong}). Set the slots in Clash Royale before starting.')
        self.observed_deck_slots=[[int(cid),int(form)] for cid,form in zip(ids,forms)]

    # -- quick I/O -----------------------------------------------------------------------------
    def foreground(self):
        if getattr(self,'record_only',False) and self.no_adb():
            return PACKAGE
        if (getattr(self,'observer_mode','memory')=='vision' or self.no_adb()) and getattr(self,'mouse',None) is not None and not getattr(self.device,'require_adb',True):
            try:
                self.mouse.verify_ready()
                return PACKAGE
            except Exception:
                return None
        return self.fast.foreground_package() if self.fast is not None else self.device.foreground_package()

    def tap(self,x,y,*,relaxed=None,urgent=False,before_click=None):
        self.guard_policy()
        if self.stopped_now():raise ValueError('STOP requested before tap')
        if getattr(self,'mouse',None) is not None:
            if urgent:return self.mouse.tap(x,y,urgent=True)
            if before_click is not None and not _accepts_before_click(self.mouse.tap):
                before_click();before_click=None
            kwargs={}
            if relaxed is not None:kwargs['relaxed']=relaxed
            if before_click is not None:kwargs['before_click']=before_click
            return self.mouse.tap(x,y,**kwargs)
        if before_click is not None:before_click()
        touch=self.__dict__.get('touch_taps')
        if touch is not None:
            channel=self._touch_tap(touch,x,y)
            if channel is not None:return channel
        if self.fast is not None:
            self._fast_tap_pending=True
            return self.fast.tap(x,y)
        press=self.held_tap_ms()
        if press:self.device.call('shell','input','swipe',str(int(x)),str(int(y)),str(int(x)),str(int(y)),str(press));return 'one-off'
        self.device.call('shell','input','tap',str(int(x)),str(int(y)));return 'one-off'

    def _touch_tap(self,touch,x,y):
        """One tap on the persistent touch helper (at least held_tap_ms() on HELD_TAP_EMULATORS, else TOUCH_TAP_HOLD_MS),
        or None to send it the usual way. A failure stops the helper for this battle. Sending that same tap again by
        `input` is safe: if the failed tap did land, a second tap on the card deselects it (the arena tap then casts
        nothing) and a second arena tap has no card."""
        xi,yi=int(x),int(y)
        if not (0<=xi<1080 and 0<=yi<1920):return None
        if self.__dict__.pop('_fast_tap_pending',False) and self.fast is not None:
            try:self.fast.drain()
            except Exception:pass
        try:
            if not touch.usable():raise ValueError('Touch helper is not running')
            return touch.tap((xi,yi),hold_ms=max(TOUCH_TAP_HOLD_MS,self.held_tap_ms()))
        except Exception as error:
            self._lose_touch_taps(error)
            return None

    def _touch_lock(self):
        lock=self.__dict__.get('_touch_lock_obj')
        if lock is None:lock=self.__dict__.setdefault('_touch_lock_obj',threading.Lock())
        return lock

    def _lose_touch_taps(self,error):
        with self._touch_lock():
            touch=self.__dict__.pop('touch_taps',None)
        if touch is None:return
        self.event('touch_taps_disabled',reason=str(error)[:300] or type(error).__name__)
        # Closing waits for the helper to exit: never on the play's critical path.
        threading.Thread(target=self._close_quietly,args=(touch,),daemon=True,name='touch-taps-close').start()

    @staticmethod
    def _close_quietly(touch):
        try:touch.close()
        except Exception:pass

    def open_touch_taps(self,factory=None,background=True):
        """Start the touch helper for adb taps off the play loop; until it is ready taps go the usual way."""
        def start():
            try:
                if factory is not None:stream=factory()
                else:
                    from .touch_stream import TouchStream
                    stream=TouchStream(self.device)
            except Exception as error:
                self.event('touch_taps_unavailable',reason=str(error)[:300] or type(error).__name__)
                return
            with self._touch_lock():
                closing=self.__dict__.get('_touch_closing',False)
                if not closing:self.touch_taps=stream
            if closing:self._close_quietly(stream)
            else:self.event('touch_taps_ready',hold_ms=TOUCH_TAP_HOLD_MS)
        self.__dict__['_touch_closing']=False
        if background:threading.Thread(target=start,daemon=True,name='touch-taps-open').start()
        else:start()

    def close_touch_taps(self):
        with self._touch_lock():
            self.__dict__['_touch_closing']=True
            touch=self.__dict__.pop('touch_taps',None)
        if touch is not None:self._close_quietly(touch)

    def adb_drag(self,x,y,tx,ty):
        """One synchronous adb drag from a hand card onto the arena (the fast-tap fallback)."""
        self.guard_policy()
        if self.stopped_now():raise ValueError('STOP requested before drag')
        fast=getattr(self,'fast',None)
        if fast is not None and hasattr(fast,'swipe'):return fast.swipe(x,y,tx,ty,ADB_DRAG_MS)
        self.device.call('shell','input','swipe',str(int(x)),str(int(y)),str(int(tx)),str(int(ty)),str(ADB_DRAG_MS))
        return 'one-off'

    def _grab_queue_rgb(self):
        wc=getattr(self,'window_capture',None)
        if wc is not None:
            return wc.grab_rgb()
        path=self.folder/'queue-tip-screen.png'
        self._capture_screen_file(path)
        with Image.open(path) as image:
            return image.convert('RGB')

    def _wait_with_queue_tips(self,tips,wait_seconds,*,initial_rgb=None):
        end=time.monotonic()+wait_seconds
        rgb=initial_rgb
        fast_capture=getattr(self,'window_capture',None) is not None
        last_adb_grab=-100.
        for _ in range(8):
            if self.stopped_now():
                return
            now=time.monotonic()
            if rgb is None:
                if not fast_capture:
                    need_adb=(tips.seen_at is None or tips.last_panel is not None or tips.due(now))
                    if not need_adb or now-last_adb_grab<0.35:
                        break
                    last_adb_grab=now
                try:
                    rgb=self._grab_queue_rgb()
                except Exception:
                    tips.lost_panel()
                    break
            now=time.monotonic()
            try:
                if battle_hud_rgb(rgb):
                    tips.lost_panel()
                    return
                panel=find_tip_panel(rgb)
            except Exception:
                tips.lost_panel()
                break
            rgb=None
            if panel is None:
                tips.lost_panel()
                break
            self._searching_seen_at=now
            settled=tips.saw_panel(now,panel)
            if settled and tips.due(now):
                if self.stopped_now():
                    return
                if self.pointer_on_game() or self.foreground()!=PACKAGE:
                    tips.skipped(now)
                    break
                pt=tips.point(panel)
                if pt is None:
                    tips.skipped(now)
                    break
                def _verify_before_click(expected=panel):
                    if self.stopped_now() or self.pointer_on_game() or self.foreground()!=PACKAGE:
                        raise _QueueTipAborted()
                    try:fresh=self._grab_queue_rgb()
                    except Exception as err:raise _QueueTipAborted() from err
                    if battle_hud_rgb(fresh) or not tips.panels_match(expected,find_tip_panel(fresh)):
                        raise _QueueTipAborted()
                try:
                    self.tap(pt[0],pt[1],relaxed=True,before_click=_verify_before_click)
                except _QueueTipAborted:
                    tips.lost_panel()
                    return
                except Exception as err:
                    from .access_client import AccessError
                    if isinstance(err,AccessError) or 'stop requested' in str(err).lower():
                        raise
                    tips.skipped(time.monotonic())
                    self.event('queue_tip_skipped',reason=str(err))
                    break
                tapped_at=time.monotonic()
                tips.tapped(pt,tapped_at)
                self.event('queue_tip_tapped',x=pt[0],y=pt[1],queue_taps=tips.queue_taps,total_taps=tips.taps)
                if tips.next_at is not None and tips.queue_taps<tips.queue_cap and tips.next_at<end:
                    delay=max(0.0,tips.next_at-time.monotonic())
                    if delay>0:time.sleep(delay)
                    continue
                break
            if not settled:
                next_wake=now+0.25
            elif tips.next_at is not None and tips.queue_taps<tips.queue_cap:
                next_wake=tips.next_at
            else:
                break
            if next_wake<end:
                delay=max(0.0,next_wake-time.monotonic())
                if delay>0:time.sleep(delay)
                continue
            break
        remaining=end-time.monotonic()
        if remaining>0 and not self.stopped_now():
            time.sleep(remaining)

    def guard_gesture(self):
        self.guard_policy()
        if self.stopped_now() or self.foreground()!=PACKAGE:raise ValueError('Stopped or game lost foreground during card preview')

    def unknown_selection(self):
        return bool(getattr(self,'selection_uncertain',False) or
                    getattr(getattr(self,'drag',None),'selection_uncertain',False) or
                    getattr(getattr(self,'gestures',None),'selection_uncertain',False))

    def selection_restored(self):
        self.selection_uncertain=False
        for subject in (getattr(self,'drag',None),getattr(self,'gestures',None)):
            if subject is not None:subject.selection_uncertain=False

    def waiting_plays(self,s):
        """Live plays remain outstanding until acknowledged and their hand settles."""
        self.waiting=[w for w in self.waiting if not w.get('late') and
                      (not w.get('confirmed') or w.get('settling'))]
        return self.waiting

    def recover_clock(self,address,state):
        """Retry only reads from this battle; require two progressing reads before input."""
        deadline=self.last_advance+CLOCK_PAUSE_TIMEOUT_SECONDS
        tick=state['tick'];progress=0;progress_at=None
        self.event('clock_paused',tick=tick,waited_seconds=time.monotonic()-self.last_advance)
        self.event('attachment_attention',stage='recovering',message='The game clock paused. AI inputs are paused while LarryZero waits for fresh game updates.')
        while time.monotonic()<deadline:
            self.guard_policy()
            if self.stopped_now():raise ValueError('STOP requested during clock recovery')
            if self.foreground()!=PACKAGE:raise ValueError('Game lost foreground during clock recovery')
            time.sleep(min(.1,max(0,deadline-time.monotonic())))
            try:fresh=self.snapshot(address,deadline=deadline)
            except (TimeoutError,subprocess.TimeoutExpired):break
            except ValueError as error:
                if str(error) not in RETRYABLE_READS:raise
                self.event('clock_recovery_read_retry',reason=str(error));continue
            now=time.monotonic()
            if fresh['tick']<tick:raise ValueError('Clock moved backward during recovery')
            if fresh['finalized']:
                self.event('clock_resumed',tick=fresh['tick'],finalized=True)
                return fresh
            if now>=deadline:break
            if fresh['tick']>tick:
                progress=progress+1 if progress_at is not None and now-progress_at<=1 else 1
                tick=fresh['tick'];progress_at=now
                if progress>=2:
                    self.last_advance=now
                    self.event('clock_resumed',tick=tick,finalized=False)
                    return fresh
        self.event('clock_recovery_timeout',tick=tick,timeout_seconds=CLOCK_PAUSE_TIMEOUT_SECONDS)
        return None

    def run(self,on_ready=None):
        start=time.monotonic();reason='waiting timeout';address=None;waiting_reason='No verified arena was found.'
        capture_pool=None
        capture_future=None
        try:
            self.guard_policy()
            if self.arm and self.mode!='friendly' and on_ready is None:raise ValueError('Automatic play requires a verified lobby controller.')
            if on_ready is not None:on_ready()
            # The attempt must hold the searches it makes (a busy PC's search needs 8 to 14 s; a fixed 6 s on the ADB path
            # killed it every game). It is an upper bound: a normal attach ends in about a second.
            arena_grace=14 if self.no_adb() else ARENA_GRACE_SECONDS
            # PC RAM observer on a slow PC: its attempt (and so the grace) is sized from its own measured search pace.
            if self.no_adb():arena_grace=max(arena_grace,host_ram_attempt_seconds(getattr(self,'reader',None))+4)
            # A reader whose searches already ran out of time this session (earlier game or lobby check) starts patient.
            slow_pc=bool(getattr(getattr(self,'reader',None),'slow_scan_seen',False)) and not self.no_adb()
            if slow_pc:arena_grace=max(arena_grace,SLOW_ARENA_GRACE_SECONDS)
            start=time.monotonic();watch=AttachmentWatch(start,grace_seconds=arena_grace);last_attachment_screen=-100.;record_only=getattr(self,'record_only',False)
            attempt_n=0
            self._searching_seen_at=None;queue_signal_at=[None];battle_seen_at=[None]
            # The session lowers it for a limited free-play turn (FREE_SEARCHING_MAX_WAIT_SECONDS).
            searching_max=getattr(self,'searching_max_wait_seconds',None) or SEARCHING_MAX_WAIT_SECONDS
            def still_searching(now):
                # The game's own "Searching for opponent" screen was on a recent frame: the queue is running
                # (long Grand Challenge or high-trophy queues), so the AI keeps waiting instead of stopping
                # while the game goes on to find a battle without it.
                seen=getattr(self,'_searching_seen_at',None)
                return seen is not None and watch.arena_at is None and now-seen<=SEARCHING_FRESH_SECONDS
            def keep_waiting():
                if record_only:return True
                now=time.monotonic();elapsed=now-start
                if elapsed<(300 if self.mode=='friendly' else MATCH_WAIT_SECONDS):return True
                # A battle already on screen is never given up by these timers (that stop left the match running with
                # no AI): the arena grace at the top of the loop ends an attach that cannot read it, with its own message.
                if watch.arena_at is not None:return True
                if self.mode=='friendly':return False
                # A battle seen loading (a sign the queue just ended) gets its time to reach the arena, even past the
                # wait limit; bounded so a stale loading read cannot hold the wait open (without a searching screen, the
                # Battle press that started nothing still reaches its lobby retry soon).
                seen=getattr(self,'_searching_seen_at',None)
                if battle_seen_at[0] is not None and now-battle_seen_at[0]<=QUEUE_ATTACH_SECONDS \
                        and elapsed<(searching_max if seen is not None else MATCH_WAIT_SECONDS)+LOADING_EXTRA_SECONDS:return True
                if elapsed>=searching_max:return False
                # A long queue: keep waiting while the game still searches, then through loading and attach
                # (a failed attach in a visible arena still ends via the arena grace below).
                seen=getattr(self,'_searching_seen_at',None)
                if seen is None:return False
                last=max(seen,queue_signal_at[0] if queue_signal_at[0] is not None else seen)
                return now-last<=QUEUE_ATTACH_SECONDS
            tips=getattr(self,'queue_tips',None)
            if tips is not None and (not self.arm or record_only or self.mode=='friendly'):
                tips=None
            if tips is not None:
                tips.begin_queue()
            host_ram_bad_reads=0;host_ram_refreshed=False
            # While an attempt's helper runs (a busy PC: up to 30 s) the reader asks this about every 0.2 s: True kills the
            # helper at once. Stop must not wait out the attempt. It only reads a flag (never blocks): the screen is looked at
            # by one background capture at a time, so a visible arena is noticed while the attempt runs, not after it ends,
            # and the arena grace counts from when the arena appeared.
            arena_hint=[None];attempt_clock=[None];attach_over=[False];hint_thread=[None];hint_started_at=[-100.]
            armed_readers=[];self._attach_armed=armed_readers   # every reader this loop set its stop check on (a fallback swaps them)
            def hint_capture(started):
                try:
                    # The arena time is when the capture came back (the screenshot is taken at its end; the capture first asks
                    # MuMu for its state, which on a slow PC takes seconds), so the grace never starts before the arena was seen.
                    path=self.folder/'attachment-hint.png';self._capture_screen_file(path);seen=time.monotonic()
                    if not attach_over[0] and battle_hud(path):arena_hint[0]=seen
                except Exception:pass   # a best-effort look: never lets a screenshot problem reach the attach
            def attach_abort():
                if attach_over[0]:return False
                if self.stopped_now():return True
                if record_only or watch.arena_at is not None or arena_hint[0] is not None:return False
                now=time.monotonic()
                # Not for a quick attach (the first seconds), one capture at a time, one every 2 s at most.
                if attempt_clock[0] is not None and now-attempt_clock[0]>=3 and now-hint_started_at[0]>=2 \
                        and (hint_thread[0] is None or not hint_thread[0].is_alive()):
                    hint_started_at[0]=now
                    hint_thread[0]=threading.Thread(target=hint_capture,args=(now,),daemon=True,name='attach-screen-hint')
                    hint_thread[0].start()
                return False
            HOST_RAM_RECOVERY_HINTS=('Battle towers not ready','Object vector changed during read','Native observation was incomplete','Snapshot crossed simulation tick')
            print('LarryZero ready for '+self.mode+'. STOP cancels.',flush=True)
            while keep_waiting() and not self.stopped_now():
                self.guard_policy()
                if not record_only and watch.arena_at is not None and time.monotonic()-watch.arena_at>=arena_grace:
                    return self._wait_ended(self._finish(attach_failure_message(waiting_reason,self.mac_root_memory(),arena_seen=True),terminal=True),
                                            waiting_reason,start,arena_seen=True)
                if getattr(self,'reader',None) is not None:
                    try:
                        # asked again each pass: a host-RAM fallback swaps the reader. The PC RAM observer only needs Stop
                        # (its long searches run in this process; no helper or screen look to start).
                        self.reader.abort_check=self.stopped_now if self.no_adb() else attach_abort
                        if not any(x is self.reader for x in armed_readers):armed_readers.append(self.reader)
                    except AttributeError:pass
                try:
                    attempt_started=time.monotonic();attempt_n+=1;attempt_clock[0]=attempt_started
                    # Host RAM keeps its 10 s (its fallback to ADB follows the grace); asked on every pass, because that
                    # fallback switches the reader to ADB in the middle of the loop.
                    if self.no_adb():
                        host_attempt=host_ram_attempt_seconds(getattr(self,'reader',None))
                        # Grown only before the arena is seen: once it is, the grace that is running is never stretched.
                        if watch.arena_at is None and host_attempt+4>arena_grace:arena_grace=host_attempt+4;watch.grace_seconds=arena_grace
                    attempt_end=attempt_started+(host_attempt if self.no_adb() else ATTACH_ATTEMPT_SECONDS)
                    if not record_only and watch.arena_at is not None:attempt_end=min(attempt_end,watch.arena_at+arena_grace)
                    address=self.find_match(deadline=attempt_end)
                    if not record_only:   # how long a battle took to attach: the measure for slow PCs
                        self.event('attach_timing',attempts=attempt_n,seconds=round(time.monotonic()-start,2),
                                   last_attempt_s=round(time.monotonic()-attempt_started,2),patient=slow_pc,arena_seen=watch.arena_at is not None,
                                   **scan_stats(getattr(self,'reader',None)))
                    break
                except DeckMismatchError:
                    raise
                except (ValueError,RuntimeError,TimeoutError,subprocess.TimeoutExpired) as ex:
                    from .access_client import AccessError
                    # A deck LarryZero cannot play is not a stop on its own read: find_match turns two such reads of a running
                    # battle into the plain deck stop (DeckMismatchError), and an attach that times out names the deck too.
                    # Nothing is played meanwhile (no seat is accepted). Any other stop word in the reason still stops at once.
                    if isinstance(ex,AccessError) or is_terminal_battle_error(str(ex).replace(UNSUPPORTED_DECK_READ,'')):raise
                    if isinstance(ex,CommandAborted):continue   # only Stop aborts a helper: the loop condition ends the attach
                    if record_only:
                        waiting_reason=str(ex);self.event('waiting',reason=waiting_reason);time.sleep(.5);continue
                    if isinstance(ex,subprocess.TimeoutExpired) and not isinstance(ex,ObserverTimeout):
                        ex=ObserverTimeout('device',ex.timeout,None,None)   # a raw adb/screen timeout never shows its command line
                    # Slow means a search had a real budget (SLOW_EVIDENCE_S or more) and still ran out of it; a search the
                    # arena grace cut to a second or two failing is the old short grace's business, not a slow PC.
                    if isinstance(ex,ObserverTimeout) and ex.hung:
                        # adb itself did not answer a bare command either: a stalled device, not a slow PC (no patience, no
                        # longer grace). The numbers tell the two apart.
                        self.event('attach_hung',attempt=attempt_n,attempt_s=round(time.monotonic()-attempt_started,2),
                                   since_start_s=round(time.monotonic()-start,2),arena_seen=watch.arena_at is not None or arena_hint[0] is not None,**ex.telemetry())
                    slow_kind=('timeout' if ex.slow else None) if isinstance(ex,ObserverTimeout) else (
                        'time_limit' if '(scan: time_limit)' in str(ex) and (getattr(getattr(self,'reader',None),'last_scan_budget_ms',None) or 0)>=SLOW_EVIDENCE_S*1000 else None)
                    if slow_kind is not None:
                        # A search ran out of time: say how (numbers only), and on the ADB path give the retry room instead
                        # of stopping at the short arena grace.
                        if not slow_pc and not self.no_adb():
                            slow_pc=True;arena_grace=max(arena_grace,SLOW_ARENA_GRACE_SECONDS);watch.grace_seconds=arena_grace
                        self.event('attach_slow',kind=slow_kind,attempt=attempt_n,attempt_s=round(time.monotonic()-attempt_started,2),
                                   attempt_budget_s=round(attempt_end-attempt_started,2),since_start_s=round(time.monotonic()-start,2),
                                   arena_seen=watch.arena_at is not None or arena_hint[0] is not None,patient=slow_pc,**scan_stats(getattr(self,'reader',None)),
                                   **(getattr(self.reader,'probe_latency',lambda:{})() if not self.no_adb() else {}),
                                   **(ex.telemetry() if isinstance(ex,ObserverTimeout) else dict(stage='scan',budget_s=round(self.reader.last_scan_budget_ms/1000,2))))
                    reports=getattr(getattr(self,'reader',None),'discovery_report',None)
                    if isinstance(reports,dict) and reports:
                        self.save('discovery-wait.json',dict(reason=str(ex),reports=reports))
                    now=time.monotonic();arena=False;loading=False
                    if isinstance(reports,dict):
                        scan=reports.get('scan') or {}
                        arena=any(r.get('data_name_candidate') in ARENA_TOWERS and r.get('membership_matches')==1 for r in scan.get('rows',[]))
                        state_rows=(reports.get('state') or {}).get('rows',[])
                        ticks=[r['tick'] for r in state_rows if r.get('kind')=='state' and type(r.get('tick')) is int]
                        if ticks:
                            loading=max(ticks)<=80
                            arena=not loading and any(r.get('kind')=='world' and r.get('finalized_candidate')==0 for r in state_rows)
                    hint=arena_hint[0];arena_hint[0]=None
                    if hint is not None and not loading:arena=True   # seen during the attempt that just failed
                    wait_rgb=None
                    if not loading and now-last_attachment_screen>=2:
                        last_attachment_screen=now
                        try:
                            path=self.folder/'attachment-screen.png';self._capture_screen_file(path)
                            arena=arena or battle_hud(path)
                            if not arena and path.is_file():
                                with Image.open(path) as img:
                                    frame_rgb=img.convert('RGB')
                                if find_tip_panel(frame_rgb) is not None:self._searching_seen_at=now
                                if tips is not None:wait_rgb=frame_rgb
                        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired):pass
                    if arena or loading:battle_seen_at[0]=time.monotonic()
                    if (arena or loading or watch.arena_at is not None) and getattr(self,'_searching_seen_at',None) is not None:
                        queue_signal_at[0]=time.monotonic()
                    warn,expired=watch.failed_read(time.monotonic(),arena,seen_at=hint if not loading else None)
                    if warn and still_searching(time.monotonic()):
                        watch.warned=False;warn=False  # a normal queue is not a connection problem; warn later if it stops
                    if warn:self.event('attachment_attention',stage='recovering',message=attach_recovering_attention(getattr(self,'target_mode','mumu'),slow_pc=slow_pc))
                    err_text=str(ex)
                    if getattr(self,'host_ram',False):
                        if any(h in err_text for h in HOST_RAM_RECOVERY_HINTS):
                            host_ram_bad_reads+=1
                            if host_ram_bad_reads>=4 and not host_ram_refreshed:
                                host_ram_refreshed=True
                                self._refresh_host_ram_map()
                        arena_stuck=watch.arena_at is not None and (time.monotonic()-watch.arena_at)>=3.0
                        if (expired or (host_ram_refreshed and arena_stuck)) and self._fallback_host_ram_to_adb(err_text):
                            watch.arena_at=time.monotonic()
                            host_ram_bad_reads=0
                            waiting_reason=err_text
                            continue
                    # This read's error decides (waiting_reason still holds the previous one here).
                    if expired:return self._wait_ended(self._finish(attach_failure_message(err_text or waiting_reason,self.mac_root_memory(),arena_seen=watch.arena_at is not None),terminal=True),
                                                       err_text or waiting_reason,start,arena_seen=True)
                    # in_battle: a battle screen or a loading/live battle was seen (the app says "Checking the battle"
                    # rather than "Connecting" while it verifies one).
                    waiting_reason=err_text;self.event('waiting',reason=waiting_reason,in_battle=bool(arena or loading or watch.arena_at is not None))
                    wait_for=.2 if getattr(self,'_cached_discovery',None) is not None else 1
                    if tips is not None:
                        if arena or loading or watch.arena_at is not None or getattr(self,'_cached_discovery',None) is not None:
                            tips.lost_panel()
                            time.sleep(wait_for)
                        else:
                            self._wait_with_queue_tips(tips,wait_for,initial_rgb=wait_rgb)
                    else:
                        time.sleep(wait_for)
            attach_over[0]=True   # the battle's own reads are no longer cut by the attach loop's check
            for rd in armed_readers:
                try:rd.abort_check=None
                except AttributeError:pass
            if address is None:
                stopped=bool(self.stopped_now())
                if not stopped and UNSUPPORTED_DECK_READ in (waiting_reason or ''):   # the wait ran out on a deck it cannot play
                    return self._finish(attach_failure_message(waiting_reason,self.mac_root_memory()),terminal=True)
                if stopped:return self._finish('STOP requested',terminal=True)
                # Still queueing: a searching screen within the window keep_waiting itself allows (a slow PC's attempt
                # can run longer than SEARCHING_FRESH_SECONDS between looks).
                seen=getattr(self,'_searching_seen_at',None)
                searching=seen is not None and time.monotonic()-seen<=QUEUE_ATTACH_SECONDS
                self.event('attach_wait_ended',seconds=round(time.monotonic()-start,1),searching=searching,
                           battle_seen=battle_seen_at[0] is not None,last_read=str(waiting_reason)[:240])
                return self._wait_ended(self._finish(wait_end_reason(waiting_reason,searching),terminal=False),waiting_reason,start,
                                        arena_seen=False,searching=searching)
            if hasattr(self.policy,'set_match_active'):
                self.policy.set_match_active(True)
            fast_plan=self.fast_io_plan()
            if fast_plan is not None:
                from .device import FastIO
                self.fast=FastIO(self.device,**fast_plan)
                self.fast.press_ms=self.held_tap_ms()
                if self.reader is not None and fast_plan['enable_root']:self.reader.fast=self.fast
                self.event('fast_io',**self.fast.status(),fast_tap_fallback=self.tap_state()['active'],press_ms=self.fast.press_ms)
                if fast_plan.get('enable_taps') and self.adb_input() and getattr(self,'touch_taps_enabled',True):
                    self.open_touch_taps()
            if getattr(self,'device_profile',None) is not None:
                self.event('device_profile',**self.device_profile)
            capture_pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='battle-screenshot')
            def capture_frame(path):
                try:
                    record=self._capture_screen_file(path)
                    prepared=None
                    if getattr(self,'gestures',None) is not None and not self.gestures.disabled:
                        prepared=self.gestures.prepare_frame(path,record['capture_ended_ns'],started_ns=record.get('capture_started_ns'))
                    return record,prepared
                except Exception as error:
                    # Optional screenshot/gesture work cannot terminate live card
                    # control. Device identity/foreground input guards still run
                    # on the controller thread, independently of this worker.
                    return dict(capture_error=type(error).__name__),None
            # Counted from the verified battle (attach), not from the session or the queue.
            deadline=time.monotonic()+MATCH_HARD_CEILING_SECONDS
            self.last_advance=time.monotonic();last_screen=0;rejected_since=None;invalid_ram_refreshed=False;last_state=None
            baseline_wait_started=None
            backward_since=None;backward_prev=None;backward_advances=0;backward_resyncs=0
            while time.monotonic()<deadline and self.plays<MAX_BATTLE_INPUTS and self.unconfirmed_inputs()<MAX_UNCONFIRMED_INPUTS:
                cycle=fine_clock.now()
                self.guard_policy()
                if self.stopped_now():return self._finish('STOP requested',last_state if record_only else None,terminal=True)
                if capture_future is not None and capture_future.done():
                    record,prepared=capture_future.result()
                    if isinstance(record,dict) and record.get('capture_error'):
                        self.event('optional_screenshot_failed',error=record['capture_error'])
                        if getattr(self,'gestures',None) is not None:
                            self.gestures.disabled=True
                            self.gestures.close_menu('Screenshot verification unavailable')
                    elif getattr(self,'gestures',None) is not None:self.gestures.apply_frame(prepared)
                    capture_future=None
                if self.foreground()!=PACKAGE:return self._finish('Game lost foreground',terminal=True)
                try:s=self.snapshot(address)
                except (ValueError,subprocess.TimeoutExpired) as ex:
                    from .access_client import AccessError
                    if isinstance(ex,(AccessError,DeckMismatchError)):
                        raise
                    err_low=str(ex).lower()
                    if is_terminal_battle_error(err_low) or 'stop' in err_low:
                        return self._finish('Persistent invalid observation: '+str(ex),terminal=True)
                    self.event('rejected_snapshot',reason=str(ex))
                    now=time.monotonic()
                    if rejected_since is None:rejected_since=now
                    if getattr(self,'host_ram',False) and not invalid_ram_refreshed and now-rejected_since>=2.5:
                        invalid_ram_refreshed=True
                        self._refresh_host_ram_map()
                    if now-rejected_since>PERSISTENT_INVALID_OBS_SECONDS:
                        if record_only and self.last_tick is not None:
                            return self._finish('Match ended',last_state)
                        return self._finish('Persistent invalid observation: '+str(ex))
                    time.sleep(.02);continue
                rejected_since=None;invalid_ram_refreshed=False
                self.last_world_address=s.get('world_address',address)
                if s['finalized']:return self._finish('Match finished',s)
                if backward_since is not None and time.monotonic()-backward_since>=CLOCK_BACKWARD_GRACE_SECONDS:
                    return self._finish('Clock moved backward',terminal=True)
                if self.last_tick is not None and s['tick']<self.last_tick:
                    delta=self.last_tick-s['tick']
                    if delta>CLOCK_BACKWARD_MAX_ROLLBACK:
                        return self._finish('Clock moved backward',terminal=True)
                    now=time.monotonic()
                    if backward_since is None:
                        backward_since=now;backward_prev=s['tick'];backward_advances=0
                        self.event('clock_backward_skipped',tick=s['tick'],last_tick=self.last_tick,delta=delta)
                    elif s['tick']>backward_prev:
                        backward_advances+=1;backward_prev=s['tick']
                    elif s['tick']<backward_prev:
                        backward_advances=0;backward_prev=s['tick']
                    if not record_only and backward_advances>=2 and backward_resyncs<CLOCK_BACKWARD_MAX_RESYNCS:
                        # Three strictly ascending reads at the rolled-back tick confirm Clash Royale's
                        # lockstep clock genuinely rolled back and is advancing cleanly: resync and play on.
                        prev_tick=self.last_tick
                        backward_resyncs+=1
                        if hasattr(self.encoder,'resync_clock'):
                            self.encoder.resync_clock(s['tick'])
                        self.last_decision=min(self.last_decision,s['tick']-2)
                        for w in self.waiting:
                            w['tick']=min(w['tick'],s['tick'])
                        backward_since=None;backward_prev=None;backward_advances=0
                        self.event('clock_resynced',previous_tick=prev_tick,tick=s['tick'],count=backward_resyncs)
                    else:
                        time.sleep(self.cycle_seconds);continue
                else:
                    backward_since=None;backward_prev=None;backward_advances=0
                last_state=s
                if s['tick']!=self.last_tick:self.last_advance=time.monotonic()
                else:
                    # No inference, selection, abilities or placement on repeated ticks.
                    if time.monotonic()-self.last_advance<CLOCK_PAUSE_WARNING_SECONDS:
                        time.sleep(max(0,self.cycle_seconds-(fine_clock.now()-cycle)));continue
                    s=self.recover_clock(address,s)
                    if s is None:return self._finish(f'Game clock did not recover within {CLOCK_PAUSE_TIMEOUT_SECONDS} seconds. AI inputs stopped; no next match will start.')
                    if s['finalized']:return self._finish('Match finished',s)
                    if time.monotonic()>=deadline:return self._finish(self.battle_limit_reason(),terminal=True)
                self.last_tick=s['tick']
                self._shadow_compare(s)
                self.check_pending(s)
                # A play that just went unconfirmed can reach the limit here: no further input this cycle.
                if self.unconfirmed_inputs()>=MAX_UNCONFIRMED_INPUTS:break
                self.observe_preview(s)
                own_waiting=self.waiting_plays(s)
                if record_only:
                    details={}
                    try:
                        _,_,details=self.encoder.encode(s,policy_observation=False,own_waiting=())
                    except (KeyError,ValueError):
                        pass
                    flights=details.get('projectiles',[])
                    if (flights or getattr(self,'had_flights',False)) and s['tick']-getattr(self,'last_flight_event',-100)>=5:
                        self.event('projectile_observation',tick=s['tick'],projectiles=flights)
                        self.last_flight_event=s['tick'];self.had_flights=bool(flights)
                    for sample in (s.get('ignored_samples') or {}).values():
                        seen=self.__dict__.setdefault('sampled_objects',set())
                        if sample['name'] not in seen:
                            seen.add(sample['name']);self.event('unmodelled_object_sample',**sample)
                    self.log_tower_hp_faults(s,details)
                    self.log_unknown_skipped(details)
                    if capture_future is None and time.monotonic()-last_screen>10:
                        capture_future=capture_pool.submit(capture_frame,self.folder/f'frame-t{s["tick"]:05}.png')
                        last_screen=time.monotonic()
                    time.sleep(max(0,self.cycle_seconds-(fine_clock.now()-cycle)))
                    continue
                self.sync_pointer_blocked()
                encode_started_ns=fine_clock.now_ns()
                try:
                    raw,mask,details=self.encoder.encode(s,policy_observation=False,own_waiting=own_waiting)
                except IncompleteTowerBaseline as error:
                    if baseline_wait_started is None:
                        baseline_wait_started=time.monotonic()
                        self.event('waiting_for_towers',reason=str(error),tick=s['tick'])
                    if time.monotonic()-baseline_wait_started>=PERSISTENT_INVALID_OBS_SECONDS:
                        return self._finish(str(error)+'. Could not verify all six towers before play.',terminal=True)
                    self.last_tick=None
                    time.sleep(self.cycle_seconds)
                    continue
                encode_done_ns=fine_clock.now_ns()
                baseline_wait_started=None
                self.mask_blocked_abilities(s,mask)
                flights=details.get('projectiles',[])
                if (flights or getattr(self,'had_flights',False)) and s['tick']-getattr(self,'last_flight_event',-100)>=5:
                    self.event('projectile_observation',tick=s['tick'],projectiles=flights)
                    self.last_flight_event=s['tick'];self.had_flights=bool(flights)
                for sample in (s.get('ignored_samples') or {}).values():
                    seen=self.__dict__.setdefault('sampled_objects',set())
                    if sample['name'] not in seen:
                        seen.add(sample['name']);self.event('unmodelled_object_sample',**sample)
                if details.get('early_new'):self.event('early_deployment_seen',tick=s['tick'],plays=details['early_new'])
                clock=getattr(self.encoder,'clock',None)
                if isinstance(clock,MatchClock) and clock.deviated and not getattr(self,'clock_logged',False):
                    # Once per battle: it left the ladder's timeline, and the model is shown the measured phase.
                    self.clock_logged=True;self.event('match_clock_measured',tick=s['tick'],**clock.summary())
                if details.get('enemy_reported'):self.event('enemy_play_shown',tick=s['tick'],plays=details['enemy_reported'])
                self.log_tower_hp_faults(s,details)
                self.log_unknown_skipped(details)
                # A live tap is still in flight after training's 20-tick delay.
                # Do not infer/select/send another command until it is settled.
                if own_waiting and s['tick']-getattr(self,'last_pending_log',-100)>=5:
                    self.last_pending_log=s['tick']
                    self.encoder.note_policy_observation(s)
                    self.event('pending_input_wait',tick=s['tick'],commands=[w['action']['number'] for w in own_waiting],
                               slots=[w['slot'] for w in own_waiting],reserved=sum(w['cost'] for w in own_waiting if not w.get('confirmed'))*10000)
                wake=self.decision_wake(s,details) if not own_waiting and self.pending is None else None
                if wake is not None:
                    if getattr(self,'observer_mode','memory')=='vision':
                        vh_hand=(s.get('vision_hud') or {}).get('hand') or []
                        for slot_i,h_entry in enumerate(vh_hand[:4]):
                            if not h_entry.get('confident') and float(h_entry.get('score',1.0))<0.58:
                                mask[1+slot_i*576:1+(slot_i+1)*576]=False
                    self.last_decision=s['tick'];self._decision_board=board_signature(s)
                    timing=StageTimes(s['captured_ns']).mark('read_observe',encode_started_ns).mark('encode',encode_done_ns).mark('pre_policy')
                    self.start_fresh_prefetch(address,mask)
                    try:
                        decision=self.policy.decide(raw,mask)
                    except ValueError as ex:
                        self.stop_fresh_prefetch()
                        # A key-based server that briefly cannot be reached costs one move, not the session.
                        if getattr(ex,'code',None)!='offline':raise
                        first=self.__dict__.setdefault('offline_since',time.monotonic())
                        if time.monotonic()-first>=OFFLINE_GRACE_SECONDS:raise
                        self.event('decision_skipped_offline',tick=s['tick'],message=str(ex),
                                   offline_seconds=round(time.monotonic()-first,2))
                        time.sleep(max(0,self.cycle_seconds-(fine_clock.now()-cycle)))
                        continue
                    except BaseException:
                        self.stop_fresh_prefetch()
                        raise
                    timing.mark('policy')
                    self.__dict__.pop('offline_since',None)
                    self.encoder.note_policy_observation(s)
                    import numpy as np
                    policy_action=decision['flat_action']
                    if getattr(self,'tower_spells',None) is not None:
                        decision=self.tower_spells.adjust(raw,mask,decision)
                    if getattr(self,'log_depth',None) is not None and decision['kind']=='PLAY':
                        action=self.log_depth.apply(raw,mask,decision['flat_action'])
                        if action!=decision['flat_action']:
                            decision=dict(decision,flat_action=action,row=((action-1)%576)//18,
                                          policy_action=policy_action,spell_rule='defensive_log_depth')
                            decision['policy_log_probability']=decision.pop('log_probability',None)
                    obs_to_log=self._trim_model_input(raw)
                    self.event('model_input',tick=s['tick'],own=s['own'],observation=obs_to_log.copy(),
                               mask_bits=np.packbits(mask),policy_action=policy_action,
                               effective_action=decision['flat_action'],source_snapshot_ns=s['captured_ns'])
                    ability=self.ability_record(s,mask,decision)
                    timing.mark('log')
                    if decision['kind'] not in ('PLAY','ABILITY') or not self.arm:self.stop_fresh_prefetch()
                    self.event('decision',tick=s['tick'],decision=decision,details=details,timing=timing.fields(),**({'ability':ability} if ability else {}),
                               **({'wake':wake} if wake!='interval' else {}))
                    self.review_ability_hold(s,decision)
                    try:
                        if decision['kind']=='PLAY' and self.arm:
                            final=self.send(s,decision,details,mask,address,raw=raw,timing=timing)
                            if final is not None:return self.finish('Match finished',final)
                        elif decision['kind']=='ABILITY' and self.arm:
                            final=self.send_ability(s,decision,mask,address,timing=timing)
                            if final is not None:return self.finish('Match finished',final)
                        elif decision['kind']=='WAIT' and self.arm and self.preselect:
                            if self.pointer_on_game():
                                # Cursor-free: no optional gesture under the user's pointer; a held preview goes back to the hand.
                                drag=getattr(self,'drag',None)
                                if drag is not None and drag.held is not None:drag.cancel('Your pointer is on the MuMu game')
                            else:self.lean(s,decision);self.idle_motion(s,decision)
                    except ValueError as ex:
                        if str(ex) not in RETRYABLE_READS:raise
                        self.event('decision_discarded',reason=str(ex),tick=s['tick'])
                    finally:
                        self.stop_fresh_prefetch()
                if capture_future is None and time.monotonic()-last_screen>10:
                    capture_future=capture_pool.submit(capture_frame,self.folder/f'frame-t{s["tick"]:05}.png')
                    last_screen=time.monotonic()
                elif capture_future is None and getattr(self,'gestures',None) is not None and self.gestures.needs_frame(s):
                    capture_future=capture_pool.submit(capture_frame,self.folder/'gesture-view.png')
                time.sleep(max(0,self.cycle_seconds-(fine_clock.now()-cycle)))
            return self._finish(self.battle_limit_reason(),terminal=True)
        except Exception as ex:
            from .access_client import AccessError
            self.event('error',type=type(ex).__name__,message=str(ex))
            is_terminal=isinstance(ex,(AccessError,DeckMismatchError)) or is_terminal_battle_error(str(ex))
            res=self._finish('Error: '+str(ex),terminal=is_terminal)
            if isinstance(ex,AccessError):res['access_error']=True
            if isinstance(ex,DeckMismatchError):res['deck_mismatch']=True
            return res
        finally:
            if capture_pool is not None:capture_pool.shutdown(cancel_futures=True)
            if getattr(self,'vision_observer',None) is not None:self.vision_observer.close()
            if getattr(self,'drag',None) is not None:self.drag.close()
            if getattr(self,'mouse',None) is not None and getattr(self,'_owns_mouse',True):self.mouse.close()
            self.stop_fresh_prefetch(wait=0.3)
            self.close_touch_taps()
            if self.fast is not None:self.fast.close()
            if hasattr(getattr(self,'reader',None),'close_stream'):self.reader.close_stream()
            if hasattr(self.policy,'set_match_active'):self.policy.set_match_active(False)
            if hasattr(self.policy,'release') and not getattr(self,'defer_policy_release',False):self.policy.release()
            try:self._close_log_writer()
            except Exception:pass
            try:flush_evidence_png()
            except Exception:pass
            self.log.close()
            if getattr(self,'owns_control_lock',True):self.control_lock.close()

    def decision_wake(self,s,details):
        """Why the model is asked on this tick ('interval', 'early_play', or 'reactive:<reasons>'), else None.
        The caller has already checked no play is waiting. Quiet boards keep the 2-tick (100 ms) spacing."""
        since=s['tick']-self.last_decision
        if since>=2:return 'interval'
        if details.get('early_new'):return 'early_play'
        if since<1 or getattr(self,'observer_mode','memory')=='vision' or not getattr(self,'reactive_decisions',True):return None
        reasons=board_changed(self.__dict__.get('_decision_board'),board_signature(s))
        return 'reactive:'+','.join(reasons) if reasons else None

    def ipc_fast_taps(self,mouse=None):
        """MuMu cursor-free (IPC) input whose two-tap plays have not been sent back to the drag mix this session."""
        mouse=getattr(self,'mouse',None) if mouse is None else mouse
        if not isinstance(getattr(mouse,'driver',None),MuMuIpcDriver):return False
        return not self.tap_state().get('ipc_reverted')

    def note_ipc_tap_outcome(self,w,confirmed,s):
        """Count IPC two-tap plays (IPC_TAP_*); a play noted again (a wrong-slot cast after its elixir confirmed it)
        replaces its earlier entry."""
        if not w.get('ipc_tap'):return
        state=self.tap_state()
        key=self.tap_key(w['action'].get('number'))
        recent=[e for e in state.get('ipc_recent',[]) if e[0]!=key]+[(key,bool(confirmed))]
        state['ipc_recent']=recent[-IPC_TAP_WINDOW:]
        misses=[ok for _,ok in state['ipc_recent']].count(False)
        if not state.get('ipc_reverted') and misses>=IPC_TAP_REVERT_AFTER:
            state['ipc_reverted']=True
            self.event('ipc_fast_tap_reverted',tick=s.get('tick'),unconfirmed=misses,window=len(state['ipc_recent']),
                       reason='Cursor-free two-tap plays went unconfirmed; card plays drag as before for this session')

    def tap_state(self):
        """Session-wide fast-tap record, kept on the device (one per session, shared by its battles)."""
        device=getattr(self,'session_device',None)
        if device is None:device=getattr(self,'device',None)
        state=getattr(device,'_lz_tap_state',None)
        if not isinstance(state,dict):
            state=self.__dict__.get('_lz_tap_state')
        if not isinstance(state,dict):
            state=dict(recent=[],active=False,drags=[],reverted=False)
            try:device._lz_tap_state=state
            except Exception:pass
            self.__dict__['_lz_tap_state']=state
        return state

    def adb_input(self):
        """Plays go in by adb taps that only the game-memory observer can confirm (no mouse, no screen vision)."""
        return getattr(self,'mouse',None) is None and getattr(self,'observer_mode','memory')!='vision'

    def adb_drag_active(self):
        return self.adb_input() and bool(self.tap_state()['active'])

    def tap_key(self,number):
        """A play's key in the session record: play numbers restart each battle, so the battle is part of it."""
        battle=self.__dict__.get('_tap_battle')
        if battle is None:battle=self.__dict__['_tap_battle']=object()
        return (battle,number)

    def note_tap_outcome(self,w,confirmed,s):
        """Count adb tap plays; after enough unconfirmed ones, switch the session to adb drags, and try taps again
        after a while. Count those drags too, and go back to taps for good if they do no better.
        Entries are (tap_key, confirmed)."""
        self.note_ipc_tap_outcome(w,confirmed,s)
        state=self.tap_state()
        entry=(self.tap_key(w['action'].get('number')),bool(confirmed))
        if w.get('adb_drag') and state['active']:
            state['drags']=(state.get('drags',[])+[entry])[-FAST_TAP_WINDOW:]
            state['drag_total']=state.get('drag_total',0)+1
            state['since_switch']=state.get('since_switch',0)+1
            self.judge_drags(state,s)
            return
        if not w.get('adb_tap') or w['action'].get('method') not in ADB_TAP_METHODS:return
        state['recent']=(state['recent']+[entry])[-FAST_TAP_WINDOW:]
        if state.get('taps_since_retry') is not None:state['taps_since_retry']+=1
        self.judge_taps(state,w,s)

    def judge_drags(self,state,s):
        misses=[ok for _,ok in state['drags']].count(False)
        if ((state['drag_total']<=DRAG_TRIAL and misses>=DRAG_TRIAL_REVERT_AFTER)
                or (len(state['drags'])>=FAST_TAP_WINDOW and misses>=FAST_TAP_FALLBACK_AFTER)):
            state['active']=False;state['reverted']=True
            self.event('fast_tap_fallback_reverted',tick=s.get('tick'),drag_unconfirmed=misses,drags=state['drag_total'],
                       reason='Drags were not confirmed either; this session goes back to taps')
        elif state['since_switch']>=state.get('retry_after',RETRY_TAPS_AFTER):
            blocked=state.get('retry_skipped') or self.tap_retry_blocked()   # once skipped, skipped for the session
            if blocked:
                # Drags work here and taps do not: no retry, now or later in this session (logged once).
                if not state.get('retry_skipped'):
                    state['retry_skipped']=blocked
                    self.event('fast_tap_retry_skipped',tick=s.get('tick'),drags=state['since_switch'],drag_unconfirmed=misses,
                               drag_window=len(state['drags']),switches=state.get('switches',0),emulator=blocked,
                               reason='Fast taps are not tried again on this emulator; drags place cards better here')
                return
            state['active']=False;state['recent']=[];state['taps_since_retry']=0
            self.event('fast_tap_retry',tick=s.get('tick'),drags=state['since_switch'],
                       reason='Trying fast taps again after a run of drags')

    def held_tap_ms(self):
        """How long each adb tap is held (HELD_TAP_EMULATORS), or 0 for an ordinary instant `input tap`."""
        profile=getattr(self,'device_profile',None)
        emulator=profile.get('emulator') if isinstance(profile,dict) else None
        return HELD_TAP_MS if emulator in HELD_TAP_EMULATORS else 0

    def tap_retry_blocked(self):
        """The emulator name when a switched session must stay on drags (STAY_ON_DRAG_EMULATORS: MuMu on macOS and
        on Windows), else None. Unknown devices (no profile) keep the retry."""
        profile=getattr(self,'device_profile',None)
        emulator=profile.get('emulator') if isinstance(profile,dict) else None
        return emulator if emulator in STAY_ON_DRAG_EMULATORS else None

    def judge_taps(self,state,w,s):
        misses=[ok for _,ok in state['recent']].count(False)
        if (state['active'] or state.get('reverted') or len(state['recent'])<FAST_TAP_WINDOW
                or misses<FAST_TAP_FALLBACK_AFTER):return
        retried=state.get('taps_since_retry')
        if retried is not None:
            state['retry_after']=(min(RETRY_TAPS_MAX,2*state.get('retry_after',RETRY_TAPS_AFTER))
                                  if retried<=RETRY_FAILED_WITHIN else RETRY_TAPS_AFTER)
        state['active']=True;state['since_switch']=0;state['taps_since_retry']=None
        state['switches']=state.get('switches',0)+1
        drained=None
        fast=getattr(self,'fast',None)
        if fast is not None and hasattr(fast,'drain'):
            # Let any tap still queued in the tap shell land before the first drag, so a late tap and a drag
            # can never both play; the next decision then reads the game after it.
            try:drained=fast.drain(timeout=DRAIN_TIMEOUT_S)
            except Exception:drained=None
        self.event('fast_tap_fallback',tick=s.get('tick'),unconfirmed=misses,window=len(state['recent']),
                   switches=state['switches'],retry_after=state.get('retry_after',RETRY_TAPS_AFTER),
                   stay_on_drag=bool(self.tap_retry_blocked()),
                   channel=w.get('channel'),backlog_seconds=None if drained is None else round(drained,3),
                   reason='Fast taps were not confirmed by the game; this session now places cards by drag')

    def watch_late_plays(self,s):
        """Telemetry only: did an unconfirmed play land later (its hand slot cycled) or never?"""
        watch=self.__dict__.get('late_watch')
        if not watch:return
        keep=[]
        slots=s.get('hand_slots') or []
        for lw in watch:
            if lw['slot']<len(slots) and slots[lw['slot']]!=lw['deck_slot']:
                # Forgive the miss only when no other play went in meanwhile: a lost select tap followed by a
                # landed place tap can play an earlier card from its slot, which would look like a late landing.
                alone=getattr(self,'plays',0)==lw['number']
                self.event('placement_confirmed_late',number=lw['number'],method=lw['method'],tick=s['tick'],waited_ticks=s['tick']-lw['tick'],
                           forgiven=alone)
                if alone:self.forget_tap_miss(lw['number'])
                # That slot's change is explained: plays still waiting must not read it as a wrong-slot cast.
                for w in self.waiting:
                    before=w.get('hand_before')
                    if before and lw['slot']<len(before):before[lw['slot']]=slots[lw['slot']]
            elif s['tick']-lw['tick']<=LATE_WATCH_TICKS:
                keep.append(lw)
        self.late_watch=keep

    def forget_tap_miss(self,number):
        """A play that landed late was slow, not lost: take its miss back out of the tap (or drag) count."""
        if number is None:return
        state=self.tap_state();key=self.tap_key(number)
        for name in ('recent','drags'):
            state[name]=[e for e in state.get(name) or [] if not (e[0]==key and not e[1])]

    def other_slot_cycle(self,w,s):
        """Hand slots other than w's that changed since w was sent and that no other outstanding play explains
        (memory observer only: screen-vision hand reads are too noisy for this)."""
        before=w.get('hand_before')
        if not before or getattr(self,'observer_mode','memory')=='vision':return []
        hand=s.get('hand_slots') or []
        busy={o['slot'] for o in self.waiting if o is not w and not o.get('late')}
        busy|={lw['slot'] for lw in self.__dict__.get('late_watch') or []}
        busy|={sw['slot'] for sw in self.__dict__.get('settle_watch') or []}
        return [i for i in range(min(len(hand),len(before))) if i!=w['slot'] and i not in busy and hand[i]!=before[i]]

    def wrong_slot_cast(self,w,s,others):
        """The game cast a card from another slot than the one we chose: log it, take back any confirmation of our
        card, and release the play at once instead of holding the hand until the settle timeout."""
        retracted=bool(w.get('confirmed'))
        if retracted:self.confirmed=max(0,self.confirmed-1)
        names=w.get('hand_names') or []
        deck=s.get('deck') or []
        cast=[]
        for i in others:
            index=w['hand_before'][i]
            cast.append(dict(slot=i,deck_slot=index,card=names[i] if i<len(names) else None,
                             card_id=deck[index]['card_id'] if 0<=index<len(deck) else None))
        self.wrong_slot_casts=getattr(self,'wrong_slot_casts',0)+1
        self.event('wrong_slot_cast',action=w['action'],tick=s['tick'],waited_ticks=s['tick']-w['tick'],
                   wanted_slot=w['slot'],wanted_card=w['name'],cast_slot=cast[0]['slot'],cast_card=cast[0]['card'],cast=cast,
                   method=w['action'].get('method'),channel=w.get('channel'),evidence=w.get('evidence'),
                   retracted_confirmation=retracted,hand_slots=s['hand_slots'],elixir=s['elixir'])
        # A lost selection tap is a missed tap for the fast-tap record; a play already counted is not counted twice.
        if not retracted:self.note_tap_outcome(w,False,s)
        else:
            self.note_ipc_tap_outcome(w,False,s)
            # It was counted as a landed tap play when the elixir confirmed it: count it as the miss it was.
            state=self.tap_state();key=self.tap_key(w['action'].get('number'))
            for name in ('recent','drags'):
                if state.get(name):state[name]=[(k,False if k==key else ok) for k,ok in state[name]]
            # The rewritten miss may complete the fast-tap fallback threshold: judge it now, not at the next outcome.
            if w.get('adb_drag') and state['active']:self.judge_drags(state,s)
            elif w.get('adb_tap') and w['action'].get('method') in ADB_TAP_METHODS:self.judge_taps(state,w,s)
        w['confirmed']=True;w['settling']=False;w['late']=True;w['wrong_slot']=True
        # If this was a false alarm (a slot cycled for another reason), our card may still land late: watch our own
        # slot like an unconfirmed play, so a slow cycle is recognised, logged and its miss forgiven (telemetry only).
        slots=s.get('hand_slots') or []
        if w['slot']<len(slots) and slots[w['slot']]==w['deck_slot']:
            self.__dict__.setdefault('late_watch',[]).append(dict(slot=w['slot'],deck_slot=w['deck_slot'],tick=w['tick'],
                                                                 number=w['action'].get('number'),method=w['action'].get('method'),
                                                                 wrong_cast=True))
        # Clash Royale's selection is unknown now: the next tap play selects its card from a known state.
        self.selected=None;self.selection_uncertain=True
        # Our own-spell aim record should name the card that was really cast at that tile.
        encoder=getattr(self,'encoder',None)
        casts=getattr(encoder,'own_casts',None)
        if isinstance(casts,list):
            casts[:]=[c for c in casts if not (c.get('tick')==w['tick'] and c.get('card_id')==w.get('card_id'))]
        if len(cast)==1 and cast[0]['card_id'] is not None and hasattr(encoder,'note_cast'):
            try:encoder.note_cast(cast[0]['card_id'],w['x'],w['y'],w['tick'])
            except Exception:pass

    def watch_settled_plays(self,s):
        """Plays released by the settle timeout whose slot has not cycled yet: when it cycles, plays still
        waiting take that change as their new baseline. Kept for LATE_WATCH_TICKS at most."""
        watch=self.__dict__.get('settle_watch')
        if not watch:return
        keep=[]
        slots=s.get('hand_slots') or []
        for sw in watch:
            if sw['slot']<len(slots) and slots[sw['slot']]!=sw['deck_slot']:
                for w in self.waiting:
                    before=w.get('hand_before')
                    if before and sw['slot']<len(before):before[sw['slot']]=slots[sw['slot']]
            elif s['tick']-sw['tick']<=LATE_WATCH_TICKS:
                keep.append(sw)
        self.settle_watch=keep

    def check_pending(self,s):
        """Use game evidence, never the simulator's delay, to acknowledge a play."""
        self.watch_late_plays(s)
        self.watch_settled_plays(s)
        for w in self.waiting:
            if w.get('late'):continue
            cycled=s['hand_slots'][w['slot']]!=w['deck_slot']
            if cycled and not w.get('cycle_seen'):
                w['cycle_seen']=True;self.last_hand_cycle_tick=s['tick']
            signal='hand_slot_changed' if cycled else None
            if not w.get('confirmed') and not signal:
                # Compare adjacent accepted observations, so natural elixir
                # regeneration cannot hide a payment or manufacture one.
                previous=w.get('last_elixir',w['action']['elixir_before'])
                if getattr(self,'observer_mode','memory')=='vision':
                    # Visual elixir bar animates down across 2-3 frames; compare against pre-play elixir too.
                    ref_elixir=max(previous,w['action']['elixir_before'])
                    if w['cost']>0 and ref_elixir-s['elixir']>=w['cost']*10000-4500:
                        signal='elixir_payment'
                elif w['cost']>0 and previous-s['elixir']>=w['cost']*10000-1000:
                    signal='elixir_payment'
                if not signal and 'entity_ids_before' in w:
                    from .early_plays import visible_variant
                    for u in s.get('entities',[]):
                        if u['owner']!=s['own'] or u['object_id'] in w['entity_ids_before']:continue
                        variant=visible_variant(u['name'])
                        if u['name']!=w['name'] and (not variant or variant[0]!=w['name']):continue
                        x,y=Encoder.canonical(u,s['own'])
                        if abs(x-w['x'])<=2500 and abs(y-w['y'])<=2500:
                            signal='new_own_entity';break
            hold_elixir=False
            if not cycled and signal!='new_own_entity' and (not w.get('confirmed') or (w.get('settling') and w.get('evidence')=='elixir_payment')):
                # Our slot has not cycled but another one has, and no other outstanding play explains it: the game
                # cast a different card (G-639). Never confirm our card on that elixir payment; release the play now.
                others=self.other_slot_cycle(w,s)
                if others:
                    # Count reads at different game ticks only (send and send_ability also read the game).
                    if s['tick']!=w.get('other_cycle_tick'):
                        w['other_cycle_seen']=w.get('other_cycle_seen',0)+1;w['other_cycle_tick']=s['tick']
                    if w['other_cycle_seen']>=WRONG_SLOT_CONFIRM_READS:
                        self.wrong_slot_cast(w,s,others);continue
                    # One read could be a transient misread: wait for the next one, keeping the pre-payment elixir.
                    signal=None;hold_elixir=True
                else:w['other_cycle_seen']=0;w.pop('other_cycle_tick',None)
            if not hold_elixir:w['last_elixir']=s['elixir']
            if not w.get('confirmed') and signal:
                w['confirmed']=True;w['settling']=not cycled;w['evidence']=signal;self.confirmed+=1
                press=getattr(self,'miner_ability_press',None)
                if press is not None and w['name']=='MightyMiner' and w['action']['number']>press:
                    self.miner_ability_press=None
                    if (getattr(self,'unconfirmed_ability',None) or {}).get('number')==press:
                        self.unconfirmed_ability=None
                self.event('placement_confirmed',action=w['action'],hand_slots=s['hand_slots'],elixir=s['elixir'],tick=s['tick'],evidence=signal)
                self.note_tap_outcome(w,True,s)
                if getattr(self,'log_depth',None) is not None:
                    self.log_depth.note_confirmation(s['tick']-w['action']['tick'])
            if cycled:w['settling']=False
            elif getattr(self,'observer_mode','memory')=='vision' and w.get('confirmed') and w.get('settling'):
                # Once payment is confirmed and the played slot is visibly empty during its 1.2s
                # slide animation, unblock the other 3 cards immediately (the empty slot stays masked).
                vh_hand=(s.get('vision_hud') or {}).get('hand') or []
                if w['slot']<len(vh_hand) and not vh_hand[w['slot']].get('confident') and float(vh_hand[w['slot']].get('score',1.0))<0.58:
                    w['settling']=False
            age=s['tick']-w['tick']
            settle_limit=60 if getattr(self,'observer_mode','memory')=='vision' else PENDING_TIMEOUT_TICKS
            if age>=PENDING_TIMEOUT_TICKS and not w.get('confirmed'):
                w['late']=True
                self.unconfirmed=getattr(self,'unconfirmed',0)+1
                self.event('placement_unconfirmed',action=w['action'],tick=s['tick'],waited_ticks=age,reason='No game confirmation within 40 ticks')
                self.__dict__.setdefault('late_watch',[]).append(dict(slot=w['slot'],deck_slot=w['deck_slot'],tick=w['tick'],
                                                                     number=w['action'].get('number'),method=w['action'].get('method')))
                self.note_tap_outcome(w,False,s)
                if w['action'].get('method') in ('reselect/tap-place','reset-selection/tap-place'):
                    # The middle tap may have been lost, leaving the other card selected (nothing is cast when it
                    # is out of reach, so no wrong-slot cast shows it): the next play must select its card afresh.
                    self.selected=None;self.selection_uncertain=True
                gestures=getattr(self,'gestures',None)
                if gestures is not None and hasattr(gestures,'note_unconfirmed_play'):
                    gestures.note_unconfirmed_play(allow_tap=not self.pointer_on_game())
            elif age>=settle_limit and w.get('settling'):
                # Release settling lock so transient hand-cycle observer misses never freeze or kill the match.
                w['settling']=False
                self.event('placement_settle_timeout',action=w['action'],tick=s['tick'],waited_ticks=age)
                # Its slot may still cycle late; until then a change there is explained, not a wrong-slot cast.
                self.__dict__.setdefault('settle_watch',[]).append(dict(slot=w['slot'],deck_slot=w['deck_slot'],tick=s['tick']))
        if self.selected is not None and s['hand_slots'][self.selected[0]]!=self.selected[1]:
            self.selected=None          # the selected card left the hand
        late=getattr(self,'unconfirmed_ability',None)
        if late is not None:
            now=next((a for a in s['abilities'] if a['slot']==late['slot'] and a['controller']==late['controller']),None)
            if now is not None and now['unit']==late['unit'] and now['charges']<=late['charges']-1:
                self.abilities_confirmed+=1;self.unconfirmed_ability=None
                self.event('ability_confirmed',action=late,tick=s['tick'],ability=now,elixir=s['elixir'],reason='Late consume after the 3s limit')
            elif now is None or now['unit']!=late['unit']:self.unconfirmed_ability=None
        p=self.pending
        if p is None:return
        current=next((a for a in s['abilities'] if a['slot']==p['slot'] and a['controller']==p['controller']),None)
        paid=s['elixir']<=p['elixir_before']-p['cost']*10000+540*max(0,s['tick']-p['sent_tick'])
        if getattr(self,'observer_mode','memory')=='vision':
            # In screen-vision mode, firing a 1-charge Hero ability either clears the button
            # completely or dims it while elixir drops. Never abort the match if the Hero died
            # right as the tap landed; clear pending and continue playing.
            button_cleared=(current is None) or (not current.get('ready',False))
            if button_cleared and paid:
                self.abilities_confirmed+=1
                self.event('ability_confirmed',action=p,tick=s['tick'],ability=current,elixir=s['elixir'])
                self.pending=None
            elif current is None and time.monotonic()-p['sent_at']>ABILITY_IN_FLIGHT_SECONDS:
                self.abilities_unconfirmed=getattr(self,'abilities_unconfirmed',0)+1;self.event('ability_unconfirmed',action=p,tick=s['tick'],elixir=s['elixir'],reason='Ability button disappeared before payment')
                self.pending=None
            elif time.monotonic()-p['sent_at']>3:
                self.abilities_unconfirmed=getattr(self,'abilities_unconfirmed',0)+1;self.event('ability_unconfirmed',action=p,tick=s['tick'],elixir=s['elixir'],reason='Ability not confirmed within 3s; no retry')
                self.pending=None
            return
        # Each validated limited-charge champion action must consume a charge on the same live carrier AND pay.
        consumed=current and current['unit']==p['unit'] and current['charges']==p['charges']-1
        if consumed and paid:
            self.abilities_confirmed+=1;self.event('ability_confirmed',action=p,tick=s['tick'],ability=current,elixir=s['elixir']);self.pending=None
        else:
            # If the hero/champion carrier died (or left the ability slot) before confirmation, the ability
            # can never confirm on that dead carrier. A paid press is settled at once; an unpaid one is still in
            # flight in the game (which keeps its cost aside) until the command delay has passed, so no card is
            # sent before then. The 3 s bound still releases it if the game clock stalls.
            carrier_alive=current is not None and current['unit']==p['unit']
            # Payment on a dead carrier needs a real drop of about the cost between two reads (as for cards): the
            # regen allowance in `paid` would pass a held cost-1 press, or any press at the 10-elixir cap, as paid.
            # Regen between the two reads (up to ~540/tick at 3x) is allowed for, never below half the cost.
            last=p.get('last_elixir',p['elixir_before']);gap=max(0,s['tick']-p.get('last_elixir_tick',p['sent_tick']))
            if last-s['elixir']>=max(p['cost']*10000//2,p['cost']*10000-1000-540*gap):p['payment_seen']=True
            p['last_elixir']=s['elixir'];p['last_elixir_tick']=s['tick']
            if not carrier_alive:
                paid=bool(p.get('payment_seen'))
                in_flight=(s['tick']-p['sent_tick']<ABILITY_IN_FLIGHT_TICKS and time.monotonic()-p['sent_at']<=3)
                if not paid and in_flight:return
                if paid:
                    self.abilities_confirmed+=1
                    self.event('ability_confirmed',action=p,tick=s['tick'],ability=current,elixir=s['elixir'],reason='Carrier died after payment')
                else:
                    self.abilities_unconfirmed=getattr(self,'abilities_unconfirmed',0)+1;self.event('ability_unconfirmed',action=p,tick=s['tick'],elixir=s['elixir'],reason='Ability carrier died before confirmation')
                self.pending=None
            elif time.monotonic()-p['sent_at']>3:
                # The press was not taken (Trem, 2026-11-27: the button was ready, the click landed on it,
                # no elixir was paid). Never press this hero's button again this match, but keep playing
                # cards instead of abandoning the battle. A late consume still counts below.
                # Mighty Miner is already blocked until his next confirmed deployment.
                if not self.miner_ability_spent(current):
                    self.__dict__.setdefault('ability_blocked',set()).add((p['controller'],p['unit']))
                self.unconfirmed_ability=p
                self.abilities_unconfirmed=getattr(self,'abilities_unconfirmed',0)+1;self.event('ability_unconfirmed',action=p,tick=s['tick'],elixir=s['elixir'],
                           reason='Ability not confirmed within 3s; no retry on this hero, cards continue')
                self.pending=None

    def idle_motion(self,s,decision=None):
        """Cursor-only movement while the model waits (hovering cards, eyeing placement, drifting, wiggling).
        Never presses anything; any real press pre-empts it, and it is skipped while an input is pending,
        a card is held, or the emote menu is open."""
        mouse=getattr(self,'mouse',None)
        if mouse is None or not getattr(mouse,'fidget_enabled',False):return
        from .drag_preview import DragPreview
        if not DragPreview.quiet(s):
            mouse.stop_fidget()
            return
        if self.pending is not None or self.waiting_plays(s):return
        if getattr(self,'gestures',None) is not None and self.gestures.opened is not None:return
        if getattr(self,'drag',None) is not None and self.drag.held is not None:return
        if self.stopped_now():return
        leaning_slot=None
        preview_point=None
        if isinstance(decision,dict):
            thinking=decision.get('thinking')
            if isinstance(thinking,dict) and isinstance(thinking.get('leaning'),int):
                leaning_slot=thinking['leaning']
            preview=decision.get('preview')
            if isinstance(preview,dict) and type(preview.get('row')) is int and type(preview.get('col')) is int:
                if 0<=preview['row']<32 and 0<=preview['col']<18:
                    preview_point=screen_xy(preview['row'],preview['col'])
        mouse.maybe_fidget(selected=self.selected is not None,leaning_slot=leaning_slot,preview_point=preview_point)

    def observe_preview(self,s):
        drag=getattr(self,'drag',None)
        if drag is not None:
            with input_priority(getattr(self,'mouse',None),urgent_threat(s) is not None):
                drag.observe(s)

    def lean(self,s,decision):
        """Select the preferred card during WAIT and occasionally browse the hand on a quiet board."""
        thinking=decision.get('thinking')
        if self.waiting_plays(s) or self.pending is not None:return
        # A drag picks its own card up: no idle selection taps, which would also queue ahead of the drag.
        if self.adb_drag_active():return
        # The logical hand changes before the incoming card finishes its UI
        # animation. Skip optional preselection on this decision; PLAY is never
        # delayed by this visual-only gate and still selects its card explicitly.
        if s['tick']-getattr(self,'last_hand_cycle_tick',-100)<5:return
        if getattr(self,'gestures',None) is not None:
            held=getattr(self,'drag',None) is not None and self.drag.held is not None
            if self.gestures.wait(s,decision,selected=self.selected,held_card=held):return
        with input_priority(getattr(self,'mouse',None),urgent_threat(s) is not None):
            if getattr(self,'drag',None) is not None and self.drag.wait(s,decision):
                self.selected=None;return
        # Tap-only targets (Official PC, adb): a preselected card is selected again at PLAY (reselect: three taps,
        # +95-200 ms), so an idle selection tap only slows the next play down. Only drag-capable mice preselect.
        if not self.lean_taps_ok():return
        from .drag_preview import DragPreview
        if not thinking or thinking.get('leaning') is None or not DragPreview.quiet(s):return
        slot=thinking['leaning']
        uncertain=self.unknown_selection()
        browse=self.selected is not None and self.selected[0]==slot and not uncertain
        if browse:
            drag=getattr(self,'drag',None)
            if not getattr(drag,'hand_preview_point',None) or self.lean_every<=0:
                return
            next_slot=(getattr(self,'last_browsed_slot',slot)+1)%4
            slot=(next_slot+1)%4 if next_slot==slot else next_slot
        now=time.monotonic()
        mouse=getattr(self,'mouse',None)
        if mouse is not None and self.lean_every>0:
            next_lean=getattr(self,'_next_lean_at',0.0)
            if now<next_lean:return
            # On Windows mouse, pace idle card-selection clicks slower and with natural randomness
            # instead of snapping every 0.4s; occasionally skip a click and just let idle hover run.
            if mouse.rng.random()<0.25:
                self._next_lean_at=now+mouse.rng.uniform(0.8,1.9)
                return
        elif now-self.last_select<self.lean_every:return
        if any(w['slot']==slot and not w.get('confirmed') for w in self.waiting):return
        if self.stopped_now() or self.foreground()!=PACKAGE:return
        # Use battle-speed taps even on a quiet board. A threat can arrive during the click.
        if uncertain:
            self.tap((335,540,740,945)[self.other_card_slot(slot,s,self.hand_costs(s))],1700,relaxed=False)
            self.event('card_selection_reset',tick=s['tick'],slot=slot,reason='Restore a known selection after abandoning a preview or closing chat')
        channel=self.tap((335,540,740,945)[slot],1700,relaxed=False);self.selection_restored()
        self.selected=(slot,s['hand_slots'][slot]);self.last_select=time.monotonic()
        if mouse is not None and self.lean_every>0:
            pause=mouse.rng.uniform(1.3,3.6)
            if mouse.rng.random()<0.20:
                pause+=mouse.rng.uniform(0.8,2.2)
            self._next_lean_at=self.last_select+pause
        if browse:
            self.last_browsed_slot=slot
        self.event('hand_browse' if browse else 'lean_select',tick=s['tick'],slot=slot,card=thinking['cards'][slot]['name'],p_act=thinking.get('p_act'),channel=channel)

    def lean_taps_ok(self):
        """Idle card-selection taps during WAIT stay where cards can be dragged (a card preview, or a mouse with
        drag-to-place). Tap-only targets (Official PC, adb without previews) make no idle selection taps."""
        mouse=getattr(self,'mouse',None)
        # The IPC transport has no hover. An idle tap changes the in-game selection, even after tap fallback.
        if isinstance(getattr(mouse,'driver',None),MuMuIpcDriver):return False
        if getattr(self,'preselect_on_tap_targets',False):return True
        if getattr(self,'drag',None) is not None:return True
        return bool(mouse is not None and hasattr(mouse,'drag_play') and getattr(mouse,'glide_seconds',0)>0
                    and getattr(self,'drag_play_ok',False))

    def _frame_gap(self,mouse,channel,urgent):
        """One 60 fps frame between two taps of a play where the channel has no travel time (TAP_FRAME_GAP_S)."""
        if channel=='touch-tap':
            getattr(self,'_sleep',time.sleep)(random.uniform(*TAP_FRAME_GAP_S))
        elif channel=='windows-mouse' and mouse is not None and (urgent or isinstance(getattr(mouse,'driver',None),MuMuIpcDriver)):
            sleep=getattr(mouse,'sleep',None)
            uniform=getattr(getattr(mouse,'rng',None),'uniform',None)
            if callable(sleep) and callable(uniform):
                # Deferred event logging leaves ~0 ms before the next tap when glide_to() is skipped;
                # wait one 60 fps frame so Clash Royale renders the selection before it.
                sleep(uniform(*TAP_FRAME_GAP_S))

    def expired_before_read(self,s,timing,reason,**fields):
        """Already-expired decision: discard it before the input-specific fresh read. The observer loop still reads,
        finalizes the match and settles pending inputs on its next cycle, and the final age check stays in place.
        Exactly one discard event is written per decision (the later check is never reached)."""
        timing.mark('entry_checks')
        age_ms=(fine_clock.now_ns()-s['captured_ns'])/1e6
        if age_ms<=STALE_DECISION_MS:return False
        self.event('decision_discarded',reason=reason,tick=s['tick'],stage='before_fresh_read',
                   age_ms=round(age_ms,1),timing=timing.fields(),**fields)
        return True

    def _input_read(self,s,address,what,**fields):
        """The fresh read before an input and its first checks. Returns (fresh, stop): stop is None when the input
        may go on, else a one-item tuple holding what the send returns (the final snapshot, or None)."""
        fresh=None
        prefetch=self.__dict__.pop('_fresh_prefetch',None)
        if prefetch is not None:
            taken=prefetch.take()
            if taken is not None:
                try:fresh=self._accept_state(taken[0])
                except Exception:fresh=None       # the ordinary read below retries and raises as before
                if fresh is not None:self.__dict__['fresh_prefetch_used']=self.__dict__.get('fresh_prefetch_used',0)+1
        if fresh is None:fresh=self.snapshot(address)
        if fresh['world_address']!=s['world_address']:raise ValueError('Match changed before '+what)
        if fresh['finalized']:return fresh,(fresh,)
        last_tick=getattr(self,'last_tick',None)
        if fresh['tick']<s['tick'] or (last_tick is not None and fresh['tick']<last_tick):
            self.event('decision_discarded',reason='Clock dipped before '+what,tick=s['tick'],fresh_tick=fresh['tick'],**fields)
            return fresh,(None,)
        return fresh,None

    def send(self,s,decision,details,mask,address,raw=None,timing=None):
        timing=StageTimes(fine_clock.now_ns()) if timing is None else timing.mark('handoff')
        self.guard_policy()
        if self.stopped_now():raise ValueError('STOP requested before input')
        if self.pointer_on_game():
            self.event('decision_discarded',reason='Your pointer is on the MuMu game (cursor-free input)',tick=s['tick'],slot=decision.get('slot'))
            return
        if self.expired_before_read(s,timing,'Decision became stale before input',slot=decision.get('slot')):
            # Without the fresh read, the hand-change reconciliation below (any slot cycle or evolution change
            # clears the selection) cannot run. Invalidate the cached selection so the next PLAY selects its card.
            self.selected=None
            return
        slot=decision['slot'];cost=details['costs'][slot]
        fresh,stop=self._input_read(s,address,'input',slot=slot)
        timing.mark('fresh_read')
        if stop is not None:return stop[0]
        if getattr(self,'gestures',None) is not None:
            if self.gestures.before_play() is True:
                self.last_decision=-100
                self.event('decision_discarded',reason='Closing emote panel before input',tick=s['tick'],slot=decision.get('slot'))
                return
            if _settle_waited(self.gestures):
                # The panel's close animation was just waited out: read the game again for every check below.
                fresh,stop=self._input_read(s,address,'input',slot=slot)
                if stop is not None:return stop[0]
        # Rare race: this very check times out the play that switches the input method (the loop's own check
        # usually does it first). The switch drained queued taps after fresh was read, so read the game again.
        dragging=self.adb_drag_active()
        self.check_pending(fresh)
        if self.adb_drag_active()!=dragging:
            self.event('decision_discarded',reason='Input method changed; reading the game again before the next play',tick=s['tick'],fresh_tick=fresh['tick'],slot=slot)
            return
        if self.waiting_plays(fresh) or self.pending is not None:
            self.event('decision_discarded',reason='Earlier input still waiting for game confirmation',tick=s['tick'],fresh_tick=fresh['tick'],slot=slot)
            return
        if fresh['hand_slots']!=s['hand_slots'] or fresh['evolution_progress']!=s['evolution_progress']:
            # Previously queued plays can cycle a slot while inference runs. The
            # decision no longer describes this hand; consume no gesture, and
            # let the normal decision loop read and evaluate the current hand.
            self.selected=None
            self.event('decision_discarded',reason='Hand changed before input',tick=s['tick'],fresh_tick=fresh['tick'],slot=slot)
            return
        if not mask[decision['flat_action']]:raise ValueError('Placement is not legal')
        unsafe=unsafe_tiles(details['hand'][slot],details['forms'][slot],Encoder.enemy_deflectors(fresh))
        if unsafe is not None and unsafe[decision['row']*18+decision['col']]:
            self.event('decision_discarded',reason='Enemy Monk deflection active',tick=s['tick'],fresh_tick=fresh['tick'],slot=slot)
            return
        if raw is not None and getattr(self,'tower_spells',None) is not None and self.tower_spells.finish_changed(raw,decision,fresh):
            self.event('decision_discarded',reason='Tower finish changed before input',tick=s['tick'],fresh_tick=fresh['tick'],slot=slot)
            return
        if fresh['elixir']<cost*10000:
            self.event('decision_discarded',reason='Placement no longer affordable',tick=s['tick'],fresh_tick=fresh['tick'],slot=slot)
            return
        age_ms=(fine_clock.now_ns()-s['captured_ns'])/1e6
        timing.mark('checks')
        if age_ms>STALE_DECISION_MS:
            self.event('decision_discarded',reason='Decision became stale before input',tick=s['tick'],
                       stage='after_fresh_read',age_ms=round(age_ms,1),timing=timing.fields())
            return
        if self.pointer_on_game():
            self.event('decision_discarded',reason='Your pointer is on the MuMu game (cursor-free input)',tick=s['tick'],slot=slot)
            return
        if self.foreground()!=PACKAGE or self.stopped_now():raise ValueError('Foreground changed/stopped')
        target=screen_xy(decision['row'],decision['col']);x=(335,540,740,945)[slot]
        drag=getattr(self,'drag',None)
        mouse=getattr(self,'mouse',None)
        # A chosen action must not wait for a cosmetic preview cancellation,
        # including a cancellation triggered by observe() before matching it.
        with input_priority(mouse,True):
            if drag is not None:drag.observe(fresh)
            held_exact=drag is not None and drag.matches(fresh,decision)
            held_card=not held_exact and drag is not None and hasattr(drag,'matches_card') and drag.matches_card(fresh,decision)
            held=held_exact or held_card
            if drag is not None and not held:drag.cancel('A different play was chosen')
        uncertain=self.unknown_selection()
        preselected=not uncertain and self.selected is not None and self.selected==(slot,fresh['hand_slots'][slot])
        deck_list=fresh.get('deck') or []
        deck_idx=fresh['hand_slots'][slot]
        card_id=deck_list[deck_idx]['card_id'] if 0<=deck_idx<len(deck_list) else None
        from .memory_policy import CARD_KIND
        drag_prob=IPC_TAP_DRAG_PROB if self.ipc_fast_taps(mouse) else 0.90 if CARD_KIND.get(card_id)=='spell' else 0.82
        urgent=urgent_threat(fresh)
        # A preselection is only our record of an earlier WAIT tap; the game never confirms it, and the memory
        # reader cannot see which card Clash Royale has selected. When that tap was lost, an arena tap alone casts
        # whatever card was selected before (G-639: 11 of 14,186 preselected plays on 2026-12-05, about 9 times the
        # tap-select rate). So a preselected play selects its card again in a way that is right whatever is
        # selected now: a drag from the card when the mouse can drag (as most mouse plays already do), otherwise
        # a tap on another card and then on this one (a second tap on the selected card would deselect it).
        use_drag_play=(
            (drag is not None or getattr(self,'drag_play_ok',False)) and mouse is not None and hasattr(mouse,'drag_play')
            and not held and getattr(mouse,'glide_seconds',0)>0
            and urgent is None and (preselected or uncertain or mouse.rng.random()<drag_prob)
        )
        adb_drag=not held and not use_drag_play and self.adb_drag_active()
        reselect=preselected and not held and not use_drag_play and not adb_drag
        method='held-preview/release' if held_exact else 'held-preview/move-release' if held_card else 'drag-place' if use_drag_play else 'adb-drag-place' if adb_drag else 'reset-selection/tap-place' if uncertain else 'reselect/tap-place' if reselect else 'tap-select/tap-place'
        action=dict(kind='PLAY',method=method,number=self.plays+1,slot=slot,deck_slot=s['hand_slots'][slot],name=details['hand'][slot],form=details['forms'][slot],
                    target=target,decision=decision,tick=s['tick'],elixir_before=fresh['elixir'],age_ms=age_ms,urgent=urgent,sent_at=time.monotonic(),
                    preselected=preselected)
        # Consume before input: the play is counted in memory now, and its log line is written as soon as the
        # gesture ends, so no disk write sits between the decision and the touch. Never automatically retry an
        # uncertain gesture.
        cancelled=False
        with self.events_after_gesture():
            self.event('input_consumed',action=action)
            self.plays+=1
            self.guard_policy()
            timing.mark('prepare')
            with input_priority(mouse, urgent is not None):
                if held:
                    from .touch_stream import TouchCancelled
                    try:channel=drag.release(fresh,decision) if held_exact else drag.move_and_release(fresh,decision)
                    except TouchCancelled as error:
                        # Cancellation is positively known, rather than an uncertain UP.
                        # Do not retry this consumed action; evaluate a fresh snapshot.
                        drag.held=None;drag.disabled=True;drag.touch.close();self.selected=None
                        drag.selection_uncertain=True
                        self.event('input_cancelled_before_release',action=action,tick=fresh['tick'],reason=str(error)+'; reevaluate without sending another gesture')
                        cancelled=True
                elif use_drag_play:
                    channel=mouse.drag_play(x,1700,target[0],target[1])
                    self.selection_restored()
                elif adb_drag:
                    channel=self.adb_drag(x,1700,target[0],target[1])
                    self.selection_restored()
                else:
                    if uncertain or reselect:
                        other=self.other_card_slot(slot,fresh,details['costs'])
                        first=self.tap((335,540,740,945)[other],1700,urgent=urgent is not None)
                        self.event('card_selection_reset',action=action,tick=fresh['tick'],slot=slot,other_slot=other,
                                   reason='Preview/chat left the visual selection uncertain' if uncertain else
                                   'Preselection is unconfirmed; select the card again before the arena tap')
                        if first=='touch-tap' or isinstance(getattr(mouse,'driver',None),MuMuIpcDriver):
                            self._frame_gap(mouse,first,False)
                    channel=self.tap(x,1700,urgent=urgent is not None)
                    self.event('card_selection_tap_sent',action=action,channel=channel)
                    self._frame_gap(mouse,channel,urgent is not None)
                    channel=self.tap(target[0],target[1],urgent=urgent is not None)
                    self.selection_restored()
            if not cancelled:timing.mark('gesture')
        if cancelled:
            log_error=self.__dict__.pop('_held_log_error',None)
            if log_error is not None:raise log_error
            return
        self.selected=None
        self.selection_restored()
        gesture_ticks=max(0,int((time.monotonic()-action['sent_at'])*20))
        sent_tick=fresh['tick']+gesture_ticks
        # A new play from this slot makes a late hand cycle there ambiguous: stop watching the old one. A watch left by
        # a wrong-slot cast is only good for forgiving that play while no other play has been sent, so it ends here
        # for every slot: otherwise it would explain away the next play's own wrong cast from that slot.
        self.late_watch=[lw for lw in self.__dict__.get('late_watch') or [] if lw['slot']!=slot and not lw.get('wrong_cast')]
        self.settle_watch=[sw for sw in self.__dict__.get('settle_watch') or [] if sw['slot']!=slot]
        self.waiting.append(dict(slot=slot,deck_slot=s['hand_slots'][slot],name=details['hand'][slot],cost=cost,
                                 channel=channel,adb_tap=self.adb_input() and method in ADB_TAP_METHODS,adb_drag=method=='adb-drag-place',
                                 ipc_tap=method=='tap-select/tap-place' and isinstance(getattr(mouse,'driver',None),MuMuIpcDriver),
                                 x=decision['col']*1000+500,y=decision['row']*1000+500,tick=sent_tick,action=action,
                                 last_elixir=fresh['elixir'],entity_ids_before=[u['object_id'] for u in fresh.get('entities',[]) if u['owner']==fresh['own']],
                                 hand_before=list(fresh['hand_slots']),hand_names=list(details['hand']),card_id=card_id))
        # Our spell's landing point goes on its projectile rows, as in training (G-280).
        if hasattr(getattr(self,'encoder',None),'note_cast'):self.encoder.note_cast(card_id,decision['col']*1000+500,decision['row']*1000+500,sent_tick)
        if raw is not None and getattr(self,'tower_spells',None) is not None:
            self.tower_spells.note_sent(raw,decision,sent_tick)
        self.event('input_sent_unconfirmed',action=action,channel=channel,sent_tick=sent_tick,timing=timing.fields())
        log_error=self.__dict__.pop('_held_log_error',None)
        if log_error is not None:raise log_error

    @staticmethod
    def hand_costs(s):
        """Elixir cost of each hand slot from the card table (None when the card is unknown)."""
        from .memory_policy import CARDS
        deck=s.get('deck') or []
        costs=[]
        for index in s.get('hand_slots') or []:
            card=deck[index]['card_id'] if 0<=index<len(deck) else None
            costs.append(CARDS[card][1] if card in CARDS else None)
        return costs

    def other_card_slot(self,slot,fresh,costs):
        """The card to tap before our own so the game's selection is known (a second tap on a selected card would
        deselect it). If our own tap is then lost, the arena tap casts whichever card is selected, so pick the one
        that casts the least: first a card we cannot pay for now (it casts nothing; the dearest, which stays out of
        reach longest), else the cheapest troop, then a building, and a spell last (a spell thrown at our tile is
        the worst loss). Ties go to the next slot in order. A slot that a late or settling play is still being watched
        on comes last whatever it holds: a cast from it would be read as that old play landing and hide a wrong cast."""
        from .memory_policy import CARD_KIND
        deck=fresh.get('deck') or [];hand=fresh['hand_slots'];elixir=fresh['elixir']
        watched={w['slot'] for w in self.__dict__.get('late_watch') or []}|{w['slot'] for w in self.__dict__.get('settle_watch') or []}
        def rank(i):
            return (i in watched,)+rank_card(i)
        def rank_card(i):
            index=hand[i] if i<len(hand) else None
            card_id=deck[index]['card_id'] if index is not None and 0<=index<len(deck) else None
            cost=costs[i] if i<len(costs) else None
            if cost is not None and cost*10000>elixir+RESELECT_ELIXIR_MARGIN:return (0,-cost)
            danger={'troop':0,'building':1,'spell':2}.get(CARD_KIND.get(card_id),1)
            return (1,danger,cost if cost is not None else 99)
        return min((i for i in ((slot+k)%4 for k in (1,2,3))),key=rank)

    def miner_ability_spent(self,ability):
        return ability.get('champion')=='MightyMiner' and getattr(self,'miner_ability_press',None) is not None

    def mask_blocked_abilities(self,s,mask):
        blocked=getattr(self,'ability_blocked',())
        for ability in s.get('abilities',[]):
            if self.miner_ability_spent(ability) or (blocked and (ability['controller'],ability['unit']) in blocked):
                mask[1+4*576+ability['slot']]=False

    def send_ability(self,s,decision,mask,address,timing=None):
        timing=StageTimes(fine_clock.now_ns()) if timing is None else timing.mark('handoff')
        if self.pointer_on_game():
            self.event('decision_discarded',reason='Your pointer is on the MuMu game (cursor-free input)',tick=s['tick'],ability=decision.get('ability'))
            return
        with input_priority(getattr(self,'mouse',None),True):
            if getattr(self,'drag',None) is not None:self.drag.cancel('Ability chosen')
        self.guard_policy()
        if self.stopped_now():raise ValueError('STOP requested before ability')
        slot=decision['ability']
        if slot!=0 or not mask[decision['flat_action']]:raise ValueError('Unsupported ability slot')
        before=next((a for a in s['abilities'] if a['slot']==slot),None)
        if self.expired_before_read(s,timing,'Decision became stale before ability input',ability=slot):return
        fresh,stop=self._input_read(s,address,'ability input',ability=slot)
        timing.mark('fresh_read')
        if stop is not None:return stop[0]
        if getattr(self,'gestures',None) is not None:
            if self.gestures.before_play() is True:
                self.last_decision=-100
                self.event('decision_discarded',reason='Closing emote panel before ability input',tick=s['tick'],ability=decision.get('ability'))
                return
            if _settle_waited(self.gestures):
                fresh,stop=self._input_read(s,address,'ability input',ability=slot)
                if stop is not None:return stop[0]
        self.check_pending(fresh)
        if self.waiting_plays(fresh) or self.pending is not None:
            self.event('decision_discarded',reason='Earlier input still waiting for game confirmation',tick=s['tick'],fresh_tick=fresh['tick'],ability=slot)
            return
        a=next((a for a in fresh['abilities'] if a['slot']==slot),None)
        reason=('Ability no longer ready' if not before or not a or not a['ready'] or a['charges']<1
                else 'Mighty Miner ability already tapped this deployment' if self.miner_ability_spent(a)
                else 'Ability carrier changed' if (a['controller'],a['unit'])!=(before['controller'],before['unit'])
                else 'Ability no longer affordable' if fresh['elixir']<a['cost']*10000 else None)
        if reason:
            self.event('decision_discarded',reason=reason,tick=s['tick'],fresh_tick=fresh['tick'],ability=slot)
            return
        carrier=self.ability_carrier(fresh,a)
        if carrier is not None and carrier.get('state')==DEPLOYING_STATE:
            # Window 4: 6 of 46 no-threat casts went out while the hero was still deploying, 3 with no effect.
            # Hold the command; once the hero has deployed the policy must choose it again (review_ability_hold).
            self.hold_ability(s,fresh,a,carrier)
            return
        age=(fine_clock.now_ns()-s['captured_ns'])/1e6
        timing.mark('checks')
        if age>STALE_DECISION_MS:
            self.event('decision_discarded',reason='Decision became stale before ability input',tick=s['tick'],
                       stage='after_fresh_read',age_ms=round(age,1),timing=timing.fields())
            return
        if self.pointer_on_game():
            self.event('decision_discarded',reason='Your pointer is on the MuMu game (cursor-free input)',tick=s['tick'],ability=slot)
            return
        if self.stopped_now() or self.foreground()!=PACKAGE:raise ValueError('Stopped or game lost foreground before ability input')
        action=dict(kind='ABILITY',number=self.plays+1,slot=slot,name=a['champion']+' ability',controller=a['controller'],unit=a['unit'],
            cost=a['cost'],charges=a['charges'],decision=decision,target=[980,1440],tick=s['tick'],sent_tick=fresh['tick'],
            elixir_before=fresh['elixir'],age_ms=age,sent_at=time.monotonic())
        hold=getattr(self,'ability_hold',None)
        if hold is not None:
            if (hold['controller'],hold['unit'])==(a['controller'],a['unit']):
                action['held_from_tick']=hold['tick']
                self._hold_stats()['released']+=1
                self.event('ability_hold_released',tick=fresh['tick'],held_from_tick=hold['tick'],
                           held_ticks=fresh['tick']-hold['tick'],champion=hold['champion'],unit=hold['unit'],repeats=hold['repeats'])
                self.ability_hold=None
            else:
                self.abandon_ability_hold(fresh,'Another hero ability was sent')
        # As for cards: the press is counted in memory before the tap, and its log lines are written and flushed as
        # soon as the tap ends (events_after_gesture), so no disk flush sits between the decision and the press.
        with self.events_after_gesture():
            self.event('ability_input_consumed',action=action)
            self.plays+=1;self.pending=action
            self.guard_policy()
            # A lost acknowledgement or flickering button cannot restore a single-use ability.
            if a['champion']=='MightyMiner':
                self.miner_ability_press=action['number']
            urgent=urgent_threat(fresh) is not None
            timing.mark('prepare')
            channel=self.tap(980,1440,urgent=urgent)
            timing.mark('gesture')
        self.event('ability_sent_unconfirmed',action=action,channel=channel,timing=timing.fields())
        log_error=self.__dict__.pop('_held_log_error',None)
        if log_error is not None:raise log_error

    @staticmethod
    def ability_carrier(s,ability):
        unit=ability.get('unit')
        if not isinstance(unit,int) or unit<0:return None
        return next((e for e in s.get('entities') or () if e.get('object_id')==unit),None)

    def _hold_stats(self):
        return self.__dict__.setdefault('ability_hold_stats',dict(held=0,released=0,abandoned=0))

    def hold_ability(self,s,fresh,ability,carrier):
        """Keep one chosen ability command while its hero is still deploying; logged once per hold."""
        hold=getattr(self,'ability_hold',None)
        key=(ability['controller'],ability['unit'])
        if hold is not None and (hold['controller'],hold['unit'])==key:
            hold['repeats']+=1
            return
        if hold is not None:self.abandon_ability_hold(fresh,'Another hero ability was chosen')
        self.ability_hold=dict(controller=ability['controller'],unit=ability['unit'],champion=ability.get('champion'),
                               slot=ability['slot'],tick=fresh['tick'],decision_tick=s['tick'],repeats=0)
        self._hold_stats()['held']+=1
        self.event('ability_held',reason='Hero still deploying',tick=s['tick'],fresh_tick=fresh['tick'],ability=ability['slot'],
                   champion=ability.get('champion'),unit=ability['unit'],deploy_ms=carrier.get('deploy_ms'))

    def abandon_ability_hold(self,s,reason,**fields):
        hold=getattr(self,'ability_hold',None)
        if hold is None:return
        self.ability_hold=None
        self._hold_stats()['abandoned']+=1
        tick=s.get('tick') if isinstance(s,dict) else getattr(self,'last_tick',None)
        self.event('ability_hold_abandoned',reason=reason,tick=tick,held_from_tick=hold['tick'],champion=hold['champion'],
                   unit=hold['unit'],repeats=hold['repeats'],**fields)

    def review_ability_hold(self,s,decision):
        """At each decision while an ability is held: keep it while the hero deploys; once deployed it is sent
        only if the policy's next decision chooses the ability again (send_ability), otherwise it is abandoned and
        logged. A later ABILITY choice is then an ordinary new command, not a release."""
        hold=getattr(self,'ability_hold',None)
        if hold is None:return
        a=next((a for a in s.get('abilities') or () if (a.get('controller'),a.get('unit'))==(hold['controller'],hold['unit'])),None)
        if a is None or not a.get('ready') or (a.get('charges') or 0)<1:
            return self.abandon_ability_hold(s,'Ability no longer ready')
        carrier=self.ability_carrier(s,a)
        if carrier is not None and carrier.get('state')==DEPLOYING_STATE:return
        if decision.get('kind')!='ABILITY':
            if hold.get('chosen_after_deploy'):
                # Chosen again once deployed, but that send was discarded (its decision_discarded event says why).
                self.abandon_ability_hold(s,'Chosen again once deployed but not sent',chosen=decision.get('kind'))
            else:
                self.abandon_ability_hold(s,'Not chosen again once the hero deployed',chosen=decision.get('kind'))
        else:
            hold['chosen_after_deploy']=True

    def ability_record(self,s,mask,decision):
        """G-284: at each decision, the hero the game links to our ability button (its unit, state, charges),
        whether the button is open in the network's mask, and the network's P(ability) when the policy reports
        one. None while no hero is linked and the button is closed. Also feeds the per-game summary."""
        first=1+4*576
        keys=('slot','champion','unit','controller','state','ready','charges','cooldown_ms','cost')
        linked=[dict({k:a.get(k) for k in keys},in_vocabulary=a.get('champion') in getattr(getattr(self,'encoder',None),'ids',{}))
                for a in s.get('abilities',[])]
        is_open=[k for k in range(len(mask)-first) if mask[first+k]]
        if not linked and not is_open:return None
        st=self.__dict__.setdefault('ability_stats',dict(first_linked_tick=None,heroes=[],open_decisions=0,p=[],chosen=0))
        if linked and st['first_linked_tick'] is None:st['first_linked_tick']=s['tick']
        for a in linked:
            if a['champion'] not in st['heroes']:st['heroes'].append(a['champion'])
        p=decision.get('p_ability')
        if is_open:
            st['open_decisions']+=1
            if p is not None:st['p'].append(float(p))
        st['chosen']+=decision.get('kind')=='ABILITY'
        return dict(linked=linked,open=bool(is_open),p=p)

    def ability_summary(self):
        st=getattr(self,'ability_stats',None)
        if not st:return dict(first_linked_tick=None,heroes=[],open_decisions=0,chosen=0,p_known=0,p_max=None,p_mean=None)
        p=st['p']
        return dict(first_linked_tick=st['first_linked_tick'],heroes=st['heroes'],open_decisions=st['open_decisions'],chosen=st['chosen'],
                    p_known=len(p),p_max=max(p) if p else None,p_mean=sum(p)/len(p) if p else None)

    def _wait_ended(self,res,waiting_reason,start,*,arena_seen,searching=False):
        """Tag a result whose battle was never played: what the wait saw, so the session can say plainly what happened
        (no match came, or a match started that could not be read) and whether the AI played. A deck stop is not one."""
        if isinstance(res,dict) and UNSUPPORTED_DECK_READ not in str(waiting_reason or ''):
            res['wait_ended']=dict(arena_seen=bool(arena_seen),searching=bool(searching),seconds=round(time.monotonic()-start,1))
        return res

    def _finish(self,reason,state=None,*,terminal=False):
        # The attach loop's stop check must not outlive it on any reader it touched (a later game may reuse one).
        for rd in list(getattr(self,'_attach_armed',None) or [])+[getattr(self,'reader',None)]:
            if rd is not None and getattr(rd,'abort_check',None) is not None:
                try:rd.abort_check=None
                except AttributeError:pass
        self._attach_armed=[]
        self._terminal_stop=bool(terminal)
        res=self.finish(reason) if state is None else self.finish(reason,state)
        if isinstance(res,dict):
            if terminal:res['terminal']=True
            else:res.setdefault('terminal',False)
        return res

    def _close_reader(self):
        reader=getattr(self,'reader',None)
        if reader is None:return
        owner=getattr(self,'_reader_session',None)
        if owner is not None and owner.owns(reader):owner.discard()
        else:reader.close()

    def finish(self,reason,state=None):
        if hasattr(getattr(self,'policy',None),'set_match_active'):
            self.policy.set_match_active(False)
        if getattr(self,'drag',None) is not None:self.drag.close();self.drag=None
        owner=getattr(self,'_reader_session',None)
        if (getattr(self,'reader',None) is not None and hasattr(self.reader,'close')
                and not (owner is not None and owner.owns(self.reader))):
            try:self._close_reader()
            except Exception:pass
        feed=getattr(self.encoder,'feed',None)
        for w in self.waiting:
            if not w.get('confirmed') and not w.get('late'):
                w['late']=True;self.unconfirmed=getattr(self,'unconfirmed',0)+1
                self.event('placement_unconfirmed',action=w['action'],tick=self.last_tick,reason='Battle controller ended before confirmation')
        if getattr(self,'ability_hold',None) is not None:
            self.abandon_ability_hold(state,'Battle ended while the ability was held')
        result=dict(reason=reason,terminal=bool(getattr(self,'_terminal_stop',False)),inputs=self.plays,confirmed=self.confirmed,last_tick=self.last_tick,
                    unconfirmed=getattr(self,'unconfirmed',0),abilities_unconfirmed=getattr(self,'abilities_unconfirmed',0),wrong_slot_casts=getattr(self,'wrong_slot_casts',0),
                    fast_tap_fallback=(('reverted' if self.tap_state().get('reverted') else 'drag' if self.tap_state()['active'] else 'off')
                                       if self.adb_input() else 'off'),
                    fast_tap_switches=self.tap_state().get('switches',0) if self.adb_input() else 0,
                    fast_tap_retry_skipped=bool(self.tap_state().get('retry_skipped')) if self.adb_input() else False,
                    enemy_troop_delays=list(feed.delays) if feed else [],
                    abilities_confirmed=self.abilities_confirmed,
                    ability_summary=self.ability_summary(),
                    pending=self.pending,armed=self.arm,training_touched=False,autonomous_skill_verified=False)
        skips=self.ability_skip_summary()
        if skips:result['ability_slots_skipped']=skips
        if getattr(self,'observed_deck_slots',None):result['deck_slots']=self.observed_deck_slots
        if getattr(self,'ability_hold_stats',None):result['ability_holds']=dict(self.ability_hold_stats)
        clock=getattr(getattr(self,'encoder',None),'clock',None)
        if isinstance(clock,MatchClock) and clock.deviated:result['match_clock']=clock.summary()
        combat_decode=self.combat_decode_summary()
        if combat_decode is not None:result['combat_decode']=combat_decode
        if state:
            result.update(tower_outcome(state,self.encoder.towers))
            result['final_towers']=[dict(name=u['name'],own=u['owner']==state['own'],hp=u['hp'],max_hp=u['max_hp'],
                x=Encoder.canonical(u,state['own'])[0]) for u in state['entities'] if u['name'] in ARENA_TOWERS]
        hl_ctx=getattr(self,'high_level_context',None)
        hl_ctx=hl_ctx if isinstance(hl_ctx,dict) else {}
        effective_mode='unknown' if getattr(self,'joined_running',False) else getattr(self,'mode',None)
        hl=classify_match(
            mode=effective_mode,
            outcome=result.get('outcome'),
            pre_match_medals=hl_ctx.get('pre_match_medals'),
            session_medals=hl_ctx.get('session_medals'),
            medals_source=hl_ctx.get('medals_source'),
            opponent_rank=getattr(self,'opponent_rank',None) if getattr(self,'opponent_rank',None) is not None else hl_ctx.get('opponent_rank'),
            gc_wins=hl_ctx.get('gc_wins'),
            gc_losses=hl_ctx.get('gc_losses'),
        )
        if (hl['high_level_opponent'] or hl['high_level_loss'] or hl['pre_match_medals'] is not None
                or hl['opponent_rank'] is not None or hl['gc_wins'] is not None or hl['gc_losses'] is not None):
            result['high_level']=hl
        if getattr(self,'gestures',None) is not None:
            try:self.gestures.finish(state,self._capture_screen_file)
            except Exception as error:self.event('friendly_emote_skipped',reason=str(error))
        self.save('result.json',result);self.event('stopped',**result)
        self._flush_log_writer()
        self.log.flush()
        try:self._capture_screen_file(self.folder/'end-screen.png')
        except Exception:pass
        exports=getattr(self,'replay_exports',None)
        if exports is not None:
            exports.submit(self.folder,result)
            return result
        try:
            result['replay']=live_replay.export(self.folder)
        except Exception as ex:
            result['replay_export_error']=str(ex)
            self.save('replay-export-error.json',dict(error=str(ex),source_events_preserved=True))
        self.save('result.json',result)
        return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True)
    p.add_argument('--early-deployments',action='store_true',help='Experimental earlier enemy-play tokens; separate calibrated helper required')
    p.add_argument('--assist-friendly',action='store_true')
    p.add_argument('--confirm-manual-friendly',action='store_true')
    a=p.parse_args()
    Run(a.out,a.assist_friendly,'friendly',early_deployments=a.early_deployments,manual_friendly_confirmed=a.confirm_manual_friendly).run()


if __name__=='__main__':main()
