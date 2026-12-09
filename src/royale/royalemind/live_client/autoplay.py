"""Single friendly battle assistance; automatic sessions use their separate coordinator."""
from dataclasses import asdict
from datetime import datetime,timezone
import argparse
import json
import os
from pathlib import Path
import shutil
import threading
import time
from .friendly_session import SessionRequest
from .match_result import new_stats,record_result
from .session_limits import check_free_disk_space
from .install_config import ROOT
from .win_swing import decision_win_pct

_REPLACE_DELAYS=(.015,.03,.06,.1,.15,.25,.4,.6)

def atomic_json(path,data):
    path=Path(path)
    payload=json.dumps(data,indent=2)
    tmp=path.with_name(f'{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        tmp.write_text(payload,encoding='utf-8')
        for delay in _REPLACE_DELAYS:
            try:os.replace(tmp,path);return
            except PermissionError:time.sleep(delay)
        try:os.replace(tmp,path);return
        except PermissionError:
            # Windows Defender / UI reader can briefly deny MoveFileExW rename even when direct overwrite succeeds.
            for attempt in range(4):
                try:path.write_text(payload,encoding='utf-8');return
                except PermissionError:
                    if attempt==3:raise
                    time.sleep(.05)
    finally:
        try:
            if tmp.exists():tmp.unlink()
        except OSError:pass

class Session:
    def __init__(self,folder,request):
        self.request=request.validate();self.folder=folder;folder.mkdir(parents=True,exist_ok=False)
        self.stats=new_stats();self.history=[];self.started=time.monotonic();self.lock=None
        self.state=dict(phase='Checking game',reason='',stats=self.stats,history=self.history,
            request=asdict(request),started_utc=datetime.now(timezone.utc).isoformat(),elapsed=0)
        self.publish('Checking game')

    def publish(self,phase,reason=''):
        exports=getattr(self,'replay_exports',None)
        if exports is not None:exports.collect()   # completion is published on this controller thread, including queue waits
        self.state.update(phase=phase,reason=reason,elapsed=time.monotonic()-self.started)
        try:
            from .access_client import edge_region
            self.state['serving_region']=edge_region()     # access tiers: the Fly region serving now, else None
        except Exception:
            self.state['serving_region']=None
        attempts=4 if phase=='Stopped' else 1
        for attempt in range(attempts):
            try:
                atomic_json(self.folder/'status.json',self.state)
                return
            except PermissionError:
                # Never abort a live match over a transient Windows lock on the UI status file.
                if attempt+1<attempts:
                    time.sleep(.05)

    def stopped(self):
        parent=os.environ.get('ROYALMIND_PARENT_PID')
        if parent:
            from .platform_os import parent_pid_alive
            if not parent_pid_alive(int(parent)):return True
        return self.folder.with_suffix('.stop').exists() or (self.folder/'STOP').exists() or (ROOT/'runtime/STOP-LARRYZERO').exists()

    def run_record_only(self):
        try:
            import gc
            from .platform_os import lock_file
            self.lock=(ROOT/'runtime/live-client-control.lock').open('a+b')
            try:lock_file(self.lock)
            except OSError:raise ValueError('Another LarryZero controller is running.')
            if self.stopped():raise ValueError('Stop now requested')
            check_free_disk_space(ROOT)
            from .memory_play import Run
            game_num=0;last_world=None
            while not self.stopped():
                if self.folder.with_suffix('.finish').exists():
                    self.publish('Stopped','Recording stopped after current match.');return
                check_free_disk_space(ROOT)
                game_num+=1
                game_folder=self.folder/f'game-{game_num:04}'
                self.state.update(connection_detail=None,attention=None,thinking=None,win_chance=None,projectiles=[])
                self.publish('Waiting for battle','Play any match yourself — recording automatically with no AI inputs.')
                controller=Run(game_folder,False,self.request.mode,control_lock=self.lock,
                               input_mode=self.request.input_mode,observer_mode=self.request.observer_mode,
                               target_mode=self.request.target_mode,record_only=True,exclude_world_address=last_world)
                original_stop=controller.stopped_now
                controller.stopped_now=lambda:self.stopped() or original_stop()
                original_event=controller.event;last_pub=[0.]
                def event(kind,**fields):
                    original_event(kind,**fields)
                    if kind=='match_verified':
                        self.state['attention']=None;self.state['connection_detail']=None
                        self.state['match_started_utc']=datetime.now(timezone.utc).isoformat()
                        self.publish('Playing','Recording your play (no AI inputs).')
                    elif kind=='clock_resumed':
                        self.state.update(attention=None,connection_detail=None);self.publish('Playing')
                    elif kind=='projectile_observation':
                        self.state['projectiles']=fields['projectiles'];self.publish('Playing')
                    elif kind=='observation' and time.monotonic()-last_pub[0]>=1.0:
                        last_pub[0]=time.monotonic()
                        self.state['current_tick']=controller.last_tick or 0
                        if self.state.get('phase')=='Playing':self.publish('Playing')
                controller.event=event
                self.state['model_sha256']=controller.policy.manifest['checkpoint_sha256']
                started=time.monotonic()
                try:
                    result=controller.run()
                    if controller.last_world_address is not None:
                        last_world=controller.last_world_address
                finally:
                    if hasattr(controller.policy,'release'):controller.policy.release()
                    gc.collect()
                if result.get('reason')=='Match finished' and result.get('outcome') in ('win','loss','draw'):
                    record_result(self.stats,result)
                    self.history.append(dict(game=self.stats['games'],outcome=result['outcome'],placements=0,folder=str(game_folder),
                        replay=result.get('replay'),started_utc=self.state.get('match_started_utc'),
                        duration_seconds=max(0,(result.get('last_tick') or 0)*.05),score=f'{result["own_crowns"]}-{result["enemy_crowns"]}'))
                elif controller.last_tick is not None:
                    self.stats['games']+=1
                    self.history.append(dict(game=self.stats['games'],outcome=result.get('outcome','unknown'),placements=0,folder=str(game_folder),
                        replay=result.get('replay'),started_utc=self.state.get('match_started_utc'),
                        duration_seconds=max(0,time.monotonic()-started),score=None))
                if self.stopped() or self.folder.with_suffix('.finish').exists():
                    self.publish('Stopped','Recording stopped. Matches saved.');return
                self.publish('Between matches','Match saved. Start your next match anytime — still recording.')
                time.sleep(1.0)
            self.publish('Stopped','Recording stopped. Matches saved.')
        except Exception as error:self.publish('Stopped',str(error))
        finally:
            if self.lock:self.lock.close()

    def run(self):
        if self.request.record_only:
            return self.run_record_only()
        if self.request.mode!='friendly':
            from .automatic_session import run_automatic
            return run_automatic(self)
        try:
            from .platform_os import lock_file
            self.lock=(ROOT/'runtime/live-client-control.lock').open('a+b')
            try:lock_file(self.lock)
            except OSError:raise ValueError('Another LarryZero controller is running.')
            if self.stopped():raise ValueError('Stop now requested')
            check_free_disk_space(ROOT)
            self.publish('Loading model')
            from .free_play import wait_for_turn,turn_note,settle_turn,TIME_UP
            # A friendly battle is already under way: take a free place now or stop (never wait in the queue).
            free=wait_for_turn(lambda message:self.publish('Waiting for battle',message),
                               lambda:'Stop now requested' if self.stopped() else None,rejoin=True,wait=False)
            if free:self.publish('Loading model',turn_note(free))
            from .memory_play import Run
            game_folder=self.folder/'game-0001'
            controller=Run(game_folder,True,'friendly',control_lock=self.lock,manual_friendly_confirmed=self.request.manual_friendly_confirmed,
                           emote_style=self.request.emote_style,
                           deck_id=self.request.deck_id,deck_slots=self.request.deck_slots,drag_cards=self.request.drag_cards,friendly_emotes=self.request.friendly_emotes,
                           emote_max_per_battle=self.request.emote_max_per_battle,emote_slot_odds=self.request.emote_slot_odds,emote_slot_weights=self.request.emote_slot_weights,
                           input_mode=self.request.input_mode,observer_mode=self.request.observer_mode,target_mode=self.request.target_mode)
            original_stop=controller.stopped_now
            controller.stopped_now=lambda:self.stopped() or original_stop()
            original_event=controller.event
            last_publish=[0.]
            def event(kind,**fields):
                original_event(kind,**fields)
                if kind=='decision':
                    # The live win-chance estimate rides on the next (already throttled) status publish; never raises.
                    try:
                        pct=decision_win_pct(fields.get('decision'))
                        if pct is not None:self.state['win_chance']=pct
                    except Exception:pass
                if kind=='match_verified':
                    self.state['attention']=None;self.state['pointer_blocked']=False;self.state['win_chance']=None
                    self.state['match_started_utc']=datetime.now(timezone.utc).isoformat()
                    self.publish('Playing')
                elif kind=='pointer_on_game':
                    self.state['pointer_blocked']=bool(fields.get('blocked'));self.publish('Playing')
                elif kind=='clock_resumed':
                    self.state.update(attention=None,connection_detail=None);self.publish('Playing')
                elif kind=='attachment_attention':
                    self.state['attention']=dict(id=game_folder.name,stage=fields['stage'],message=fields['message'])
                    self.publish('Waiting for battle',fields['message'])
                elif kind=='waiting':
                    self.state['connection_detail']=fields.get('reason');self.publish('Waiting for battle',fields.get('reason',''))
                elif kind=='projectile_observation':
                    self.state['projectiles']=fields['projectiles'];self.publish('Playing')
                elif kind=='decision' and fields['decision'].get('thinking') and time.monotonic()-last_publish[0]>=.25:
                    # What LarryZero leans towards, for the Play screen (from the network's own numbers).
                    last_publish[0]=time.monotonic();d=fields['decision']
                    self.state['thinking']=dict(fields['decision']['thinking'],kind=d['kind'],
                        playing=d.get('slot') if d['kind']=='PLAY' else None,tick=fields.get('tick',0))
                    self.state['current_placements']=controller.confirmed
                    self.state['current_tick']=fields.get('tick',0)
                    self.publish('Playing')
                elif kind in ('placement_confirmed','ability_confirmed') or (kind=='decision' and time.monotonic()-last_publish[0]>=1):
                    last_publish[0]=time.monotonic()
                    self.state['current_placements']=controller.confirmed
                    self.state['current_tick']=fields.get('tick',0)
                    self.publish('Playing')
            controller.event=event
            self.state['model_sha256']=controller.policy.manifest['checkpoint_sha256']
            self.publish('Waiting for battle','Ready — send or accept your friendly battle in Clash Royale (waiting up to 5 minutes).')
            result=controller.run()
            if result.get('reason')!='Match finished':
                if not self.stopped() and 'stop requested' not in result.get('reason','').lower():
                    self.state['attention']=dict(id=game_folder.name,stage='failed',message='AI inputs have stopped. Check MuMu and finish any active battle yourself. '+result.get('reason','Battle result is unverified'))
                else:self.state['attention']=None
                self.publish('Stopped',result.get('reason') or 'Battle result is unverified');return
            record_result(self.stats,result)
            used=settle_turn()=='used'                 # free play: a used-up turn gives its place back now
            self.history.append(dict(game=1,outcome=result['outcome'],placements=result['confirmed'],folder=str(game_folder),
                replay=result.get('replay'),started_utc=self.state.get('match_started_utc'),
                duration_seconds=max(0,(result.get('last_tick') or 0)*.05),score=f'{result["own_crowns"]}-{result["enemy_crowns"]}'))
            if result.get('replay_export_error'):raise ValueError('Battle saved, but replay export failed: '+result['replay_export_error'])
            if used:self.publish('Stopped','Friendly battle finished. '+TIME_UP);return
            self.publish('Stopped','Friendly battle finished. Click Start friendly battle and send or accept the next invitation yourself when ready.')
        except Exception as error:self.publish('Stopped',str(error))
        finally:
            if self.lock:self.lock.close()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config',type=Path,required=True);parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();os.chdir(ROOT)
    Session(args.out,SessionRequest(**json.loads(args.config.read_text()))).run()

if __name__=='__main__':main()
