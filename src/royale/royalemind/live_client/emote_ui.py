"""Reviewed English quick-chat controls and opponent bubble detection for client 013.

Active play never waits for a screenshot or menu animation. PLAY/ABILITY closes a
pending menu immediately. A bounded background screenshot check reads only visible
opponent bubbles; no reading of private opponent emote state.
"""
import json,time
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from .data_files import data_path
from .install_config import ROOT
from .friendly_gestures import FriendlyGestures
from .drag_preview import DragPreview
from .game_strings import QUICK_CHAT,letters

ASSETS=ROOT/'runtime/gesture-reference'


def _rgb(path):
    with Image.open(path) as im:return np.asarray(im.convert('RGB')).copy()


SHIFT_PAD=16
# The open emote panel matches its reference by shape at about 0.85 to 0.92 on the PC window (live frames, 2026-11-23)
# and about 0.4 when it is closed, so it needs a lower bar than the chat button (0.961 there).
PANEL_THRESHOLD=.78
POST_MATCH_DISMISS_POINT=(540,1000)  # Neutral WINNER!/arena backdrop above the emote drawer
FINISH_COOLDOWN_TICKS=80             # ~4s spacing avoids Clash Royale's emote cooldown leaving the drawer open
_RESULT_PANEL_BOX=(235,1635,755,1785)
_RESULT_PANEL_SEARCH=(160,1580,840,1910)
_RESULT_PANEL_CACHE={}


def _result_panel_template():
    path=ASSETS/'emote-panel.png'
    try:
        if not path.is_file():return None
        key=(str(path),path.stat().st_mtime_ns)
        cached=_RESULT_PANEL_CACHE.get(key)
        if cached is not None:return cached
        ref=_rgb(path)
    except (OSError,ValueError):
        return None
    if ref.shape!=(1920,1080,3):return None
    x1,y1,x2,y2=_RESULT_PANEL_BOX
    tmpl=cv2.cvtColor(ref[y1:y2,x1:x2],cv2.COLOR_RGB2GRAY)
    _RESULT_PANEL_CACHE.clear()
    _RESULT_PANEL_CACHE[key]=tmpl
    return tmpl


def result_emote_panel_open(image_or_path):
    """True when the quick-chat emote drawer is visibly open in the lower band (battle or shifted WINNER! screen)."""
    try:
        image=image_or_path if isinstance(image_or_path,np.ndarray) else _rgb(image_or_path)
    except Exception:
        return False
    if image.shape!=(1920,1080,3):return False
    tmpl=_result_panel_template()
    if tmpl is None or tmpl.std()<2:return False
    sx1,sy1,sx2,sy2=_RESULT_PANEL_SEARCH
    search_rgb=image[sy1:sy2,sx1:sx2]
    search_gray=cv2.cvtColor(search_rgb,cv2.COLOR_RGB2GRAY)
    if search_gray.shape[0]<tmpl.shape[0] or search_gray.shape[1]<tmpl.shape[1]:return False
    _,best,_,(mx,my)=cv2.minMaxLoc(cv2.matchTemplate(search_gray,tmpl,cv2.TM_CCOEFF_NORMED))
    if best<PANEL_THRESHOLD:return False
    th,tw=tmpl.shape
    patch_gray=search_gray[my:my+th,mx:mx+tw]
    if abs(float(patch_gray.mean())-float(tmpl.mean()))>.25*max(1.,float(tmpl.mean())):return False
    patch_rgb=search_rgb[my:my+th,mx:mx+tw]
    if float((patch_rgb>=190).all(axis=2).mean())<.35:return False
    return True


