"""Playful, bounded replies to verified opponent-only emote events.

This scheduler does not inject inputs or infer an emote from arbitrary movement.
A play/ability, pending command or held card always takes priority over a reply.
"""
import random
from .drag_preview import DragPreview
from .memory_policy import ARENA_TOWERS,Encoder
from .emote_weights import clean_emote_slot_weights,emote_slots_off


class FriendlyGestures:
    REPLIES=('friendly_reply','reply_wow','reply_thanks','reply_well_played','emote_random')
    IDLE_POOL=('friendly_reply','reply_wow','reply_thanks','reply_well_played','emote_random','emote_random')
    TOWER_TAKEN_POOL=('emote_random','emote_random','reply_wow','reply_well_played','friendly_reply')
    TOWER_LOST_POOL=('emote_random','reply_wow','reply_well_played','friendly_reply')
    FINISH_WIN_POOL=('good_game','good_game','reply_well_played','emote_random')
    FINISH_LOSS_POOL=('good_game','good_game','reply_well_played','reply_wow','emote_random')
    # Streamer Mode's Hype reaction style (use_emote_style('hype')): a reaction to every tower taken, wins celebrated
    # mostly with the player's own equipped emotes, and a livelier idle cadence. It only changes which gesture is picked
    # and how often; every gate (WAIT only, p_act, reply_safe, quiet, caps) is the same as Standard.
    EMOTE_STYLES=('standard','hype')
    HYPE_TOWER_TAKEN_CHANCE=1.0
    HYPE_TOWER_TAKEN_POOL=('emote_random','emote_random','emote_random','reply_wow','friendly_reply')
    HYPE_FINISH_WIN_POOL=('emote_random','emote_random','emote_random','good_game','reply_well_played')
    IDLE_GAP_TICKS=(500,1100)        # Standard: 25 to 55 game seconds between unprompted idle emotes
    HYPE_IDLE_GAP_TICKS=(300,660)    # Hype: 15 to 33 game seconds (IDLE_COOLDOWN_TICKS and MAX_IDLE still apply)
    emote_style='standard'
    MAX_REPLIES=24;MAX_IDLE=10
    SLOT_ODDS_CHOICES=('less','default','more')
    REPLY_COOLDOWN_TICKS=60      # 3 game seconds between normal opponent-emote replies
    BURST_COOLDOWN_TICKS=160     # 8 game seconds after a spam burst (still bounded)
    MAX_OPEN_P_ACT=0.05   # no emote panel while the model's chance of playing is at least this
    IDLE_COOLDOWN_TICKS=220      # 11 game seconds for unprompted idle/greeting gestures
    TOWER_REACTION_CHANCE=0.5
    TOWER_COOLDOWN_TICKS=80      # 4 game seconds minimum spacing for tower reactions
    PENDING_WINDOW_TICKS=180     # 9 game seconds to reply after observing an opponent emote
    OPENING_TICKS=600            # first 30 game seconds: nothing has been played yet for "Well played!" to praise

    def __init__(self,rng=None,*,max_per_battle=None,slot_odds='default',slot_weights=None):
        if max_per_battle is not None and (type(max_per_battle) is not int or max_per_battle<1):
            raise ValueError('max_per_battle must be a positive integer or None')
        if slot_odds not in self.SLOT_ODDS_CHOICES:
            raise ValueError('slot_odds must be less, default, or more')
        # None (or 8 equal weights): the original uniform rng.choice over the equipped slots, bit for bit.
        self.slot_weights=clean_emote_slot_weights(slot_weights)
        self.greeted=False;self.finished=False;self.last_tick=-10000
        self.replies=0;self.seen=set();self.pending=None;self.recent=[]
        self.rng=rng or random.Random();self.idle_sent=0;self.next_idle=None
        self.own_towers=None;self.enemy_towers=None;self.tower_event=None
        self.last_choice_source=None
        self.max_per_battle=max_per_battle;self.slot_odds=slot_odds;self.sent=0

    def cap_reached(self):
        return self.max_per_battle is not None and self.sent>=self.max_per_battle

    def use_emote_style(self,style):
        """Set the reaction style, 'standard' (today's behaviour, same RNG draws) or 'hype' (Streamer Mode). Returns self."""
        if type(style) is not str or style not in self.EMOTE_STYLES:
            raise ValueError('emote_style must be standard or hype')
        self.emote_style=style
        return self

    def _idle_gap(self):
        return self.rng.randint(*(self.HYPE_IDLE_GAP_TICKS if self.emote_style=='hype' else self.IDLE_GAP_TICKS))

    def _apply_slot_odds(self,intent,source,tick=None):
        if intent is None or self.slot_odds=='default':
            return intent
        if self.slot_odds=='less':
            if intent=='emote_random' and self.rng.random()<0.7:
                if type(tick) is int and tick<self.OPENING_TICKS:
                    return 'reply_thanks'
                return 'reply_well_played'
            return intent
        if self.slot_odds=='more':
            # With every emote slot set to 0 there is no own emote to favour, so More leaves replies as they are.
            if source in ('reply','idle','tower') and intent in self.REPLIES and intent!='emote_random' and not emote_slots_off(self.slot_weights) and self.rng.random()<0.5:
                return 'emote_random'
            return intent
        return intent

    def pick_emote_slot(self,slots):
        """Pick one equipped emote slot (a tap point) for emote_random, or None to send the text reply instead.

        slots: the calibrated points in Clash Royale's order (top row slots 1-4, bottom row 5-8).
        No custom weights: rng.choice over every slot, exactly as before. Custom weights: slot i gets weight[i]
        (a slot past the 8th gets 0; missing slots are simply not offered), drawn with the same seeded rng.
        Every offered slot at 0 (for example all eight set to 0): None."""
        if not slots:return None
        if self.slot_weights is None:return self.rng.choice(slots)
        weights=[self.slot_weights[i] if i<len(self.slot_weights) else 0 for i in range(len(slots))]
        if not any(weights):return None
        return self.rng.choices(slots,weights=weights)[0]

    @staticmethod
    def reply_safe(s):
        """True when replying to an opponent emote will not interfere with imminent defence."""
        if s['finalized'] or s.get('projectiles'):return False
        for unit in s.get('entities',[]):
            if unit['owner']!=s['own'] and unit['name'] not in ARENA_TOWERS:
                if Encoder.canonical(unit,s['own'])[1]<17500:return False
        return True

    def observe_towers(self,s):
        """Detect live tower takedowns / losses so LarryZero reacts naturally."""
        if s.get('finalized'):return
        own_id=s.get('own')
        own_alive=sum(1 for u in s.get('entities',[]) if u.get('name') in ARENA_TOWERS and u.get('hp',0)>0 and u.get('owner')==own_id)
        enemy_alive=sum(1 for u in s.get('entities',[]) if u.get('name') in ARENA_TOWERS and u.get('hp',0)>0 and u.get('owner')!=own_id)
        if self.own_towers is None or self.enemy_towers is None:
            if own_alive or enemy_alive:
                self.own_towers,self.enemy_towers=own_alive,enemy_alive
            return
        if enemy_alive<self.enemy_towers or own_alive<self.own_towers:
            kind='tower_taken' if enemy_alive<self.enemy_towers else 'tower_lost'
            # Roll once when the tower falls. Repeated WAITs cannot turn a skip into a reply.
            self.tower_event=None
            chance=self.HYPE_TOWER_TAKEN_CHANCE if self.emote_style=='hype' and kind=='tower_taken' else self.TOWER_REACTION_CHANCE
            # A certain reaction (Hype, tower taken) needs no draw; Standard draws exactly as before. Sending stays gated.
            if chance>=1 or self.rng.random()<chance:
                self.tower_event=dict(kind=kind,tick=s['tick'])
        self.own_towers,self.enemy_towers=own_alive,enemy_alive

    def opponent_emote(self, identity, tick, category='emote', sustained=False):
        if not isinstance(identity,str) or not identity or type(tick) is not int:return
        if identity in self.seen:return
        self.seen.add(identity)
        # Retain a bounded recent set; a UI adapter supplies a unique bubble occurrence,
        # not a frame ID, so a persistent bubble cannot cause repeated replies.
        if len(self.seen)>128:self.seen={identity}
        if category not in ('emote','wow','thanks','well_played','good_luck','good_game'):category='emote'
        self.recent=[item for item in self.recent if 0<=tick-item[0]<=200]
        self.recent.append((tick,category))
        self.pending=dict(identity=identity,tick=tick,category=category,
                          burst=len(self.recent)>=3 or bool(sustained))

    def choose(self,s,decision,*,pending_input=False,held_card=False):
        intent=self._choose_intent(s,decision,pending_input=pending_input,held_card=held_card)
        return self._apply_slot_odds(intent,self.last_choice_source,tick=s.get('tick'))

    def _choose_intent(self,s,decision,*,pending_input=False,held_card=False):
        tick=s['tick']
        self.last_choice_source=None
        self.observe_towers(s)
        if self.pending is not None and not (0<=tick-self.pending['tick']<=self.PENDING_WINDOW_TICKS):
            self.pending=None
        if self.tower_event is not None and not (0<=tick-self.tower_event['tick']<=160):
            self.tower_event=None
        if self.cap_reached():return None
        if s['finalized']:
            if not self.finished:
                self.last_choice_source='finish'
                return 'good_game'
            return None
        if decision.get('kind')!='WAIT' or pending_input or held_card:return None
        # The model is close to playing a card: opening the panel now would make that play wait for it to close.
        thinking=decision.get('thinking')
        p_act=thinking.get('p_act') if isinstance(thinking,dict) else None
        if isinstance(p_act,(int,float)) and not isinstance(p_act,bool) and p_act>=self.MAX_OPEN_P_ACT:return None
        quiet=DragPreview.quiet(s)
        if quiet and tick-self.last_tick>=self.IDLE_COOLDOWN_TICKS and not self.greeted and 90<=tick<=250:
            self.last_choice_source='greeting'
            return 'good_luck'
        if self.pending and self.replies<self.MAX_REPLIES and 0<=tick-self.pending['tick']<=self.PENDING_WINDOW_TICKS:
            cooldown=self.BURST_COOLDOWN_TICKS if self.pending['burst'] else self.REPLY_COOLDOWN_TICKS
            if tick-self.last_tick>=cooldown and self.reply_safe(s):
                # Respond to what was visibly observed, without claiming an opponent
                # intended toxicity. Repeated/sustained emotes get one varied reply,
                # never a matching stream of spam. No gameplay RNG or timing changes.
                self.last_choice_source='reply'
                category=self.pending['category']
                if self.pending['burst']:intent=('reply_wow','friendly_reply','reply_thanks','emote_random')[self.replies%4]
                elif category=='wow':intent='reply_wow'
                elif category in ('well_played','good_luck'):intent='reply_thanks'
                elif category=='thanks':intent='friendly_reply'
                else:intent=self.REPLIES[self.replies%len(self.REPLIES)]
                # "Well played!" before anything has been played reads as sarcasm; thank them instead.
                if intent=='reply_well_played' and tick<self.OPENING_TICKS:intent='reply_thanks'
                return intent
        if self.tower_event and 0<=tick-self.tower_event['tick']<=160:
            if tick-self.last_tick>=self.TOWER_COOLDOWN_TICKS and self.reply_safe(s):
                self.last_choice_source='tower'
                taken_pool=self.HYPE_TOWER_TAKEN_POOL if self.emote_style=='hype' else self.TOWER_TAKEN_POOL
                pool=taken_pool if self.tower_event['kind']=='tower_taken' else self.TOWER_LOST_POOL
                return self.rng.choice(pool)
        if not quiet or tick-self.last_tick<self.IDLE_COOLDOWN_TICKS:return None
        # Now and then, a friendly emote nobody asked for, in a quiet moment. Spaced 25 to 55 game seconds
        # apart (Hype: 15 to 33) with a small cap, never in answer to nothing more often than that.
        if self.idle_sent<self.MAX_IDLE and tick>=600:
            if self.next_idle is None:self.next_idle=tick+self.rng.randint(0,400)
            if tick>=self.next_idle:
                self.last_choice_source='idle'
                return self.rng.choice(self.IDLE_POOL)
        return None

    def choose_finish(self,won=None):
        """Pick a fun end-of-match gesture (Good game!, Well played!, Wow!, or a random emote)."""
        if self.finished or self.cap_reached():return None
        win_pool=self.HYPE_FINISH_WIN_POOL if self.emote_style=='hype' else self.FINISH_WIN_POOL
        pool=win_pool if won is True else self.FINISH_LOSS_POOL if won is False else ('good_game','reply_well_played','emote_random')
        return self._apply_slot_odds(self.rng.choice(pool),'finish')

    def consume_finish(self,tick):
        self.finished=True;self.sent+=1;self.last_tick=tick

    def consume(self,intent,tick):
        """Consume before an input attempt; uncertain sends are never retried."""
        source=self.last_choice_source
        self.last_choice_source=None
        if intent=='good_luck':self.greeted=True
        elif intent=='good_game':self.finished=True
        elif intent in self.REPLIES:
            if source=='idle':
                self.idle_sent+=1;self.next_idle=tick+self._idle_gap()
            elif source=='tower' or (source is None and self.pending is None and self.tower_event is not None):
                self.tower_event=None
            elif source=='reply' or (source is None and self.pending is not None and 0<=tick-self.pending['tick']<=self.PENDING_WINDOW_TICKS):
                self.replies+=1;self.pending=None
            else:
                self.idle_sent+=1;self.next_idle=tick+self._idle_gap()
        else:raise ValueError('Unsupported goodwill gesture')
        self.sent+=1;self.last_tick=tick
