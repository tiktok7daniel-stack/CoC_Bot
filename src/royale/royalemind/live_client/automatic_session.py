"""Restored bounded navigation around the rebuilt battle controller."""
from datetime import datetime,timezone
import gc
import json
import math
import shutil
import time
from .install_config import ROOT
from .access_client import AccessError
from .navigation import Navigator,PopupUnclosedError
from .match_result import record_result
from .high_level import MAX_PLAY_AGAIN_CARRYOVER
from .session_limits import ALL_FIELDS,CHALLENGE_MODES,Limits,check_free_disk_space,is_terminal_battle_error
from .between_telemetry import BetweenTally,write_session_end
from .between_matches import ASSISTED_RETURNS_BEFORE_OFF,BetweenMatches,MenuVisitError,MenuVisits,repeat_allowed
from .queue_tips import QueueTips,enabled as queue_tips_enabled
from .free_play import wait_for_turn,turn_note,settle_turn,TIME_UP,PLACE_LOST,QueueWatch,queue_stage
from . import server_wait
from .win_swing import decision_win_pct

MAX_CONSECUTIVE_RECOVERIES=3
ATTACH_FAILURES_MAX_BYTES=256*1024


def note_attach_failure(record,path=None):
    """An attach that never reached match_verified (the attach timeout, a stop, a Battle press that started nothing)
    makes no replay, so it would stay invisible: keep one line about it in a small local file. Local only; the
    record holds no account data (route, seconds, the controller's own reason text, cut short)."""
    path=path or ROOT/'runtime/attach-failures.jsonl'
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        line=json.dumps(record,separators=(',',':'))+'\n'
        if path.exists() and path.stat().st_size+len(line)>ATTACH_FAILURES_MAX_BYTES:
            kept=path.read_text(encoding='utf-8',errors='replace').splitlines(keepends=True)
            kept=kept[len(kept)//2:]                  # keep the newer half: the file stays small
            path.write_text(''.join(kept),encoding='utf-8')
        with path.open('a',encoding='utf-8') as log:log.write(line)
    except Exception:
        pass


# The stop notice when a battle was never played (memory_play marks such a result with wait_ended). Plain words: what
# happened, whether the AI played, what to do. Translated in desktop-ui/src/lib/i18n.ts: change both together.
ATTENTION_FAILED='AI inputs have stopped. Check MuMu and finish any active battle yourself. No further match will start. '
ATTENTION_QUEUE_TOO_LONG=('The game was still searching for an opponent after a long wait, so LarryZero stopped waiting. '
                          'The AI did not play. If a match starts now, play it yourself. No further match will start.')
ATTENTION_NO_MATCH=('No match started after Battle was pressed, so LarryZero stopped waiting. The AI did not play. '
                    'If a match is running, play it yourself. No further match will start.')
ATTENTION_UNREADABLE=('The match started, but LarryZero could not read the game in time, so the AI did not play this match. '
                      'Finish it yourself. No further match will start.')


def stop_attention(result,why):
    """(kind, message) for the failed-stage notice. kind is 'no_match' (no battle came: the queue ran too long or nothing
    started), 'unreadable' (a battle was on screen but could not be read, so it went unplayed) or None (anything else,
    worded as before)."""
    ended=result.get('wait_ended') if isinstance(result,dict) else None
    if isinstance(ended,dict) and not result.get('inputs'):
        if ended.get('arena_seen'):
            # Screen vision is no longer offered, so no observer hint is added: the notice alone says what to do.
            return 'unreadable',ATTENTION_UNREADABLE
        return 'no_match',(ATTENTION_QUEUE_TOO_LONG if ended.get('searching') else ATTENTION_NO_MATCH)
    return None,ATTENTION_FAILED+why


def _short(text,limit=240):
    return None if text is None else str(text)[:limit]


def _has_outcome_or_count_limit(limits):
    """True when any configured stop limit depends on verified match counts or outcomes."""
    return any(
        getattr(limits,field,None) is not None
        for field in ('games','wins','losses','win_streak','loss_streak','challenges_won')
    )

class LiveLimits:
    """Watches an optional `.limits.json` sidecar and reloads validated `Limits` only when its mtime changes."""
    def __init__(self,request,path):
        self._request=request
        self._path=path
        self._mtime_ns=None
        self.current=request

    def refresh(self):
        try:mtime_ns=self._path.stat().st_mtime_ns
        except OSError:return self.current
        if mtime_ns==self._mtime_ns:return self.current
        try:
            data=json.loads(self._path.read_text(encoding='utf-8'))
            if not isinstance(data,dict):return self.current
            until_stopped=data.get('until_stopped',False)
            updated=Limits(
                mode=self._request.mode,
                early_deployments=self._request.early_deployments,
                reenter_challenges=self._request.reenter_challenges,
                until_stopped=until_stopped,
                **{k:data.get(k) for k in ALL_FIELDS},
            ).validate()
        except Exception:
            return self.current
        self.current=updated
        self._mtime_ns=mtime_ns
        return self.current

# Scheduled AFK breaks (opt-in, request.afk_play_minutes / afk_break_minutes). The wait is cut into slices of at most
# AFK_BREAK_SLICE_SECONDS, each re-checking Stop, finish-after-match and the stop limits, and the note is published again
# at least every AFK_BREAK_NOTE_SECONDS (and whenever the minutes left change). Nothing is sent to the game meanwhile.
AFK_BREAK_SLICE_SECONDS=1.
AFK_BREAK_NOTE_SECONDS=30.
AFK_BREAK_DONE='AFK break finished; resuming session.'


def afk_break_note(minutes):
    """The status line during a break (session log and status.json). The app shows its own translated words from
    afk_break_seconds_left (desktop-ui/src/screens/Play.tsx)."""
    return f'Taking an AFK break. Resuming in about {minutes} min.'


def _afk_sleep(seconds):
    time.sleep(seconds)


class AfkBreaks:
    """When the next break is due and the break itself. Only ever runs between matches, after the session's own stop
    checks; a battle in progress is never interrupted. The play clock starts with the session and restarts when a break
    ends."""
    def __init__(self,play_minutes,break_minutes,started,clock=None,sleep=None):
        on=type(play_minutes) is int and type(break_minutes) is int and play_minutes>0 and break_minutes>0
        self.play_seconds=play_minutes*60 if on else None
        self.break_seconds=break_minutes*60 if on else None
        self.last_break_end=started
        self._clock=clock;self._sleep=sleep
        self.taken=0

    @property
    def enabled(self):
        return self.play_seconds is not None

    def now(self):
        return self._clock() if self._clock is not None else time.monotonic()

    def played_seconds(self):
        return max(0.,self.now()-self.last_break_end)

    def due(self):
        return self.enabled and self.played_seconds()>=self.play_seconds

    def take(self,stop_reason,on_note):
        """Waits the break out. Returns None when it ran to the end (the play clock restarts then), or the stop reason
        that ended it early. on_note(minutes_left, seconds_left) publishes the status; no game input is ever sent here."""
        sleep=self._sleep or _afk_sleep
        end=self.now()+self.break_seconds
        shown=None;shown_at=None
        while True:
            stop=stop_reason()
            if stop:return stop
            now=self.now();left=end-now
            if left<=0:break
            minutes=max(1,math.ceil(left/60))
            if shown is None or minutes!=shown or now-shown_at>=AFK_BREAK_NOTE_SECONDS:
                on_note(minutes,int(math.ceil(left)));shown=minutes;shown_at=now
            sleep(min(AFK_BREAK_SLICE_SECONDS,left))
        stop=stop_reason()
        if stop:return stop
        self.last_break_end=self.now();self.taken+=1
        return None


def screen_log_fields(fields):
    """A between-match screen step for the session log: its own fields without the keys the log line sets itself
    (kind, game, mode, at), which would otherwise collide and drop the line."""
    return {k:v for k,v in fields.items() if k not in ('kind','game','mode','at')}


def run_automatic(session):
    request=session.request
    live_limits=LiveLimits(request,session.folder.with_suffix('.limits.json'))
    afk=AfkBreaks(getattr(request,'afk_play_minutes',None),getattr(request,'afk_break_minutes',None),session.started)
    def reason():
        if session.stopped():return 'Stop now requested'
        if session.folder.with_suffix('.finish').exists():return 'Finished current match as requested'
        return live_limits.refresh().reason(session.stats,time.monotonic()-session.started)
    controller=None
    session_policy=None
    tally=None;in_match=[False]      # between-match telemetry: the counts, and whether the stop came inside a match
    from .reader_session import ReaderSession
    reader_session=ReaderSession()
    from .replay_export import ReplayExports
    replay_exports=ReplayExports()
    session.replay_exports=replay_exports
    mouse=None
    try:
        if request.deck_id is None:raise ValueError('Choose and confirm your active trained deck in Setup before automatic matchmaking.')
        from .platform_os import lock_file
        session.lock=(ROOT/'runtime/live-client-control.lock').open('a+b')
        try:lock_file(session.lock)
        except OSError:raise ValueError('Another LarryZero controller is running.')
        if session.stopped():raise ValueError('Stop now requested')
        check_free_disk_space(ROOT)
        mouse=None
        window_capture=None
        calibration=None
        if request.target_mode=='pc':
            from .pc_window import PCDevice
            from .window_capture import WindowCapture
            from .mouse_input import MouseController
            device=PCDevice()
            calibration=device.verify_calibration(require_root=False)
            window_capture=WindowCapture(device)
            window_capture.calibrate()
            mouse=MouseController(device,window=window_capture.window)
            mouse.verify_ready()
            nav=Navigator(device,request.mode,session.folder,session.stopped,mouse=mouse,window_capture=window_capture)
        else:
            from .device import Device
            from .mumu_memory import mumu_host_ram
            host=mumu_host_ram(request.observer_mode)    # MuMu read through the PC's own RAM: no root, no ADB for memory
            require_adb=not (request.input_mode in ('mouse','window') and (request.observer_mode=='vision' or host))
            device=Device(require_adb=require_adb) if not require_adb else Device()
            calibration=device.verify_calibration(require_root=request.observer_mode!='vision' and not host)
            if request.input_mode in ('mouse','window'):
                from .mouse_input import MouseController
                mouse=MouseController(device,background=request.input_mode=='window');mouse.verify_ready()
                if request.observer_mode=='vision' or host:
                    from .window_capture import WindowCapture
                    window_capture=WindowCapture(device,window=getattr(mouse.window,'base',mouse.window))
                    window_capture.screen_fallback=request.input_mode!='window'
                nav=Navigator(device,request.mode,session.folder,session.stopped,mouse=mouse,window_capture=window_capture)
            else:
                nav=Navigator(device,request.mode,session.folder,session.stopped)
        def require_continue():
            stop=reason()
            if stop:raise ValueError(stop)
        def server_gate(policy,phase):
            # docs/DRAIN.md: a server that is updating, or runs another model, is waited out between matches,
            # before any matchmaking input. A match in progress never comes through this check.
            def waiting(error):
                session.state.update(server_update=True,server_update_app=False,connection_detail=None,attention=None)
                session.publish(server_wait.PHASE,server_wait.NOTE)
                boundary_event('server_update_wait',code=error.code)
            def needs_app(text):
                # The server is up on a model this copy is not pinned to: only an app update brings it back.
                session.state.update(server_update=True,server_update_app=True)
                session.publish(server_wait.PHASE,text)
                boundary_event('server_update_needs_app')
            def resumed():
                session.state.update(server_update=False,server_update_app=False)
                session.publish(phase)
                boundary_event('server_update_resumed')
            client_config=getattr(getattr(policy,'client',None),'config',None)
            service_url=client_config.get('service_url') if isinstance(client_config,dict) else None
            server_wait.wait_for_server(
                lambda:policy.verify_active(max_age=3.0,check_model=True,new_match=True),
                health=server_wait.health_reader(service_url) if service_url else (lambda:None),
                expected=getattr(policy,'manifest',None),on_wait=waiting,on_resume=resumed,on_update_needed=needs_app,
                stop_reason=reason)
        def before_match():
            require_continue()
            if controller is not None:
                if hasattr(controller.policy,'verify_active'):
                    server_gate(controller.policy,'Starting match')
                else:
                    controller.guard_policy()
            # Free play: check the grant at the matchmaking tap itself (Battle, Play Again, or the retry), so a sleep
            # anywhere before it never starts a match on an old grant. Within a minute of a check it changes nothing.
            # It never waits here (the screen just verified could change meanwhile): a place lost to idling stops
            # the session before the tap.
            wait_for_turn(queue_note,reason,wait=False,refused=PLACE_LOST)
            require_continue()
        nav.before_match=before_match
        nav.can_continue=require_continue
        def match_attempt():
            # Keep the pre-dispatch critical section purely in memory (no blocking status-file I/O
            # between the final can_continue() check and input dispatch).
            session.state['match_started_utc']=datetime.now(timezone.utc).isoformat()
            session.state['battle_requested']=True
        nav.on_match_attempt=match_attempt
        planner=BetweenMatches();queue_tips=QueueTips() if queue_tips_enabled() else None;next_again=False;unstarted=[0];consecutive_recoveries=[0]
        unchecked=[None]   # the next battle's mode was not seen in a lobby (a joined battle, or Play Again after one)
        queued=[False]
        queue_watch=QueueWatch();pending_queue=[None]
        def queue_state(view):
            # The free queue is not "connecting to battle": the app shows the place in line (and, in a busy region, that
            # region and the wait), or that the region is paused by the owner. A busy region's pause is the same wait.
            session.state.update(wait_stage=queue_stage(view),queue_position=view.get('position'),
                                 queue_region=view.get('region'),queue_wait_seconds=view.get('wait_seconds'))
            queue_watch.note(view)
        def queue_note(message):
            queued[0]=True
            session.state['connection_detail']=message;session.publish('Waiting for battle',message)
        def end_queue_wait(where):
            session.state.update(wait_stage=None,queue_position=None)
            summary=queue_watch.take()
            if not summary:return
            try:
                boundary_event('free_queue_wait',where=where,**summary)
                earlier=pending_queue[0]
                if earlier is not None:
                    summary=dict(summary,queue_wait_seconds=round(earlier['queue_wait_seconds']+summary['queue_wait_seconds'],1),
                                 queue_paused_seconds=round(earlier['queue_paused_seconds']+summary['queue_paused_seconds'],1),
                                 queue_first_position=earlier['queue_first_position'] if earlier['queue_first_position'] is not None else summary['queue_first_position'],
                                 queue_polls=earlier['queue_polls']+summary['queue_polls'])
                pending_queue[0]=summary
            except Exception:
                pass
        def boundary_event(kind,**fields):
            # Battle exports are already finalized. Menu diagnostics belong to
            # the session, never mutate a recording's hashed source event log.
            with (session.folder/'between-matches.jsonl').open('a',encoding='utf-8') as log:
                log.write(json.dumps(dict(kind=kind,game=session.stats['games'],mode=request.mode,
                    at=datetime.now(timezone.utc).isoformat(),**fields))+'\n')
        # Event pop-ups closed (or not) by the lobby wait: popup_recognised / popup_closed / popup_unclosed.
        nav.on_popup=lambda kind,**fields:boundary_event(kind,**fields)
        # Between-match screens (overlay_recovery / challenge run ends): each step goes to the session's log, and a
        # count of them rides to the server with the next match's own upload (between_match_summary) or, when the
        # session ends between matches, in a small session-end upload (live_client/between_telemetry.py).
        tally=BetweenTally()
        def on_screen(**fields):
            tally.add(fields)
            # The session's own mode is already on each log line.
            try:boundary_event('between_match_screen',**screen_log_fields(fields))
            except Exception:pass
        nav.on_screen=on_screen
        # Free play: take a place (or wait in the queue) before looking at the game, so a battle seen as running
        # is still running when it is joined. This is the Start press: only here may a used-up turn queue again.
        # Stop, finish-after-match and the session's time limit end this wait; the trophy and medal limits need the
        # lobby's numbers, read below, and are checked as before.
        def early_stop():
            cur=live_limits.refresh()
            if session.stopped():return 'Stop now requested'
            if session.folder.with_suffix('.finish').exists():return 'Finished current match as requested'
            if cur.hours is not None and time.monotonic()-session.started>=cur.hours*3600:return 'Time limit reached'
        if wait_for_turn(queue_note,early_stop,rejoin=True,on_queue=queue_state):
            session.state['connection_detail']=None
        end_queue_wait('start')
        # A battle that is already running is joined, not waited out: no lobby, rating read or Battle press.
        join=[nav.battle_in_progress()]
        recovered_result=False
        board=None;progress=None;start_entry=[False]
        if request.mode in CHALLENGE_MODES and not join[0]:
            from .challenge_control import ChallengeBoard
            board=ChallengeBoard(nav)
        # With the opt-in re-entry setting, a challenge page waiting for its entry (or showing a finished run's
        # rewards) is entered automatically before the first match, after the turn and checks, never earlier.
        auto_entry=board is not None and request.reenter_challenges is True
        if join[0]:boundary_event('joining_running_match')
        else:
            try:
                nav.lobby()
            except ValueError as error:
                if is_terminal_battle_error(error):
                    raise
                if nav.result_visible():
                    # The last battle's result is still showing (it ended during a queue wait, or an earlier session
                    # stopped there): verified OK, then the verified lobby, before matchmaking.
                    boundary_event('result_at_start',after_queue_wait=queued[0]);nav.return_home()
                    recovered_result=True
                elif auto_entry and board.start_screen(nav.capture('start-challenge-check')):
                    boundary_event('challenge_entry_at_start');start_entry[0]=True
                elif nav.recoverable_lobby_screen() is True:
                    # Handle a post-match Lucky Chest, League promotion, Trophy Road, or challenge tooltip cleanly.
                    boundary_event('lobby_recovery_at_start')
                    nav._wait_phase='session_start'
                    try:waited=nav.wait_for_lobby(also_done=board.start_screen if auto_entry else None)
                    finally:nav._wait_phase=None
                    if waited=='other':
                        boundary_event('challenge_entry_at_start');start_entry[0]=True
                    else:recovered_result=True
                else:
                    raise
        session.stats.update(trophies=None,start_trophies=None,medals=None,start_medals=None,last_trophies=None,last_medals=None,challenges_won=0,
                             crowns_own=0,crowns_opponent=0)
        play_again_chain=[0]
        def read_rating(initial=False,expect_change_from=None,stale_reference=False):
            if request.mode not in ('seasonal','ranked'):return
            key='medals' if request.mode=='ranked' else 'trophies'
            cur=live_limits.refresh()
            required=cur.uses_medals if key=='medals' else cur.uses_trophies
            try:
                fn=getattr(nav,key)
                if initial:
                    try:session.stats[key]=fn(initial=True,single_strong=not required)
                    except TypeError:session.stats[key]=fn()
                elif expect_change_from is not None or stale_reference:
                    kw=dict(expect_change_from=expect_change_from)
                    # After a Play Again chain the reference is older than this match: any value must hold.
                    if stale_reference:kw['stale_reference']=True
                    try:session.stats[key]=fn(**kw)
                    except TypeError:session.stats[key]=fn()
                else:
                    session.stats[key]=fn()
            except Exception as error:
                session.stats[key]=None
                if key=='medals':play_again_chain[0]=MAX_PLAY_AGAIN_CARRYOVER+1
                if required or isinstance(error,(AccessError,PopupUnclosedError)) or is_terminal_battle_error(error):raise
            if session.stats['start_'+key] is None:session.stats['start_'+key]=session.stats[key]
            # Play Again skips the lobby, so the count is cleared after each such match. Keep the last verified
            # reading for display only (labelled as last read); limits and the leaderboard never use it.
            if session.stats[key] is not None:
                session.stats['last_'+key]=session.stats[key]
                if key=='medals':play_again_chain[0]=0
            elif key=='medals':
                play_again_chain[0]=MAX_PLAY_AGAIN_CARRYOVER+1
        def _match_high_level_context(*,is_play_again=False):
            if request.mode=='ranked':
                medals=session.stats.get('medals')
                if type(medals) is int:return dict(pre_match_medals=medals,medals_source='verified_lobby')
                last_medals=session.stats.get('last_medals')
                if is_play_again and type(last_medals) is int and 1<=play_again_chain[0]<=MAX_PLAY_AGAIN_CARRYOVER:
                    return dict(session_medals=last_medals,medals_source='play_again_carryover')
                return {}
            if request.mode=='grand_challenge' and isinstance(progress,dict):
                w,l=progress.get('wins'),progress.get('losses')
                if type(w) is int and type(l) is int:
                    return dict(gc_wins=w,gc_losses=l)
            return {}
        if not join[0]:
            # After a leftover result screen the lobby badge may still show the pre-animation count: hold it.
            if recovered_result:read_rating(stale_reference=True)
            else:read_rating(initial=True)
        if board is not None and not start_entry[0]:
            progress=board.read()
            if progress['wins']>=12 or progress['losses']>=3:
                if not auto_entry:raise ValueError('Enter the first challenge run manually before starting.')
                boundary_event('challenge_entry_at_start',finished=progress);start_entry[0]=True
        while True:
            in_match[0]=False
            afk_due=False
            stop=reason()
            if stop:session.publish('Stopped',stop);return
            check_free_disk_space(ROOT)
            # Earned rewards can arrive several seconds after the first lobby frame.
            # Handle them again here rather than failing on a delayed Lucky Chest.
            if not next_again and not join[0] and not start_entry[0] and (session.stats['games']>0 or recovered_result):nav.wait_for_lobby()
            session.state.update(connection_detail=None,attention=None,battle_requested=False,wait_stage=None,queue_position=None)
            session.publish('Loading model' if session_policy is None else 'Checking game')
            if session_policy is not None and hasattr(session_policy,'verify_active'):
                server_gate(session_policy,'Checking game')        # before a free turn is taken or the next match is set up
            # Acquire a turn for every match, including after a verified lobby recovery.
            try:free=wait_for_turn(queue_note,reason,on_queue=queue_state)
            except ValueError:
                if next_again and not session.stopped():
                    try:nav.return_home()
                    except Exception:pass
                raise
            end_queue_wait('match')
            if free:session.state['connection_detail']=None;session.publish('Loading model',turn_note(free))
            from .memory_play import Run
            folder=session.folder/f'game-{session.stats["games"]+1:04}'
            # Recovery retries reuse the game number: drain writers before moving/recreating its folder.
            if not replay_exports.wait(stop=reason):
                raise ValueError(reason() or 'Replay export did not finish before reusing the match folder. Original events are preserved.')
            if folder.exists():
                # A Battle press that started nothing left this folder (see battle_not_started below): keep it aside.
                aside=folder.with_name(folder.name+'-unstarted');n=1
                while aside.exists():n+=1;aside=folder.with_name(f'{folder.name}-unstarted-{n}')
                try:folder.rename(aside)
                except OSError:pass
            run_kwargs=dict(control_lock=session.lock,early_deployments=request.early_deployments,
                deck_id=request.deck_id,deck_slots=request.deck_slots,automatic_mode_confirmed=True,drag_cards=request.drag_cards,friendly_emotes=request.friendly_emotes,
                emote_max_per_battle=request.emote_max_per_battle,emote_slot_odds=request.emote_slot_odds,emote_slot_weights=request.emote_slot_weights,
                input_mode=request.input_mode,observer_mode=request.observer_mode,target_mode=request.target_mode,
                emote_style=request.emote_style,
                joined_running=bool(join[0]) or (next_again and bool(unchecked[0])),
                shared_device=device,shared_calibration=calibration,shared_mouse=mouse,shared_window_capture=window_capture,
                shared_queue_tips=queue_tips,shared_reader_session=reader_session)
            if session_policy is not None:
                run_kwargs['shared_policy']=session_policy
            controller=Run(folder,True,request.mode,**run_kwargs)
            if free and free.get('unlimited') is not True:
                from .memory_play import FREE_SEARCHING_MAX_WAIT_SECONDS
                controller.searching_max_wait_seconds=FREE_SEARCHING_MAX_WAIT_SECONDS   # the free place's idle clock
            controller.replay_exports=replay_exports
            if session_policy is None:
                session_policy=controller.policy
            unchecked[0]=controller.joined_running
            controller.defer_policy_release=True
            session.state['model_sha256']=controller.policy.manifest['checkpoint_sha256']
            nav.guard=controller.guard_policy
            nav.check_access=lambda:controller.policy.verify_active() if hasattr(controller.policy,'verify_active') else (controller.policy.client.status() if hasattr(controller.policy,'client') else controller.guard_policy())
            original_stop=controller.stopped_now
            controller.stopped_now=lambda:session.stopped() or original_stop()
            original_event=controller.event;last=[0.]
            match_verified=False
            dispatched_route=[None];attach_started=[None];last_waiting=[None]
            def joining():
                return dispatched_route[0]=='joined_running_match' and not match_verified
            def note_attach(tick):
                # How this battle was reached: route, seconds from the dispatch to verification, how late a running
                # battle was joined (its game tick at verification) and the free-queue wait before it. Goes into the
                # battle's own events (so its replay carries it) and the session's between-matches log.
                try:
                    timing=dict(route=dispatched_route[0],verified_tick=tick,
                                attach_seconds=round(time.monotonic()-attach_started[0],1) if attach_started[0] is not None else None,
                                free_queue_waited=pending_queue[0] is not None)
                    if dispatched_route[0]=='joined_running_match' and type(tick) is int:timing['join_delay_ticks']=tick
                    if pending_queue[0] is not None:timing.update(pending_queue[0])
                    pending_queue[0]=None
                    original_event('battle_attach',**timing)
                    boundary_event('battle_attach',**timing)
                except Exception:
                    pass
            def event(kind,**fields):
                nonlocal match_verified
                original_event(kind,**fields)
                if kind=='decision':
                    # The live win-chance estimate rides on the next (already throttled) status publish; never raises.
                    try:
                        pct=decision_win_pct(fields.get('decision'))
                        if pct is not None:session.state['win_chance']=pct
                    except Exception:pass
                if kind=='match_verified':
                    match_verified=True
                    session.state['win_chance']=None
                    session.state.update(wait_stage=None,queue_position=None,connection_detail=None)
                    session.state['attention']=None;session.state['pointer_blocked']=False;session.publish('Playing')
                    note_attach(fields.get('tick'))       # after the publish: inputs are what matter now
                elif kind=='pointer_on_game':
                    session.state['pointer_blocked']=bool(fields.get('blocked'));session.publish('Playing')
                elif kind=='clock_resumed':
                    session.state.update(attention=None,connection_detail=None,wait_stage=None);session.publish('Playing')
                elif kind=='attachment_attention':
                    # Before verification: joining or checking the battle; during the match: the game clock paused.
                    session.state['wait_stage']='clock_paused' if match_verified else 'joining' if joining() else 'verifying'
                    session.state['attention']=dict(id=folder.name,stage=fields['stage'],message=fields['message'])
                    session.publish('Waiting for battle',fields['message'])
                elif kind=='waiting':
                    last_waiting[0]=fields.get('reason')
                    # Joining a running battle says so until it is verified; otherwise "checking the battle" once a
                    # battle screen is seen (before that, matchmaking keeps the plain "connecting" label).
                    if joining():session.state['wait_stage']='joining'
                    elif fields.get('in_battle'):session.state['wait_stage']='verifying'
                    session.state['connection_detail']=fields.get('reason');session.publish('Waiting for battle',fields.get('reason',''))
                elif kind=='projectile_observation':
                    session.state['projectiles']=fields['projectiles'];session.publish('Playing')
                elif kind=='decision' and time.monotonic()-last[0]>=.25:
                    last[0]=time.monotonic();d=fields['decision']
                    session.state['thinking']=dict(d['thinking'],kind=d['kind'],playing=d.get('slot'),tick=fields.get('tick',0)) if d.get('thinking') else None
                    session.state['current_placements']=controller.confirmed
                    session.state['current_tick']=fields.get('tick',0)
                    session.publish('Playing')
                elif kind in ('placement_confirmed','ability_confirmed'):
                    session.state['current_placements']=controller.confirmed;session.publish('Playing')
            controller.event=event
            pre_match_medals_ref=[session.stats.get('medals') if request.mode=='ranked' else None]
            pre_match_gc_ref=[None,None]
            def _capture_gc_record():
                if request.mode=='grand_challenge' and isinstance(progress,dict):
                    w,l=progress.get('wins'),progress.get('losses')
                    if type(w) is int and type(l) is int:
                        pre_match_gc_ref[0]=w;pre_match_gc_ref[1]=l
                        return
                pre_match_gc_ref[0]=None;pre_match_gc_ref[1]=None
            def ready():
                nonlocal next_again,progress
                # What happened between the last match and this one, into this match's own (uploaded) events.
                summary=tally.take()
                if summary:
                    try:original_event('between_match_summary',**summary)
                    except Exception:pass
                stop=reason()
                if stop:raise ValueError(stop)
                session.publish('Checking game','Checking observer search before matchmaking.')
                controller.preflight()
                stop=reason()
                if stop:raise ValueError(stop)
                if start_entry[0]:
                    # After the turn, access and observer checks: collect what the last run left, then enter.
                    # start_entry holds True (session start) or the finished run's match folder (run end).
                    run_end=start_entry[0] is not True
                    entry_folder=start_entry[0] if run_end else session.folder/'challenge-start'
                    session.publish('Re-entering challenge','Entering the next challenge run.' if run_end else 'Collecting rewards and entering the challenge.')
                    progress=board.reenter(entry_folder,request.reenter_challenges)
                    start_entry[0]=False
                    boundary_event('challenge_entered',where='run_end' if run_end else 'start',progress=progress)
                    stop=reason()
                    if stop:raise ValueError(stop)
                if join[0]:
                    join[0]=False;dispatched_route[0]='joined_running_match'
                    pre_match_medals_ref[0]=None
                    pre_match_gc_ref[0]=None;pre_match_gc_ref[1]=None
                    controller.high_level_context={}
                    session.state['match_started_utc']=datetime.now(timezone.utc).isoformat()
                    session.state['battle_requested']=True
                    session.state.update(wait_stage='joining',queue_position=None,connection_detail=None)
                    attach_started[0]=time.monotonic()
                    session.publish('Joining match','Taking over the battle that is already running.')
                    boundary_event('matchmaking_skipped',route='joined_running_match');return
                if not next_again:nav.wait_for_lobby()
                stop=reason()
                if stop:raise ValueError(stop)
                if not replay_exports.wait(stop=reason):
                    raise ValueError(reason() or 'Replay export did not finish before the next match. Original events are preserved.')
                for failure in replay_exports.take_failures():
                    boundary_event('replay_export_warning',**failure)
                session.state.update(wait_stage=None,queue_position=None)
                session.publish('Starting match')
                if next_again:
                    if nav.start_again(lambda:controller.note_matchmaking_route('play_again',session.stats['games'])):
                        play_again_chain[0]+=1
                        pre_match_medals_ref[0]=None
                        _capture_gc_record()
                        controller.high_level_context=_match_high_level_context(is_play_again=True)
                        dispatched_route[0]='play_again';attach_started[0]=time.monotonic()
                        session.publish('Starting match')
                        boundary_event('matchmaking_started',route='play_again');return
                    # No input was sent when the result button is absent.
                    # Verified OK/lobby navigation and all gates run afresh.
                    next_again=False
                    boundary_event('play_again_unavailable')
                    nav.return_home()
                    prev_key='medals' if request.mode=='ranked' else 'trophies'
                    # last_ is this match's pre-match count only when it started from the lobby.
                    read_rating(expect_change_from=session.stats.get('last_'+prev_key),stale_reference=play_again_chain[0]>0)
                    require_continue();nav.wait_for_lobby()
                    controller.mode_seen_in_lobby();unchecked[0]=False
                pre_match_medals_ref[0]=session.stats.get('medals') if request.mode=='ranked' else None
                _capture_gc_record()
                controller.high_level_context=_match_high_level_context(is_play_again=False)
                nav.start_battle();dispatched_route[0]='lobby';attach_started[0]=time.monotonic();session.publish('Starting match');boundary_event('matchmaking_started',route='lobby')
            before=session.stats.get('trophies')
            started=time.monotonic()
            def attach_failed(why,raised=None):
                # Only once a battle was dispatched or joined: a stop before any Battle press is not an attach.
                # Never raises: on the exception path the controller's own error must be the one that propagates.
                try:
                    if match_verified or dispatched_route[0] is None:return
                    try:
                        from .app_version import app_version
                        version=app_version()
                    except Exception:
                        version=None
                    record=dict(kind='attach_failed',at=datetime.now(timezone.utc).isoformat(),app_version=version,mode=request.mode,
                                route=dispatched_route[0],game=session.stats['games']+1,
                                waited_seconds=round(time.monotonic()-attach_started[0],1) if attach_started[0] is not None else None,
                                reason=_short(why),last_waiting=_short(last_waiting[0]),raised=raised,stopped=bool(session.stopped()),
                                free_queue_waited=pending_queue[0] is not None,**(pending_queue[0] or {}))
                    # pending_queue stays: a retried Battle press still counts that wait for the battle it finally gets.
                    try:boundary_event('attach_failed',**{k:v for k,v in record.items() if k not in ('kind','at','game','mode')})
                    except Exception:pass
                    note_attach_failure(record)
                except Exception:
                    pass
            try:
                try:
                    in_match[0]=True        # stays set when the match ends any other way than 'Match finished'
                    result=controller.run(on_ready=ready)
                    if result.get('reason')=='Match finished':in_match[0]=False
                except BaseException as error:
                    attach_failed(str(error) or type(error).__name__,raised=type(error).__name__)
                    raise
                if result.get('reason')!='Match finished':
                    attach_failed(result.get('reason') or 'Battle result is unverified')
                    why=result.get('reason') or 'Battle result is unverified'
                    critical=(result.get('terminal') or result.get('access_error') or result.get('deck_mismatch')
                              or is_terminal_battle_error(why))
                    # If a lobby Battle press never entered an arena (no battle inputs sent) and the
                    # game is still in the verified lobby, recover cleanly and retry at most twice.
                    # Never dismiss an ambiguous post-Play-Again result screen (it may be a newly
                    # finished missed battle).
                    if (not critical and why.startswith('Could not verify battle') and not match_verified
                            and result.get('last_tick') is None and result.get('inputs')==0 and unstarted[0]<2
                            and not session.stopped() and not reason()
                            and dispatched_route[0]=='lobby' and nav._still_in_lobby('battle-not-started')):
                        unstarted[0]+=1
                        boundary_event('battle_not_started',attempt=unstarted[0],reason=why)
                        session.state.update(battle_requested=False,attention=None,wait_stage=None)
                        session.publish('Starting match','The match did not start. Returning to lobby and pressing Battle again.')
                        next_again=False
                        try:controller.log.close()
                        except Exception:pass
                        continue
                    unstarted[0]=0
                    # A lobby or reward overlay alone cannot establish that this battle ended.
                    if (not critical and not reason() and match_verified and result.get('last_tick') is not None
                            and request.mode not in CHALLENGE_MODES and not _has_outcome_or_count_limit(live_limits.refresh())
                            and consecutive_recoveries[0]<MAX_CONSECUTIVE_RECOVERIES and nav.result_visible() is True):
                        require_continue()
                        nav.return_home()
                        require_continue()
                        if settle_turn()=='used':
                            session.publish('Stopped',TIME_UP);return
                        require_continue()
                        prev_key='medals' if request.mode=='ranked' else 'trophies'
                        prev_val=session.stats.get(prev_key);stale=prev_val is None
                        if stale:prev_val=session.stats.get('last_'+prev_key)
                        read_rating(expect_change_from=prev_val,stale_reference=stale);require_continue()
                        consecutive_recoveries[0]+=1
                        boundary_event('session_error_recovery',attempt=consecutive_recoveries[0],via='result',reason=why)
                        next_again=False;unchecked[0]=False
                        session.state.update(battle_requested=False,attention=None)
                        session.publish('Between matches','Returned to the lobby. Checking the next match.')
                        try:controller.log.close()
                        except Exception:pass
                        continue
                    if session.state.get('battle_requested') and 'stop requested' not in why.lower() and not session.stopped():
                        kind,message=stop_attention(result,why)
                        session.state['attention']=dict(id=folder.name,stage='failed',message=message,**({'kind':kind} if kind else {}))
                    else:session.state['attention']=None
                    session.publish('Stopped',result.get('reason') or 'Battle result is unverified');return
                record_result(session.stats,result)
                used=settle_turn()=='used'             # free play: a used-up turn gives its place back now
                unstarted[0]=0
                consecutive_recoveries[0]=0
                session.state['battle_requested']=False
                terminal=False
                if board:
                    if result['outcome']=='win':progress['wins']+=1
                    elif result['outcome']=='loss':progress['losses']+=1
                    terminal=progress['wins']>=12 or progress['losses']>=3
                    if progress['wins']>=12:session.stats['challenges_won']+=1
                session.history.append(dict(game=session.stats['games'],outcome=result['outcome'],placements=result['confirmed'],folder=str(folder),
                    replay=result.get('replay'),started_utc=session.state.get('match_started_utc'),duration_seconds=time.monotonic()-started,
                    pre_match_medals=pre_match_medals_ref[0],gc_wins=pre_match_gc_ref[0],gc_losses=pre_match_gc_ref[1],
                    high_level=result.get('high_level'),trophy_change=None,score=f'{result["own_crowns"]}-{result["enemy_crowns"]}'))
                if result.get('replay_export_error'):
                    # Local replay export glitches must never interrupt live gameplay uptime.
                    boundary_event('replay_export_warning',error=str(result['replay_export_error']))
                session.state.update(wait_stage=None,queue_position=None)   # e.g. a clock pause the match ended in
                session.publish('Match finished')
                if used:
                    # Back to the lobby first, so the next Start passes its checks; the notice comes either way.
                    try:session.publish('Returning to lobby');nav.return_home()
                    except Exception:pass
                    session.publish('Stopped','Match finished. '+TIME_UP);return
                stop=reason()
                if session.stopped() or (terminal and stop):session.publish('Stopped',stop);return
                if terminal and not request.reenter_challenges:
                    # Collect the finished run's rewards (free buttons and chests only), then stop as before.
                    note='Challenge run ended. Re-entry is off.'
                    status=None
                    try:
                        session.publish('Returning to lobby','Collecting the challenge rewards.')
                        try:nav.return_home(require_lobby=False)
                        except ValueError as error:
                            if session.stopped() or reason():raise
                            boundary_event('challenge_result_ok_missing',reason=str(error))   # collect from where it is
                        status=board.collect(folder,after_result=True)
                        boundary_event('challenge_rewards_collected',reentry=False,status=status)
                    except Exception as error:
                        if isinstance(error,AccessError):raise
                        boundary_event('challenge_collect_stopped',reason=str(error))
                    stop=reason()
                    if session.stopped() or stop:session.publish('Stopped',stop or 'Stop now requested');return
                    if status not in ('collected','run-open'):note+=' Collect any rewards left in the game.'
                    session.publish('Stopped',note);return
                if terminal:
                    next_again=False
                    session.publish('Re-entering challenge','Collecting the challenge rewards.')
                    try:nav.return_home(require_lobby=False)
                    except ValueError as error:
                        if session.stopped() or reason():raise
                        boundary_event('challenge_result_ok_missing',reason=str(error))   # collect from where it is
                    # Rewards first and free: collected before any queue wait, so a used-up turn leaves nothing behind.
                    collected=board.collect(folder,after_result=True)
                    boundary_event('challenge_rewards_collected',reentry=True,status=collected)
                    # The entry itself waits for the next match's turn, access and observer checks, made by that
                    # match's fresh controller in ready(): this controller has finished (its log and streams are
                    # closed), so checking the observer with it failed with "I/O operation on closed file".
                    start_entry[0]=folder
                else:
                    cur_limits=live_limits.refresh()
                    # A scheduled AFK break is decided here, after the stop checks above (a stop always wins): the
                    # game goes back to the lobby (never Play Again, which would leave a result screen to time out),
                    # with no menu visit, and the break itself is waited out below once this match is wrapped up.
                    afk_due=not stop and afk.due()
                    action='lobby' if stop or afk_due else planner.choose(request,session.stats['games'])
                    if action=='again' and (not repeat_allowed(request) or cur_limits.uses_medals or cur_limits.uses_trophies):action='lobby'
                    next_again=action=='again'
                    boundary_event('between_match_route_selected',route=action,**({'afk_break':True} if afk_due else {}))
                    if not next_again:
                        session.publish('Returning to lobby');nav.return_home()
                    else:
                        # The visible counter has not been read since this
                        # match. Do not present the previous rating as current.
                        if request.mode=='ranked':session.stats['medals']=None
                        elif request.mode=='seasonal':session.stats['trophies']=None
                if session.stopped():session.publish('Stopped','Stop now requested');return
                if not next_again:
                    expect_from=None;stale=False
                    if result.get('outcome') in ('win','loss') and request.mode in ('seasonal','ranked'):
                        rk='medals' if request.mode=='ranked' else 'trophies'
                        expect_from=session.stats.get(rk)
                        # None: a Play Again chain (or a failed read) means last_ may predate this match: hold.
                        if expect_from is None:expect_from=session.stats.get('last_'+rk);stale=True
                    read_rating(expect_change_from=expect_from,stale_reference=stale)
                if before is not None and session.stats.get('trophies') is not None:
                    session.history[-1]['trophy_change']=session.stats['trophies']-before
                session.state['current_placements']=0;session.state['thinking']=None;session.state['win_chance']=None;session.state['projectiles']=[];session.state['pointer_blocked']=False
                session.publish('Between matches')
                if not terminal and not reason() and not getattr(planner,'visits_disabled',False) and action in ('profile','clan'):
                    session.publish('Between matches','Viewing profile' if action=='profile' else 'Viewing clan chat')
                    visits=MenuVisits(nav,reason,boundary_event,planner.rng)
                    try:
                        visits.run(action)
                        if visits.no_clan:planner.no_clan=True
                        if getattr(visits,'aborted',False):planner.visits_disabled=True
                        if getattr(visits,'return_assisted',False) is True:
                            # The lobby came back by itself after recovery taps: keep the visits on (the customer's
                            # choice), but switch them off for the session if it keeps happening.
                            seen=getattr(planner,'assisted_returns',0)
                            planner.assisted_returns=(seen if isinstance(seen,int) else 0)+1
                            boundary_event('visit_return_assisted',count=planner.assisted_returns)
                            if planner.assisted_returns>=ASSISTED_RETURNS_BEFORE_OFF:planner.visits_disabled=True
                    except AccessError:
                        raise
                    except MenuVisitError as visit_err:
                        if session.stopped() or reason():
                            raise
                        # Never kill an active autoplay session because an optional profile/clan menu
                        # could not be verified: disable visits on the planner, recover back to the
                        # verified lobby, and keep playing.
                        planner.visits_disabled=True
                        boundary_event('lobby_visit_aborted',visit=action,reason=str(visit_err))
                        session.publish('Returning to lobby','Skipped menu visit; returning to Battle lobby.')
                        visits.recover_to_lobby()
            finally:
                if session_policy is not None and hasattr(session_policy,'set_match_active'):
                    try:session_policy.set_match_active(False)
                    except Exception:pass
                if controller is not None and controller.policy is not session_policy:
                    try:controller.policy.release()
                    except Exception:pass
                controller=None;gc.collect()
            stop=reason()
            if stop:session.publish('Stopped',stop);return
            if afk_due:
                # Scheduled AFK break: in the verified lobby, with this match's controller released and the server's
                # match heartbeats off. No input at all until it ends; Stop, finish-after-match and every stop limit
                # (the .limits.json sidecar too) are checked each slice and end it at once.
                played=round(afk.played_seconds())
                boundary_event('afk_break_started',play_minutes=request.afk_play_minutes,break_minutes=request.afk_break_minutes,played_seconds=played)
                def afk_note(minutes,seconds):
                    session.state['afk_break_seconds_left']=seconds
                    session.publish('Between matches',afk_break_note(minutes))
                try:ended_by=afk.take(reason,afk_note)
                finally:session.state['afk_break_seconds_left']=None
                if ended_by:
                    boundary_event('afk_break_ended',completed=False,reason=_short(ended_by))
                    session.publish('Stopped',ended_by);return
                boundary_event('afk_break_ended',completed=True)
                session.publish('Between matches',AFK_BREAK_DONE)
                # The game sat untouched for the whole break: check it is still on the Battle lobby before anything
                # else. This check sends no input; a timed-out, disconnected or unknown screen stops the session here
                # with the usual lobby error, and nothing is pressed.
                nav.lobby('afk-break-end')
    except Exception as error:session.publish('Stopped',str(error))
    finally:
        try:
            # Every session's final stop reaches the server, also when it happened after the last match was uploaded.
            write_session_end(session,tally,between=not in_match[0])
        except Exception:pass
        try:
            failures=replay_exports.close(stopping=session.stopped(),stop=session.stopped)
            for failure in failures:
                with (session.folder/'between-matches.jsonl').open('a',encoding='utf-8') as log:
                    log.write(json.dumps(dict(kind='replay_export_warning',**failure))+'\n')
            if session.state.get('phase')=='Stopped':session.publish('Stopped',session.state.get('reason',''))
        except Exception:pass
        session.replay_exports=None
        try:reader_session.close()
        except Exception:pass
        if controller is not None and controller.policy is not session_policy:
            try:controller.policy.release()
            except Exception:pass
        if session_policy is not None:
            try:session_policy.release()
            except Exception:pass
        if mouse is not None:
            try:mouse.close()          # cursor-free: a release Windows refused is retried here
            except Exception:pass
        if session.lock:session.lock.close()
