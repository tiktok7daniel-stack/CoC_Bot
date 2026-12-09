"""Optional back-card preview during model WAITs. Never sleep or hold after PLAY.

The model owns every action and target. A different decision cancels the preview
and uses ordinary taps. No random targeting of tiles, decisions, timing or defensive delays. (The mouse
layer may vary the exact pixel inside the model's chosen tile; the tile never changes.)
"""
import time
from contextlib import suppress
from .memory_policy import CARDS,CARD_KIND,ARENA_TOWERS,Encoder
from .touch_stream import TouchCancelled

HAND_X=(335,540,740,945)


class DragPreview:
    def __init__(self, touch, guard, event, *, continuous: bool = False, hand_preview_point=None,
                 stationary_hand: bool = False):
        self.touch,self.guard,self.event=touch,guard,event
        self.hand_preview_point=hand_preview_point
        self.stationary_hand=stationary_hand and hand_preview_point is not None
        self.continuous=bool(continuous)
        # Keep previews selective on Windows mouse so we rarely drag out a card only to cancel it;
        # real plays use direct drag-and-drop (mouse.drag_play) or move_and_release when held.
        # Mouse previews used to stop for the rest of the battle after 4, usually within the first minute.
        self.max_previews=24 if self.continuous else 2
        self.max_tick=None if self.continuous else 600
        self.max_row=14 if self.continuous else 7
        # Mouse/IPC previews (2026-12-08): a held-preview play (move-release) reaches the game about 30 ms after the
        # decision against 113 ms for a drag, with 0.87% unconfirmed. Start one after 3 consistent WAITs (was 4) and
        # allow the next one a second after a release or cancel (was two). Every cancel check below is unchanged.
        self.cooldown_ticks=20
        self.min_confirmations=3 if self.continuous else 2
        self.allowed_kinds=('troop','building') if self.continuous else ('troop',)
        # A card held back at the hand (never over the arena) may also wait there while enemy troops approach, as
        # long as the model keeps leaning on it. Cancelling it only releases it over the hand, which plays nothing.
        self.defend=self.continuous and hand_preview_point is not None
        self.held=None;self.candidate=None;self.candidate_hits=0;self.count=0;self.cooldown=-1
        self.disabled=False
        self.selection_uncertain=False

    @staticmethod
    def signature(s):
        return (s['world_address'],s['own'],tuple(s['hand_slots']),tuple(s['evolution_progress']))

    @staticmethod
    def quiet(s):
        if s['finalized'] or s.get('projectiles'):return False
        for unit in s.get('entities',[]):
            if unit['owner']!=s['own'] and unit['name'] not in ARENA_TOWERS:
                if Encoder.canonical(unit,s['own'])[1]<20000:return False
        return True

    def defending_ok(self,s):
        """A hand-held preview may stay or start on a busy board: no projectile in the air and no troop already
        pressing one of our towers (those plays keep the ordinary urgent input)."""
        if not self.defend or s['finalized'] or s.get('projectiles'):return False
        from .memory_play import urgent_threat
        return urgent_threat(s) is None

    def cancel(self, reason):
        held=self.held;self.held=None;self.candidate=None;self.candidate_hits=0
        self.touch.cancel()  # Protocol v2 returns to the hand, then releases OFF the arena.
        if held:
            self.selection_uncertain=True
            self.cooldown=held['last_tick']+self.cooldown_ticks
            self.event('drag_preview_cancelled',reason=reason,slot=held['slot'],tick=held['last_tick'])

    def _preview_input(self,kind,target):
        try:
            self.touch.motion(kind,target)
            return True
        except Exception as error:
            # Optional motion cannot terminate a match. Cancel and disable the
            # preview; the controller will select again before its next play.
            self.selection_uncertain=True
            with suppress(Exception):self.cancel('Preview input failed')
            self.held=None;self.candidate=None;self.disabled=True
            with suppress(Exception):self.touch.close()
            self.event('drag_preview_disabled',reason='Preview input failed: '+str(error))
            return False

    def _play_input(self,kind,target):
        try:return self.touch.motion(kind,target)
        except Exception as error:
            self.selection_uncertain=True
            with suppress(Exception):self.close()
            self.held=None;self.disabled=True
            # The action has already been consumed. Reevaluate a fresh snapshot;
            # never retry an UP whose result may be uncertain.
            raise TouchCancelled('Preview input failed; reevaluate without retry: '+str(error)) from error

    def observe(self,s):
        if self.disabled:return
        if self.held is None and (self.count>=self.max_previews or (self.max_tick is not None and s['tick']>=self.max_tick)):
            # Keep this cosmetic feature bounded; on ADB do not retain an idle touch process
            # throughout a long battle.
            self.disabled=True;self.candidate=None;self.touch.close()
            self.event('drag_preview_finished',previews=self.count,tick=s['tick'])
            return
        try:cancelled=self.touch.poll_cancelled()
        except Exception as error:
            if self.held is not None:raise  # An uncertain active gesture stops safely via close/CANCEL.
            self.disabled=True;self.candidate=None
            self.event('drag_preview_disabled',reason='Idle touch channel closed: '+str(error))
            try:self.touch.close()
            except Exception:pass  # No touch is held; ordinary taps remain available.
            return
        if cancelled:
            if self.held:
                self.selection_uncertain=True
                self.event('drag_preview_cancelled',reason='Touch watchdog cancelled the preview',slot=self.held['slot'],tick=s['tick'])
            self.held=None;self.candidate=None;self.cooldown=s['tick']+20
        if self.held:
            h=self.held;h['last_tick']=s['tick']
            reason=None
            if self.signature(s)!=h['signature']:reason='Hand or battle changed'
            elif not self.quiet(s) and not self.defending_ok(s):reason='Board needs attention'
            elif s['tick']-h['tick']>=100:reason='Preview reached five seconds of existing model waiting'
            if reason:self.cancel(reason)
            elif time.monotonic()-h['heartbeat']>=.2:
                try:
                    self.guard()
                    if not self._preview_input('PING',(0,0)):return
                    h['heartbeat']=time.monotonic()
                except TouchCancelled:
                    self.selection_uncertain=True
                    self.held=None;self.disabled=True;self.candidate=None
                    self.event('drag_preview_cancelled',reason='Touch watchdog cancelled the preview',tick=s['tick'],slot=h['slot'])
                    self.touch.close()

    def wait(self,s,decision):
        if self.disabled:return False
        preview=decision.get('preview')
        key=None
        if self.hand_preview_point is not None:
            # Remote WAITs can supply a preferred card without a suggested arena tile.
            slot=(decision.get('thinking') or {}).get('leaning')
            row=col=None
            if type(slot) is int and 0<=slot<4 and (self.quiet(s) or self.defending_ok(s)):
                card=s['deck'][s['hand_slots'][slot]]['card_id']
                if CARD_KIND.get(card) in self.allowed_kinds and s['elixir']>=CARDS[card][1]*10000:
                    key=(self.signature(s),slot,row,col)
        elif isinstance(preview,dict):
            slot,row,col=(preview.get(k) for k in ('slot','row','col'))
            if all(type(v) is int for v in (slot,row,col)) and 0<=slot<4 and 1<=row<=self.max_row and 0<=col<18:
                card=s['deck'][s['hand_slots'][slot]]['card_id']
                if CARD_KIND.get(card) in self.allowed_kinds and CARDS[card][1]>=3 and s['elixir']>=CARDS[card][1]*10000 and self.quiet(s):
                    key=(self.signature(s),slot,row,col)
        if self.held:
            if key==self.held['key']:
                if (self.hand_preview_point is not None and not self.stationary_hand
                        and s['tick']-self.held['move_tick']>=20):
                    self.guard()
                    try:
                        if not self._preview_input('MOVE',self.hand_preview_point(HAND_X[slot],1700)):return False
                    except TouchCancelled:
                        self.cancel('Touch watchdog cancelled the hand preview')
                        return False
                    self.held['move_tick']=s['tick']
                return True
            if key and key[:2]==self.held['key'][:2]:
                from .memory_play import screen_xy
                target=screen_xy(row,col)
                self.guard()
                if not self._preview_input('MOVE',target):return False
                self.held.update(key=key,row=row,col=col,target=target,heartbeat=time.monotonic())
                self.event('drag_preview_moved',slot=slot,row=row,col=col,tick=s['tick'])
                return True
            self.cancel('The model changed its preview')
            return False
        if not key or self.count>=self.max_previews or s['tick']<self.cooldown:
            self.candidate=None;self.candidate_hits=0;return False
        if self.candidate!=key[:2]:
            self.candidate=key[:2];self.candidate_hits=1;return False
        self.candidate_hits+=1
        if self.candidate_hits<self.min_confirmations:
            return False  # Require consistent WAIT leaning before dragging a preview out.
        from .memory_play import screen_xy
        hand=(HAND_X[slot],1700)
        if self.stationary_hand:
            target=hand
        elif self.hand_preview_point is not None:
            target=self.hand_preview_point(*hand)
        else:
            target=screen_xy(row,col)
        self.guard()
        try:self.touch.motion('STATUS',(0,0))
        except Exception as error:
            self.disabled=True;self.candidate=None
            self.event('drag_preview_disabled',reason='Touch channel unavailable before any gesture: '+str(error))
            try:self.touch.close()
            except Exception:pass  # STATUS cannot begin a gesture.
            return False
        if not self._preview_input('DOWN',hand):return False
        try:self.guard()
        except Exception:
            with suppress(Exception):self.close()
            raise
        if not self.stationary_hand and not self._preview_input('MOVE',target):return False
        now=time.monotonic();self.count+=1
        self.held=dict(key=key,signature=key[0],slot=slot,row=row,col=col,target=target,tick=s['tick'],
                       last_tick=s['tick'],move_tick=s['tick'],started=now,heartbeat=now)
        self.event('drag_preview_started',slot=slot,row=row,col=col,tick=s['tick'])
        return True

    def matches(self,s,decision):
        if not self.held:return False
        return self.held['key']==(self.signature(s),decision['slot'],decision['row'],decision['col'])

    def matches_card(self,s,decision):
        """True when the held preview is already holding the exact card the model decided to PLAY."""
        if not self.held:return False
        return self.held['signature']==self.signature(s) and self.held['slot']==decision['slot']

    def release(self,s,decision):
        if not self.matches(s,decision):raise ValueError('Held preview does not match the model decision')
        self.guard()
        held=self.held
        result=self._play_input('UP',held['target'])
        self.selection_uncertain=False
        self.held=None;self.candidate=None;self.candidate_hits=0;self.cooldown=s['tick']+self.cooldown_ticks
        self.event('drag_preview_released',slot=held['slot'],row=held['row'],col=held['col'],tick=s['tick'],
                   held_ms=(time.monotonic()-held['started'])*1000,added_hold_ms=0)
        return result

    def move_and_release(self,s,decision):
        """Move an already-held card directly to the model's final tile and drop it instead of cancelling."""
        if not self.matches_card(s,decision):raise ValueError('Held preview card does not match the model decision')
        from .memory_play import screen_xy
        target=screen_xy(decision['row'],decision['col'])
        held=self.held
        self.guard()
        # MouseTouchStream.UP moves to the final tile before lifting. From the hand,
        # use this short combat motion instead of the slower cosmetic preview MOVE.
        if self.hand_preview_point is None and target!=held['target']:
            self._play_input('MOVE',target)
            self.guard()
        result=self._play_input('UP',target)
        self.selection_uncertain=False
        self.held=None;self.candidate=None;self.candidate_hits=0;self.cooldown=s['tick']+self.cooldown_ticks
        self.event('drag_preview_released',slot=held['slot'],row=decision['row'],col=decision['col'],tick=s['tick'],
                   moved=target!=held['target'],held_ms=(time.monotonic()-held['started'])*1000,added_hold_ms=0)
        return result

    def close(self):
        from .mouse_input import input_priority
        try:
            with input_priority(getattr(self.touch,'mouse',None),True):
                self.cancel('Controller ended')
        finally:self.touch.close()