def score(reference,image,box):
    x1,y1,x2,y2=box
    if image.shape!=(1920,1080,3):return 0.
    a=reference[y1:y2,x1:x2].astype(np.float32)
    b=image[y1:y2,x1:x2].astype(np.float32)
    # Preserve absolute light/dark values; dimmed or covered controls fail.
    exact=float(1-np.sqrt(np.mean((a-b)**2))/255.)
    if exact>=.92:return exact
    # The Official PC window is re-scaled and a little darker than the emulator the references came from, so
    # the same control sits a pixel or two away and the exact comparison never matches. Accept the control
    # when its shape matches in a small window around the box AND its brightness is still close to the
    # reference (a dimmed or covered control fails). The result stays on the same scale as the threshold.
    template=cv2.cvtColor(reference[y1:y2,x1:x2],cv2.COLOR_RGB2GRAY)
    if template.std()<2:return exact
    left,top=max(0,x1-SHIFT_PAD),max(0,y1-SHIFT_PAD)
    window=cv2.cvtColor(image[top:min(1920,y2+SHIFT_PAD),left:min(1080,x2+SHIFT_PAD)],cv2.COLOR_RGB2GRAY)
    if window.shape[0]<template.shape[0] or window.shape[1]<template.shape[1]:return exact
    _,best,_,(x,y)=cv2.minMaxLoc(cv2.matchTemplate(window,template,cv2.TM_CCOEFF_NORMED))
    patch=window[y:y+template.shape[0],x:x+template.shape[1]]
    if abs(float(patch.mean())-float(template.mean()))>.25*max(1.,float(template.mean())):return exact
    return max(exact,best*.97)


class OpponentBubbles:
    def __init__(self):
        self.border=cv2.cvtColor(_rgb(ASSETS/'opponent-bubble-border.png'),cv2.COLOR_RGB2GRAY)
        self.mask=cv2.imread(str(ASSETS/'opponent-bubble-mask.png'),cv2.IMREAD_GRAYSCALE)
        self.pixels=int(np.count_nonzero(self.mask));self.last=-100.;self.number=0
        self.visible=False;self.category=None;self.since=0.;self.sustained_at=0.
        self.ocr=None;self.text_disabled=False

    def text_bubble(self,image):
        # Quick-chat text lives in a white speech bubble above the enemy king.
        # Only recognize an exact allowlisted phrase, not names, arbitrary OCR
        # text or inferred sentiment. Never inspect the player's bottom half.
        region=image[170:850,90:990]
        white=np.all(region>=225,axis=2).astype(np.uint8)
        _,_,stats,_=cv2.connectedComponentsWithStats(white,8)
        candidates=[]
        for x,y,w,h,area in stats[1:]:
            if 85<=w<=500 and 40<=h<=190 and 1.4<=w/h<=8 and area/(w*h)>=.6:
                candidates.append((x,y,w,h))
        if not candidates or self.text_disabled:return None
        try:
            if self.ocr is None:
                from rapidocr_onnxruntime import RapidOCR
                self.ocr=RapidOCR(intra_op_num_threads=1,inter_op_num_threads=1,use_cls=False)
            # English, plus the same five quick-chat phrases in Spanish, French, German and Portuguese.
            allowed={'wow':'wow','thanks':'thanks','wellplayed':'well_played',
                     'goodluck':'good_luck','goodgame':'good_game',**QUICK_CHAT}
            for x,y,w,h in sorted(candidates,key=lambda box:box[1])[:2]:
                # Remove the rounded outline before reading stylized quick-chat
                # lettering, then require exact phrase agreement at two scales.
                crop=region[y+8:y+h-8,x+8:x+w-8].copy()
                ys,xs=np.where(np.all(crop<160,axis=2))
                if len(xs)<15:continue
                crop=crop[max(0,ys.min()-4):ys.max()+5,max(0,xs.min()-4):xs.max()+5]
                crop=cv2.copyMakeBorder(crop,10,10,10,10,cv2.BORDER_CONSTANT,value=(255,255,255))
                answers=[]
                for scale in (1.,1.5):
                    reading=cv2.resize(crop,None,fx=scale,fy=scale)
                    rows,_=self.ocr(cv2.cvtColor(reading,cv2.COLOR_RGB2BGR),use_det=False,use_cls=False)
                    if not rows or len(rows)!=1:break
                    phrase,confidence=rows[0];key=letters(phrase)     # accents folded: "Bien joué!" -> bienjoue
                    if key not in allowed or confidence<.85:break
                    answers.append((key,float(confidence)))
                if len(answers)==2 and answers[0][0]==answers[1][0]:
                    return dict(category=allowed[answers[0][0]],confidence=min(a[1] for a in answers),x=int(x)+90,y=int(y)+170)
        except Exception:
            # Cosmetic OCR is optional. Its failure must never stop a battle.
            self.text_disabled=True
        return None

    def inspect(self,image,at):
        if image.shape!=(1920,1080,3):return None
        region=cv2.cvtColor(image[100:850],cv2.COLOR_RGB2GRAY)
        distances=cv2.matchTemplate(region,self.border,cv2.TM_SQDIFF,mask=self.mask)
        error=float(np.nanmin(distances))/(self.pixels*255.*255.)
        confidence=1-np.sqrt(max(0.,error))
        bubble=None
        if confidence>=.93:
            _,_,point,_=cv2.minMaxLoc(distances)
            bubble=dict(category='emote',confidence=float(confidence),x=point[0],y=point[1]+100)
        else:bubble=self.text_bubble(image)
        if not bubble:self.visible=False;return None
        category=bubble['category']
        if not self.visible or at-self.last>4 or category!=self.category:
            self.number+=1;self.since=at;self.sustained_at=at
        sustained=at-self.since>=6
        if sustained and at-self.sustained_at>=6:
            self.number+=1;self.sustained_at=at
        self.last=at
        self.visible=True;self.category=category
        return dict(bubble,identity=f'opponent-bubble-{self.number}',sustained=sustained,observed_at=at)


class EmoteUI:
    CLOSE_SETTLE_SECONDS=.15
    VERIFY_CLOSED_WINDOW_SECONDS=2.5
    DISMISS_COOLDOWN_SECONDS=.45
    MAX_STUCK_DISMISS_BURST=3
    STUCK_BACKOFF_SECONDS=3.0

    def __init__(self,tap,guard,event,folder,*,max_per_battle=None,slot_odds='default',slot_weights=None):
        self.tap,self.guard,self.event,self.folder=tap,guard,event,Path(folder)
        self.profile=json.loads(data_path('gestures-160635013.json').read_text())
        self.closed=_rgb(ASSETS/'chat-closed.png');self.panel=_rgb(ASSETS/'emote-panel.png')
        self.fists=[self.panel]
        if (ASSETS/'fist-variant.png').exists():self.fists.append(_rgb(ASSETS/'fist-variant.png'))
        self.bubbles=OpponentBubbles();self.schedule=FriendlyGestures(max_per_battle=max_per_battle,slot_odds=slot_odds,slot_weights=slot_weights)
        self.image=None;self.frame_at=0.;self.frame_started_at=0.;self.opened=None;self.pending_bubble=None;self.disabled=False
        self.selection_uncertain=False
        self.verify_closed_until=0.;self._last_dismiss_at=0.;self._close_settled_at=0.;self._verify_required_after=0.;self._dismiss_attempts=0
        self.settle_waited=0.0
        self._panel_cache_key=None;self._panel_cache_val=False

    def observe_frame(self,path,ended_ns,started_ns=None):
        self.apply_frame(self.prepare_frame(path,ended_ns,started_ns=started_ns,inspect_bubbles=False))

    def prepare_frame(self,path,ended_ns,started_ns=None,*,inspect_bubbles=True):
        image=_rgb(path);at=ended_ns/1e9
        started_at=started_ns/1e9 if started_ns is not None else at
        if image.shape!=(1920,1080,3):raise ValueError('Unrecognized emote capture dimensions')
        panel_open=all(score(self.panel,image,box)>=PANEL_THRESHOLD for box in self.profile['panel_boxes'])
        return dict(image=image,at=at,started_at=started_at,bubble=self.bubbles.inspect(image,at) if inspect_bubbles else None,panel_open=panel_open)

    def apply_frame(self,frame):
        if frame is None or frame['at']<self.frame_at:return
        image,at,bubble=frame['image'],frame['at'],frame['bubble']
        self.image,self.frame_at=image,at
        self.frame_started_at=frame.get('started_at',at)
        if 'panel_open' in frame:
            self._panel_cache_key=(id(image),at)
            self._panel_cache_val=bool(frame['panel_open'])
        else:
            self._panel_cache_key=None
        if bubble:self.pending_bubble=bubble

    def needs_frame(self,s=None):
        now=time.monotonic()
        if self.disabled:return False
        if self.opened is not None:return now-self.opened['at']>=.18 and now-self.frame_at>=.2
        if now<self.verify_closed_until:
            # Wait until after close settlement before requesting the verification screenshot,
            # and always request one if the latest frame predates _verify_required_after.
            return now>=self._close_settled_at and (self._frame_started_at()<self._verify_required_after or now-self.frame_at>=.2)
        # One worker, at most one outstanding capture. Poll every ~0.75s so short
        # opponent emote bubbles are caught reliably before they fade.
        return not self.schedule.cap_reached() and (self.schedule.replies<self.schedule.MAX_REPLIES or self.schedule.idle_sent<self.schedule.MAX_IDLE) and now-self.frame_at>=.75 and (s is None or FriendlyGestures.reply_safe(s))

    def _mark_closed(self,now):
        self._last_dismiss_at=now
        self._close_settled_at=now+self.CLOSE_SETTLE_SECONDS
        self._verify_required_after=max(self._verify_required_after,self._close_settled_at)
        self.verify_closed_until=max(self.verify_closed_until,now+self.VERIFY_CLOSED_WINDOW_SECONDS)

    PANEL_ANIMATION_SECONDS=.18

    def _tap_not_registered(self):
        """True when a screenshot that started after the panel had time to open shows the chat button back in its closed
        look and no open panel: the chat tap never registered (a dropped click). The chat tap and the close tap are the
        same toggle point, so tapping again would open the panel over the card hand instead of closing it. Anything
        less clear (no screenshot yet, a partly matching panel, a dimmed button) still closes, as before."""
        opened=self.opened
        if opened is None or self.image is None or self._frame_started_at()<opened['at']+self.PANEL_ANIMATION_SECONDS:return False
        if self.panel_verified() or result_emote_panel_open(self.image):return False
        return score(self.closed,self.image,self.profile['closed_box'])>=self.profile['threshold']

    def close_menu(self,reason):
        if self.opened is None:return False
        if self._tap_not_registered():
            # The chat tap never produced a panel (a dropped click). Do not toggle: a later verified frame still
            # closes anything that does turn out to be open, through dismiss_if_visible.
            self.opened=None;self.selection_uncertain=True;self._dismiss_attempts=0
            self._verify_required_after=max(self._verify_required_after,time.monotonic())
            self.verify_closed_until=max(self.verify_closed_until,time.monotonic()+self.VERIFY_CLOSED_WINDOW_SECONDS)
            self.event('friendly_emote_close_skipped',reason=reason,detail='Chat button still closed after the tap; no toggle tap sent')
            return True
        self.guard();self.tap(*self.profile['close']);self.opened=None;self.selection_uncertain=True
        self._dismiss_attempts=0
        self._mark_closed(time.monotonic())
        self.event('friendly_emote_menu_closed',reason=reason)
        return True

    def _frame_started_at(self):
        return self.frame_started_at if self.frame_started_at>0. else self.frame_at

    def _panel_is_freshly_visible(self,now):
        if self.disabled or self.image is None:return False
        frame_start=self._frame_started_at()
        return frame_start>=self._close_settled_at and now-self.frame_at<=3.0 and self.panel_verified()

    def dismiss_if_visible(self,reason='Stuck emote panel detected'):
        """Close a known-open panel or recover a verified stuck-open panel. Never sleeps."""
        if self.opened is not None:
            return self.close_menu(reason)
        if self.disabled or self.image is None:return False
        now=time.monotonic()
        frame_start=self._frame_started_at()
        # Require a screenshot whose capture STARTED after the last close settle window so an
        # in-flight closing animation frame can never trigger a second toggle that reopens chat.
        if frame_start<self._close_settled_at or now-self.frame_at>3.0:
            return False
        if not self.panel_verified():
            if frame_start>=self._verify_required_after:
                self._dismiss_attempts=0
                self.verify_closed_until=0.
            return False
        cooldown=self.STUCK_BACKOFF_SECONDS if self._dismiss_attempts>=self.MAX_STUCK_DISMISS_BURST else self.DISMISS_COOLDOWN_SECONDS
        if now-self._last_dismiss_at<cooldown:
            return False
        self.guard();self.tap(*self.profile['close']);self.selection_uncertain=True
        self._dismiss_attempts+=1
        self._mark_closed(time.monotonic())
        self.event('friendly_emote_menu_closed',reason=reason,stuck_recovery=True,attempt=self._dismiss_attempts)
        return True

    def before_play(self,sleep=time.sleep):
        """Pre-play gate. Returns True only while the panel is still verified open: a play never taps through it.

        A panel that was just closed (here, or moments ago) is only finishing its close animation. Its remaining settle
        time (at most CLOSE_SETTLE_SECONDS) is waited out here and the play goes ahead, exactly as the next decision
        would have after a discard, without discarding this one and asking the model again on every tick of the
        settle window. settle_waited holds the seconds waited (0.0 when none); after a wait the caller reads the game
        again before playing."""
        self.settle_waited=0.0
        self.dismiss_if_visible('Card or ability takes priority')
        now=time.monotonic()
        if self._panel_is_freshly_visible(now):
            return True
        remaining=min(self._close_settled_at-now,self.CLOSE_SETTLE_SECONDS)
        if remaining>0:
            sleep(remaining)
            self.settle_waited=float(remaining)
            self.event('friendly_emote_settle_wait',waited_ms=round(remaining*1000,1))
        return False

    def note_unconfirmed_play(self,*,allow_tap=True):
        if self.disabled:return
        now=time.monotonic()
        self._verify_required_after=max(self._verify_required_after,now)
        self.verify_closed_until=max(self.verify_closed_until,now+self.VERIFY_CLOSED_WINDOW_SECONDS)
        if allow_tap:
            self.dismiss_if_visible('Unconfirmed play while emote panel visible')

    def panel_verified(self):
        if self.image is None:return False
        key=(id(self.image),self.frame_at)
        if self._panel_cache_key==key:
            return self._panel_cache_val
        val=all(score(self.panel,self.image,box)>=PANEL_THRESHOLD for box in self.profile['panel_boxes'])
        self._panel_cache_key=key
        self._panel_cache_val=val
        return val

    def wait(self,s,decision,*,selected=None,held_card=False):
        if time.monotonic()<self._close_settled_at:return True
        if self.disabled:return False
        if self.pending_bubble:
            b,self.pending_bubble=self.pending_bubble,None
            if 0<=time.monotonic()-b.get('observed_at',self.frame_at)<=3:
                self.schedule.opponent_emote(b['identity'],s['tick'],b.get('category','emote'),b.get('sustained',False))
                self.event('opponent_emote_observed',tick=s['tick'],confidence=b['confidence'],identity=b['identity'],
                           category=b.get('category','emote'),sustained=b.get('sustained',False))
        if self.opened:
            safe=FriendlyGestures.reply_safe(s) if self.opened.get('reply') else DragPreview.quiet(s)
            if not safe or held_card:
                self.close_menu('Board needs attention');return True
            if time.monotonic()-self.opened['at']>2:
                scores=[round(score(self.panel,self.image,box),3) for box in self.profile['panel_boxes']] if self.image is not None else []
                self.event('friendly_emote_panel_unverified',intent=self.opened['intent'],scores=scores)
                self.close_menu('Menu was not verified promptly');return True
            if self._frame_started_at()>=self.opened['at'] and self.image is not None:
                if self.panel_verified():
                    self._send_open();return True
            return True
        now=time.monotonic()
        if self.dismiss_if_visible('Stuck emote panel detected') or now<self._close_settled_at or self._panel_is_freshly_visible(now):
            return True
        if held_card:return False
        intent=self.schedule.choose(s,decision)
        if not intent or self.image is None or time.monotonic()-self.frame_at>2:return False
        source=getattr(self.schedule,'last_choice_source',None)
        is_reply_intent=source in ('reply','tower')
        # A highlighted card has no active touch. Sending or closing marks it for reselection.
        closed=score(self.closed,self.image,self.profile['closed_box'])
        if closed<self.profile['threshold']:
            if time.monotonic()-getattr(self,'skip_logged',0.)>30:
                self.skip_logged=time.monotonic()
                self.event('friendly_emote_skipped',intent=intent,reason='Chat button not recognised',score=round(closed,3))
            return False
        context=dict(self.schedule.pending or {}) if source=='reply' else {}
        self.guard();self.schedule.consume(intent,s['tick'])
        self.event('friendly_emote_intent_consumed',intent=intent,tick=s['tick'],opponent=context)
        self.tap(*self.profile['chat']);self.opened=dict(intent=intent,at=time.monotonic(),reply=is_reply_intent,tick=s['tick'])
        if selected is not None:self.selection_uncertain=True
        return True

    def _send_open(self):
        intent=self.opened['intent'];key=intent
        if intent=='emote_random':
            slots=self.profile.get('emote_slots') or []
            # Settings' Emote slot chances weight this pick; default stays the uniform choice. All slots at 0: text reply.
            point=self.schedule.pick_emote_slot(slots)
            if point is not None:
                self.guard();self.event('friendly_emote_input_consumed',intent=intent,button='emote_slot',point=point)
                self.tap(*point);self.opened=None;self.selection_uncertain=True
                self._dismiss_attempts=0
                self._mark_closed(time.monotonic())
                self.event('friendly_emote_tap_sent',intent=intent,button='emote_slot',point=point)
                return
            # No slot to tap (every slot set to 0): the reviewed text reply, Thanks! in the opening like friendly_reply.
            tick=self.opened.get('tick')
            key='reply_thanks' if type(tick) is int and tick<FriendlyGestures.OPENING_TICKS else 'text_reply'
        if intent=='friendly_reply' and max(score(ref,self.image,self.profile['fist_box']) for ref in self.fists)<self.profile['threshold']:
            # Unknown/reordered custom emotes: only reviewed text. The Well played! text, except in the
            # opening seconds of a battle, when nothing has been played yet: Thanks! there.
            tick=self.opened.get('tick')
            key='reply_thanks' if type(tick) is int and tick<FriendlyGestures.OPENING_TICKS else 'text_reply'
        if key in ('reply_wow','reply_thanks','reply_well_played'):
            box=self.profile['reply_boxes'][key]
            if score(self.panel,self.image,box)<PANEL_THRESHOLD:
                self.close_menu('Reply button did not match reviewed text');return
        self.guard();self.event('friendly_emote_input_consumed',intent=intent,button=key)
        self.tap(*self.profile[key]);self.opened=None;self.selection_uncertain=True
        self._dismiss_attempts=0
        self._mark_closed(time.monotonic())
        self.event('friendly_emote_tap_sent',intent=intent,button=key)

    def finish(self,s,capture):
        if self.disabled:return
        self.close_menu('Battle ended')
        if not s or not s['finalized'] or self.schedule.finished or self.schedule.cap_reached():return
        if isinstance(s.get('tick'),int) and 0<=s['tick']-self.schedule.last_tick<FINISH_COOLDOWN_TICKS:
            self.schedule.finished=True
            self.event('friendly_emote_skipped',intent='finish',reason='Recent emote cooldown near match end')
            return
        p=self.folder/'good-game-before.png';record=capture(p);self.observe_frame(p,record['capture_ended_ns'],started_ns=record.get('capture_started_ns'))
        if score(self.closed,self.image,self.profile['closed_box'])<self.profile['threshold']:return
        from .memory_policy import ARENA_TOWERS
        own_id=s.get('own')
        own_t=sum(1 for u in s.get('entities',[]) if u.get('name') in ARENA_TOWERS and u.get('hp',0)>0 and u.get('owner')==own_id)
        opp_t=sum(1 for u in s.get('entities',[]) if u.get('name') in ARENA_TOWERS and u.get('hp',0)>0 and u.get('owner')!=own_id)
        won=True if own_t>opp_t else False if own_t<opp_t else None
        intent=self.schedule.choose_finish(won)
        if not intent:return
        self.guard();self.schedule.consume_finish(s['tick'])
        self.tap(*self.profile['chat']);self.opened=dict(intent=intent,at=time.monotonic())
        time.sleep(.2)  # The battle has ended; active play never sleeps for a gesture.
        p=self.folder/'good-game-panel.png';record=capture(p);self.observe_frame(p,record['capture_ended_ns'],started_ns=record.get('capture_started_ns'))
        if self.panel_verified():
            self._send_open()
            time.sleep(.25)
            after_p=self.folder/'good-game-after.png';after_rec=capture(after_p)
            self.observe_frame(after_p,after_rec['capture_ended_ns'],started_ns=after_rec.get('capture_started_ns'))
            if self.panel_verified() or result_emote_panel_open(self.image):
                self.guard()
                dismiss_pt=self.profile['close'] if self.panel_verified() else POST_MATCH_DISMISS_POINT
                self.tap(*dismiss_pt);self.selection_uncertain=True
                self._mark_closed(time.monotonic())
                self.event('friendly_emote_menu_closed',reason='Dismissed stuck post-match emote panel',post_match=True)
        elif result_emote_panel_open(self.image):
            self.guard()
            self.tap(*POST_MATCH_DISMISS_POINT);self.opened=None;self.selection_uncertain=True
            self._dismiss_attempts=0
            self._mark_closed(time.monotonic())
            self.event('friendly_emote_menu_closed',reason='Dismissed shifted post-match emote panel',post_match=True)
        else:
            self.close_menu('Result emote panel could not be verified')
