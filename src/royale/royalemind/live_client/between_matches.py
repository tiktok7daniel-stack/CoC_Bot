"""Optional, bounded menu visits and verified result-screen continuation.

Only automatic sessions use this module. It never changes battle decisions,
opens a purchase, sends chat, or accepts a friendly invitation.
"""
from pathlib import Path
import random,time
import cv2
import numpy as np
from PIL import Image
from .install_config import ROOT
from .image_match import open_image
from . import game_strings as gs

ASSETS=ROOT/'runtime/boundary-reference'
BATTLE_TAB_BOX=(365,1750,535,1915)
BOXES={
    'profile':((405,85,675,250),(955,150,1040,235)),
    'social':((735,255,950,460),(80,600,340,665)),
    'clan-chat':((935,65,1045,175),(400,1790,680,1900),(105,1585,265,1668),(320,1570,565,1675)),
    'battle-tab':(BATTLE_TAB_BOX,),
    'play-again':((240,1695,500,1795),(580,1700,830,1795)),
}
# On Clash Royale's 5-tab bar (Shop, Cards, Battle, Social/Clan, Events/Tournaments), Social sits in
# Tab 4 (x~720..900, center 810), while Tab 5 (x~900..1080, center 980) is the Events/Leaderboard tab.
# 4-tab or alternate layouts can still place the blue-and-gold Social shield in the rightmost slot, so
# detect_social_tab_point() checks the verified lobby frame before tapping and defaults to Tab 4.
SOCIAL_TAB_POINT=('810','1825')
SOCIAL_TAB_ALT_POINT=('980','1825')
SOCIAL_TAB4_BOX=(720,1760,900,1900)
SOCIAL_TAB5_BOX=(900,1760,1080,1900)
BATTLE_TAB_POINT=('450','1825')
# How long after a Battle-tab tap the lobby should be showing before a dropped tap is suspected.
BATTLE_TAB_RETRY_WAIT=.9
CLAN_CHAT_OK_BOX=(400,1790,680,1900)
CLAN_CHAT_OK_POINT=('540','1845')
# Shown when an optional visit cannot get back to the Battle lobby (instead of the generic lobby timeout). It says
# LarryZero opened the screen (the user did not), what to tap in the game, and where the visits are switched off.
_VISITS_OFF_HINT=' To stop these visits, turn off Profile and clan visits in Setup & settings.'
VISIT_UNRECOVERED_MESSAGES={
    'clan':('LarryZero opened your clan chat between matches and could not get back to the Battle lobby, so autoplay '
            'stopped. In the game, close the clan chat and go back to the Battle tab, then start autoplay again.'+_VISITS_OFF_HINT),
    'profile':('LarryZero opened your profile between matches and could not get back to the Battle lobby, so autoplay '
               'stopped. In the game, close the profile, then start autoplay again.'+_VISITS_OFF_HINT),
}
VISIT_UNRECOVERED_MESSAGE=('LarryZero opened your profile or clan chat between matches and could not get back to the '
    'Battle lobby, so autoplay stopped. In the game, go back to the Battle tab, then start autoplay again.'+_VISITS_OFF_HINT)
LOBBY_TIMEOUT_PREFIX='The game did not return to the selected lobby'
# After the lobby wait runs out the visit climbs a short, bounded ladder of reviewed recovery taps. Every rung
# first looks at the screen (two settled frames) and taps only the control that belongs to a screen it positively
# recognises: the profile's close button, the clan chat's OK (its back button), or the Battle tab in the bottom bar
# (also reached from the Social screen). Never Battle, Join, Claim, a purchase, a setting or the chat box.
RETURN_LADDER_RUNGS=4        # looks (and taps) per visit, across the visit's own return and the session's recovery
RETURN_LADDER_SECONDS=150    # no new rung starts after this long (a rung's own lobby wait can run on to LOBBY_WAIT_SECONDS)
RETURN_LADDER_OK_TAPS=2      # clan chat OK taps allowed inside the ladder, besides the visit's own OK recovery
RETURN_UNKNOWN_PAUSE=2.0     # unknown or changing screen: send nothing, give the game this long, look again
# After this many visits whose return needed the ladder in one session, visits are switched off for it.
ASSISTED_RETURNS_BEFORE_OFF=2
PROFILE_CLOSE_POINT=('995','190')
# Top-right Clan War shield + purple Friendly Battle button stay identical even when Request Cards shows a
# red notification badge or cooldown timer.
CLAN_CHAT_REQUIRED_BOXES=((935,65,1045,175),(320,1570,565,1675))

CONTROL_EXACT_MIN=.97
CONTROL_SHIFT_MIN=.93    # the Official PC window is re-scaled, so controls sit a few pixels off the reference
SHIFT_PAD=14

def _shifted_score(reference,frame,box):
    x0,y0,x1,y1=box
    template=np.asarray(reference.convert('L').crop(box))
    window=np.asarray(frame.convert('L').crop((max(0,x0-SHIFT_PAD),max(0,y0-SHIFT_PAD),min(1080,x1+SHIFT_PAD),min(1920,y1+SHIFT_PAD))))
    if template.std()<2 or window.shape[0]<template.shape[0] or window.shape[1]<template.shape[1]:return 0.
    result=cv2.matchTemplate(window,template,cv2.TM_CCOEFF_NORMED)
    _,score,_,(x,y)=cv2.minMaxLoc(result)
    patch=window[y:y+template.shape[0],x:x+template.shape[1]]
    # The correlation ignores brightness, so also refuse a dimmed screen (a dialog or overlay on top).
    if abs(float(patch.mean())-float(template.mean()))>.25*max(1.,float(template.mean())):return 0.
    return float(score)

def _box_matches(ref,frame,box):
    a=np.asarray(ref.convert('RGB').crop(box),dtype=np.float32)
    b=np.asarray(frame.convert('RGB').crop(box),dtype=np.float32)
    if 1-float(np.sqrt(np.mean((a-b)**2)))/255>=CONTROL_EXACT_MIN:return True
    return _shifted_score(ref,frame,box)>=CONTROL_SHIFT_MIN

def _battle_tab_matches(frame):
    """True when the reviewed Battle tab icon matches unobstructed at full brightness/contrast."""
    if frame.size!=(1080,1920):return False
    ref_path=ASSETS/'battle-tab.png'
    if not ref_path.is_file():return False
    with open_image(ref_path) as battle_ref:
        x0,y0,x1,y1=BATTLE_TAB_BOX
        ref_rgb=np.asarray(battle_ref.convert('RGB').crop(BATTLE_TAB_BOX))
        ref_gray=np.asarray(battle_ref.convert('L').crop(BATTLE_TAB_BOX))
        wx0,wy0=max(0,x0-SHIFT_PAD),max(0,y0-SHIFT_PAD)
        wx1,wy1=min(1080,x1+SHIFT_PAD),min(1920,y1+SHIFT_PAD)
        win_gray=np.asarray(frame.convert('L').crop((wx0,wy0,wx1,wy1)))
        win_rgb=np.asarray(frame.convert('RGB').crop((wx0,wy0,wx1,wy1)))
    if ref_gray.std()<2 or win_gray.shape[0]<ref_gray.shape[0] or win_gray.shape[1]<ref_gray.shape[1]:
        return False
    _,score,_,(mx,my)=cv2.minMaxLoc(cv2.matchTemplate(win_gray,ref_gray,cv2.TM_CCOEFF_NORMED))
    if float(score)<CONTROL_SHIFT_MIN:
        return False
    h,w=ref_gray.shape
    patch_gray=win_gray[my:my+h,mx:mx+w]
    patch_rgb=win_rgb[my:my+h,mx:mx+w]
    # Strict brightness + dual bright/dark contrast guard rejects even light (~80%) dimmed overlays or white wash.
    if abs(float(patch_gray.mean())-float(ref_gray.mean()))>.10*max(1.,float(ref_gray.mean())):
        return False
    bright_mask=ref_rgb.min(axis=2)>=210
    dark_mask=ref_rgb.max(axis=2)<=75
    if bright_mask.sum()<=100 or dark_mask.sum()<=100:
        return False
    bright_ok=float((patch_rgb.min(axis=2)[bright_mask]>=200).mean())>=.75
    dark_ok=float((patch_rgb.max(axis=2)[dark_mask]<=85).mean())>=.75
    return bright_ok and dark_ok

def battle_tab_visible(path):
    with open_image(path) as frame:
        return _battle_tab_matches(frame)

def _slot_has_social_shield(rgb_arr,box):
    x0,y0,x1,y1=box
    patch=rgb_arr[y0:y1,x0:x1]
    r=patch[:,:,0].astype(np.float32)
    g=patch[:,:,1].astype(np.float32)
    b=patch[:,:,2].astype(np.float32)
    blue_shield=float(((b>=180)&(b-r>=60)&(g>=110)).mean())
    gold_rim=float(((r>=200)&(g>=150)&(b<=90)).mean())
    return blue_shield>=.06 and gold_rim>=.015

def detect_social_tab_point(path):
    """Locate the Social/Clan tab from a verified lobby capture (Tab 4 on 5-tab bar, Tab 5 fallback)."""
    if not isinstance(path,(str,Path)):
        return SOCIAL_TAB_POINT
    p=Path(path)
    if not p.is_file():
        return SOCIAL_TAB_POINT
    try:
        with open_image(p) as frame:
            if frame.size!=(1080,1920):
                return SOCIAL_TAB_POINT
            rgb=np.asarray(frame.convert('RGB'))
    except OSError:
        return SOCIAL_TAB_POINT
    if _slot_has_social_shield(rgb,SOCIAL_TAB4_BOX):
        return SOCIAL_TAB_POINT
    if _slot_has_social_shield(rgb,SOCIAL_TAB5_BOX):
        return SOCIAL_TAB_ALT_POINT
    return SOCIAL_TAB_POINT

def clan_chat_has_ok(path):
    with open_image(ASSETS/'clan-chat.png') as ref,open_image(path) as frame:
        if frame.size!=(1080,1920):return False
        return _box_matches(ref,frame,CLAN_CHAT_OK_BOX)

# The clan chat's own controls besides OK: Clan War shield, Friendly Battle, Request Cards.
CLAN_CHAT_OTHER_BOXES=((935,65,1045,175),(320,1570,565,1675),(105,1585,265,1668))

def clan_chat_partly_matches(path):
    """OK button plus at least one other clan chat control. Holds when the Clan War shield changes with the war
    state or a badge or cooldown covers a button, but never for an OK button alone on an unrelated dialog."""
    with open_image(ASSETS/'clan-chat.png') as ref,open_image(path) as frame:
        if frame.size!=(1080,1920):return False
        if not _box_matches(ref,frame,CLAN_CHAT_OK_BOX):return False
        return any(_box_matches(ref,frame,box) for box in CLAN_CHAT_OTHER_BOXES)

def controls_match(scene,path):
    with open_image(ASSETS/(scene+'.png')) as ref,open_image(path) as frame:
        if frame.size!=(1080,1920):return False
        if scene=='clan-chat':
            if not all(_box_matches(ref,frame,box) for box in CLAN_CHAT_REQUIRED_BOXES):return False
            return _box_matches(ref,frame,CLAN_CHAT_OK_BOX) or _battle_tab_matches(frame)
        for box in BOXES[scene]:
            if not _box_matches(ref,frame,box):return False
    return True

def profile_stats_visible(path):
    with open_image(ASSETS/'profile-stats.png') as ref,open_image(path) as frame:
        if frame.size!=(1080,1920):return False
        lane=np.asarray(frame.convert('RGB'))[275:1720]
        positions=[]
        for box in ((375,688,730,755),(420,1230,660,1298)):
            template=np.asarray(ref.convert('RGB').crop(box))
            _,confidence,_,point=cv2.minMaxLoc(cv2.matchTemplate(lane,template,cv2.TM_CCOEFF_NORMED))
            if confidence<.98:return False
            positions.append(point[1])
    return positions[0]<positions[1]

CLAN_BOX=(180,990,900,1140)    # the clan banner on the profile page

def profile_shows_no_clan(path,ocr):
    """True only when the profile's clan banner reads 'No Clan / Join a Clan for rewards'.
    The clan chat is not there for such an account, so the clan visit is never attempted."""
    import re
    try:
        with open_image(path) as frame:
            if frame.size!=(1080,1920):return False
            found,_=ocr(np.asarray(frame.convert('RGB').crop(CLAN_BOX)),use_cls=False)
    except Exception:return False
    text=re.sub(r'[^a-z]','',''.join(t for _,t,score in (found or []) if float(score)>=.6).lower())
    if 'join' in text and ('reward' in text or 'fun' in text):return True
    # Spanish, French, German, Portuguese: "Sin clan", "Pas de clan", "Kein Clan", "Sem clã" (accents folded).
    folded=gs.letters(''.join(str(t) for _,t,score in (found or []) if float(score)>=.6))
    return any(phrase in folded for phrase in gs.NO_CLAN_PROFILE)

SOCIAL_CLAN_BOX = (100, 230, 980, 480)    # the clan banner at the top of the Social tab


def social_shows_no_clan(path, ocr):
    """True only when the Social tab's banner reads 'Create or join a Clan!'. Such an account has no
    clan chat, so the visit ends quietly instead of looking for one."""
    import re
    try:
        with open_image(path) as frame:
            if frame.size != (1080, 1920):
                return False
            found, _ = ocr(np.asarray(frame.convert('RGB').crop(SOCIAL_CLAN_BOX)), use_cls=False)
    except Exception:
        return False
    text = re.sub(r'[^a-z]', '', ''.join(t for _, t, score in (found or []) if float(score) >= .6).lower())
    if 'createorjoin' in text or 'joinaclan' in text or 'createanewclan' in text:
        return True
    # Spanish, French, German, Portuguese banners (accents folded).
    folded = gs.letters(''.join(str(t) for _, t, score in (found or []) if float(score) >= .6))
    return any(phrase in folded for phrase in gs.NO_CLAN_SOCIAL)


# Full-screen event / news / promo pop-ups (ticket support-usrnity-179, 2026-12-05: a "Wreck The Halls" card covered the
# lobby and autoplay stopped). A pop-up is recognised only POSITIVELY: a red square close button with a white X on it at
# the top right of a gold-framed card (two long vertical gold frame edges below it). The only control ever tapped is that
# close X. Never the card's own button (Watch Now, Buy, Claim, Join, Battle ...), never an offer, never a blind tap.
POPUP_SEARCH_BOX=(700,120,1080,720)
POPUP_BUTTON_MIN=44          # the close button's side in the 1080x1920 frame (about 66 on a MuMu capture)
POPUP_BUTTON_MAX=110
POPUP_FRAME_COVERAGE=.5      # a frame edge is gold along this share of the rows below the button
POPUP_FRAME_GAP=400          # the two frame edges are at least this far apart
POPUP_TITLE_WORDS=('watchnow','buy','claim','join','ok','continue','play','open','collect','get','battle','shop','view',
                   'learnmore','playnow','tapto')


def _red_button_mask(rgb):
    r=rgb[...,0].astype(np.int16);g=rgb[...,1].astype(np.int16);b=rgb[...,2].astype(np.int16)
    return (r>=150)&(r-g>=80)&(r-b>=60)


def _gold_mask(rgb):
    r=rgb[...,0].astype(np.int16);g=rgb[...,1].astype(np.int16);b=rgb[...,2].astype(np.int16)
    return (r>=150)&(g>=95)&(b<=110)&(r-b>=70)&(g-b>=30)&(r>=g)


def _white_cross(rgb,x0,y0,w,h):
    """True when the button shows a white X: white on both diagonals, none at the middle of its four sides."""
    patch=rgb[y0:y0+h,x0:x0+w]
    if patch.shape[0]<8 or patch.shape[1]<8:return False
    white=patch.min(axis=2)>=185
    inner=white[h//6:h-h//6,w//6:w-w//6]
    if inner.size==0 or not .06<=float(inner.mean())<=.45:return False
    radius=max(2,w//20)
    def near(fx,fy):
        px=int(round(fx*(w-1)));py=int(round(fy*(h-1)))
        return bool(white[max(0,py-radius):py+radius+1,max(0,px-radius):px+radius+1].any())
    ts=[.22+.56*i/8 for i in range(9)]
    hits=sum(near(t,t) for t in ts)+sum(near(1-t,t) for t in ts)
    if hits<14:return False
    return sum(near(fx,fy) for fx,fy in ((.5,.12),(.5,.88),(.12,.5),(.88,.5)))<=1


def _frame_columns(gold,x0,x1,y0,y1):
    """Columns x0..x1 whose gold covers enough of rows y0..y1: the strongest one's x, or None."""
    rows=gold[y0:y1,x0:x1]
    if rows.shape[0]<200 or rows.shape[1]==0:return None
    coverage=rows.mean(axis=0)
    best=int(coverage.argmax())
    return x0+best if float(coverage[best])>=POPUP_FRAME_COVERAGE else None


def _gold_frame_below(rgb,cx,cy):
    """Two long vertical gold edges (the card's frame) below the close button: one near it, one far to its left."""
    y0=min(1900,cy+150);y1=min(1920,cy+1150)
    if y1-y0<400:return False
    gold=_gold_mask(rgb[y0:y1])
    right=_frame_columns(gold,max(0,cx-130),min(1080,cx+80),0,gold.shape[0])
    if right is None:return False
    left=_frame_columns(gold,0,max(0,right-POPUP_FRAME_GAP),0,gold.shape[0])
    return left is not None


def event_popup_target(path):
    """Where the close X of a full-screen event, news or promo pop-up is, as (x, y, side) in the 1080x1920 frame, or None.
    Needs ALL of: a square red button of the right size in the top-right search box, a white X on it, and the card's
    gold frame below it. Any doubt gives None (nothing is tapped). Sends no input."""
    try:
        if isinstance(path,Image.Image):
            frame=path.convert('RGB')
        else:
            with open_image(path) as image:
                frame=image.convert('RGB')
        if frame.size!=(1080,1920):return None
        rgb=np.asarray(frame)
        x0,y0,x1,y1=POPUP_SEARCH_BOX
        mask=_red_button_mask(rgb[y0:y1,x0:x1]).astype(np.uint8)
        mask=cv2.morphologyEx(mask,cv2.MORPH_CLOSE,np.ones((3,3),np.uint8))
        count,_,stats,_=cv2.connectedComponentsWithStats(mask,connectivity=8)
        found=[]
        for index in range(1,count):
            bx,by,w,h,area=(int(v) for v in stats[index])
            if not (POPUP_BUTTON_MIN<=w<=POPUP_BUTTON_MAX and POPUP_BUTTON_MIN<=h<=POPUP_BUTTON_MAX):continue
            if not .75<=w/h<=1.33 or not .40<=area/(w*h)<=.95:continue
            gx,gy=x0+bx,y0+by
            if not _white_cross(rgb,gx,gy,w,h):continue
            cx,cy=gx+w//2,gy+h//2
            if _gold_frame_below(rgb,cx,cy):found.append((area,cx,cy,max(w,h)))
        if not found:return None
        _,cx,cy,side=max(found)
        return (cx,cy,side)
    except Exception:
        return None


def popup_title(path,target,ocr):
    """The pop-up's title for the log (the largest line of text on the card that is not a button word), cut to 40
    characters; None when it cannot be read. Never decides anything and never taps."""
    import re
    try:
        with open_image(path) as frame:
            if frame.size!=(1080,1920):return None
            top=min(1700,target[1]+60)
            found,_=ocr(np.asarray(frame.convert('RGB').crop((0,top,1080,min(1920,top+1300)))),use_cls=False)
    except Exception:
        return None
    best=None
    for box,text,score in (found or []):
        try:
            if float(score)<.6:continue
            clean=re.sub(r'[^A-Za-z0-9 !?\'-]','',str(text)).strip()
            plain=gs.letters(text)
            if len(plain)<3 or not clean or any(plain==word for word in POPUP_TITLE_WORDS+gs.POPUP_BUTTON_WORDS):continue
            height=max(float(pt[1]) for pt in box)-min(float(pt[1]) for pt in box)
        except Exception:
            continue
        if best is None or height>best[0]:best=(height,clean[:40])
    return best[1] if best else None


PLAY_AGAIN_PROB=.98
PLAY_AGAIN_MAX_CHAIN=15

def repeat_allowed(request):
    # These reviewed result layouts offer Play Again without spending an entry
    # fee. Rated stop limits require a fresh lobby reading after EVERY match.
    return bool(request.play_again and request.mode in ('ranked','seasonal')
                and not request.uses_medals and not request.uses_trophies)

class BetweenMatches:
    def __init__(self,rng=None):
        self.rng=rng or random.Random();self.last_visit=-3;self.chain=0;self.no_clan=False;self.visits_disabled=False

    def choose(self,request,games):
        if request.mode=='friendly':return 'lobby'
        if request.lobby_visits and not self.visits_disabled and games-self.last_visit>=3:
            roll=self.rng.random()
            if roll<.30:
                self.last_visit=games;self.chain=0
                return 'profile' if roll<.15 or self.no_clan else 'clan'
        if repeat_allowed(request) and self.chain<PLAY_AGAIN_MAX_CHAIN and self.rng.random()<PLAY_AGAIN_PROB:
            self.chain+=1;return 'again'
        self.chain=0;return 'lobby'

class VisitUnrecoveredError(ValueError):
    """The last-resort stop: the visit could not get back to the Battle lobby. str() is the customer message (it is
    translated by its exact text); the attempts and the stuck screen ride along for the logs only."""
    def __init__(self,message,attempts=0,screen=None,trail=()):
        super().__init__(message)
        self.attempts=attempts;self.screen=screen;self.trail=list(trail)

class MenuVisitError(ValueError):
    """Recoverable menu-verification mismatch during an optional Profile or Clan Chat visit."""
    def __init__(self,message,scene=None):
        super().__init__(message)
        self.scene=scene

class _MenuVerifyError(MenuVisitError):
    def __init__(self,scene,message):
        super().__init__(message,scene=scene)

class MenuVisits:
    def __init__(self,nav,reason,event,rng=None):
        if not all((ASSETS/(name+'.png')).is_file() for name in (*BOXES,'profile-stats')):
            raise ValueError('Between-match menu references are missing. Reinstall RoyaleMind before enabling visits.')
        self.nav,self.reason,self.event=nav,reason,event
        self.rng=rng or random.Random();self.no_clan=False;self.aborted=False;self.ocr=None
        self._ok_recovery_used=False
        self._ladder_rungs=0;self._ladder_ok_taps=0;self._ladder_trail=[];self._ladder_error=None
        self.return_assisted=False    # the return needed the ladder (the lobby came back, so visits may go on)
        self.kind=None

    def check(self):
        stop=self.reason()
        if stop:raise ValueError(stop)
        self.nav.guard()

    def pause(self,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            self.check();time.sleep(min(.1,max(0,end-time.monotonic())))
        self.check()

    def verify(self,scene):
        previous=False;end=time.monotonic()+8
        while time.monotonic()<end:
            self.check();p=self.nav.capture('browse-'+scene)
            matched=controls_match(scene,p)
            if previous and matched:return p
            previous=matched;self.pause(.25)
        raise MenuVisitError('Could not verify '+scene+' menu. No further menu input or match will start.',scene=scene)

    def _battle_tab_settled(self,prefix='browse-recover',first_frame=None):
        """Require two settled frames separated by 0.25s showing an unobstructed bottom nav bar."""
        for attempt in range(2):
            if attempt==0 and first_frame is not None:
                p=first_frame
            else:
                self.check()
                p=self.nav.capture(f'{prefix}-{attempt}')
            if not isinstance(p,(str,Path)) or not Path(p).is_file():
                return False
            try:
                if not battle_tab_visible(p):
                    return False
            except OSError:
                return False
            if attempt==0:
                self.pause(.25)
        return True

    def _tap_battle_tab(self):
        """Tap the Battle tab and send at most one retry if that tap did not register.
        A click can be swallowed (an unfocused MuMu window on Windows mouse control, or a busy game), and the
        lobby wait would then run out on the Social tab and stop the session. Retry only when the lobby is
        not showing and two settled frames still show the unobstructed Battle tab in the bottom bar."""
        self.check();self.nav.tap(*BATTLE_TAB_POINT)
        self.pause(BATTLE_TAB_RETRY_WAIT)
        if self.nav._still_in_lobby('browse-battle-tab-check'):return
        if not self._battle_tab_settled('browse-battle-tab-retry'):return
        self.check();self.nav.tap(*BATTLE_TAB_POINT)
        self.event('battle_tab_retry')

    def _clan_chat_ok_settled(self,prefix,first_frame=None):
        """Two settled frames, 0.25s apart, showing the clan chat's OK button unobstructed at the bottom plus at
        least one other clan chat control (clan_chat_partly_matches), so it still holds when the Clan War shield
        or a badge differs from the reference (the full clan chat check fails on those)."""
        for attempt in range(2):
            if attempt==0 and first_frame is not None:
                p=first_frame
            else:
                self.check()
                p=self.nav.capture(f'{prefix}-{attempt}')
            if not isinstance(p,(str,Path)) or not Path(p).is_file():
                return False
            try:
                if not clan_chat_partly_matches(p):
                    return False
            except OSError:
                return False
            if attempt==0:
                self.pause(.25)
        return True

    def _leave_clan_chat_by_ok(self,prefix,first_frame=None):
        """Close a clan chat whose OK button is showing, then tap the Battle tab.
        Taps only the reviewed OK control, and only after two settled frames show it; at most one retry, again
        only while two settled frames still show OK. Returns True once the Battle tab has been tapped."""
        if self._ok_recovery_used or not self._clan_chat_ok_settled(prefix,first_frame=first_frame):
            return False
        self._ok_recovery_used=True    # one OK tap plus one retry per visit, even across both recoveries
        self.check();self.nav.tap(*CLAN_CHAT_OK_POINT)
        self.event('clan_chat_ok_recovery')
        self.pause(BATTLE_TAB_RETRY_WAIT)
        if not self._battle_tab_settled(prefix+'-after'):
            if not self._clan_chat_ok_settled(prefix+'-retry'):
                return False
            self.check();self.nav.tap(*CLAN_CHAT_OK_POINT)
            self.event('clan_chat_ok_retry')
            self.pause(BATTLE_TAB_RETRY_WAIT)
            if not self._battle_tab_settled(prefix+'-after-retry'):
                return False
        self._tap_battle_tab()
        return True

    def _close_profile(self):
        """Tap the profile's close button and send at most one retry if that tap did not register: only when
        the lobby is not showing and two settled frames still show the verified profile screen."""
        self.check();self.nav.tap(*PROFILE_CLOSE_POINT)
        self.pause(BATTLE_TAB_RETRY_WAIT)
        if self.nav._still_in_lobby('browse-profile-close-check'):return
        for attempt in range(2):
            self.check()
            if not controls_match('profile',self.nav.capture(f'browse-profile-close-retry-{attempt}')):return
            if attempt==0:self.pause(.25)
        self.check();self.nav.tap(*PROFILE_CLOSE_POINT)
        self.event('profile_close_retry')

    def _recover_to_lobby(self,reason_label):
        """Return safely to the Battle lobby if an optional tab visit failed while two settled frames show an unobstructed bottom nav bar."""
        if self._battle_tab_settled('browse-recover'):
            self._tap_battle_tab()
        elif not self._leave_clan_chat_by_ok('browse-recover-ok'):
            # Unknown screen: send nothing here; the session's recover_to_lobby() decides what happens next.
            return False
        self._wait_for_lobby_after_visit(True,'visit-recovery')
        self.check()
        self.aborted=True
        self.event('lobby_visit_aborted',visit='clan',reason=reason_label,recovered=True)
        return True

    def reader(self):
        if self.ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            self.ocr=RapidOCR(intra_op_num_threads=1,inter_op_num_threads=1,use_cls=False)
        return self.ocr

    def note_clan(self,path):
        try:self.no_clan=profile_shows_no_clan(path,self.reader())
        except Exception:self.no_clan=False
        self.event('profile_clan_checked',no_clan=self.no_clan)

    def social_has_no_clan(self):
        """Look at the Social tab once it has opened. True (and remembered) for an account without a clan."""
        self.pause(.8);p=self.nav.capture('browse-social-clan')
        try:found=social_shows_no_clan(p,self.reader())
        except Exception:found=False
        if found:self.no_clan=True
        self.event('social_clan_checked',no_clan=found)
        return found

    def _rand_profile_swipe(self,direction='down'):
        sx=self.rng.randint(360,760)
        ex=max(240,min(860,sx+self.rng.randint(-65,65)))
        if direction=='down':
            sy=self.rng.randint(1360,1600);ey=self.rng.randint(480,820)
        else:
            sy=self.rng.randint(620,880);ey=self.rng.randint(1120,1460)
        dur=self.rng.randint(380,760)
        return str(sx),str(sy),str(ex),str(ey),str(dur)

    def _rand_clan_swipe(self,direction='up'):
        # Read-only mid-chat scroll well away from bottom donate/chat input controls.
        sx=self.rng.randint(340,740)
        ex=max(260,min(820,sx+self.rng.randint(-55,55)))
        if direction=='up':
            sy=self.rng.randint(680,960);ey=min(1420,sy+self.rng.randint(240,480))
        else:
            sy=self.rng.randint(1120,1380);ey=max(560,sy-self.rng.randint(240,480))
        dur=self.rng.randint(360,720)
        return str(sx),str(sy),str(ex),str(ey),str(dur)

    def run(self,kind):
        if kind not in ('profile','clan'):raise ValueError('Unsupported menu visit')
        self.kind=kind
        self.check();lobby_frame=self.nav.lobby('browse-before',recover_road=True);self.check()
        self.event('lobby_visit_started',visit=kind)
        if kind=='profile':
            self.nav.tap('300','250');p=self.verify('profile')
            self.note_clan(p)    # before scrolling, while the clan banner is on screen
            self.pause(self.rng.uniform(.35,1.25))
            found=profile_stats_visible(p)
            for _ in range(4):
                if found:break
                self.check()
                self.nav.swipe(*self._rand_profile_swipe('down'))
                self.pause(self.rng.uniform(.45,1.35));p=self.verify('profile');found=profile_stats_visible(p)
            if found:
                self.pause(self.rng.uniform(.85,3.20))
                if self.rng.random()<.35:
                    self.check()
                    self.nav.swipe(*self._rand_profile_swipe('up'))
                    self.pause(self.rng.uniform(.40,1.20))
            self.event('profile_stats_viewed',visible=found)
            self.verify('profile');self._close_profile()
        else:
            social_point=detect_social_tab_point(lobby_frame)
            self.nav.tap(*social_point)
            if self.social_has_no_clan():
                self._tap_battle_tab()    # nothing to read here: back to the Battle tab
                self._wait_for_lobby_after_visit(True,'no-clan-return');self.check()
                self.event('lobby_visit_completed',visit=kind,clan=False)
                return
            try:
                self.verify('social');self.check()
                opened_at=time.monotonic()
                self.nav.tap('840','350');self.verify('clan-chat')
                dwell=self.rng.uniform(4.0,12.0);self.event('clan_chat_viewed',seconds=dwell,read_only=True)
                scrolls=self.rng.choice((0,1,1,2))
                if scrolls:
                    self.pause(min(self.rng.uniform(1.0,2.8),max(0.,dwell-(time.monotonic()-opened_at))))
                    for idx in range(scrolls):
                        rem=dwell-(time.monotonic()-opened_at)
                        if rem<=1.0:break
                        self.check()
                        direction='up' if idx==0 else self.rng.choice(('up','down'))
                        self.nav.swipe(*self._rand_clan_swipe(direction))
                        self.pause(min(self.rng.uniform(1.0,3.2),max(0.,dwell-(time.monotonic()-opened_at))))
                self.pause(max(0,dwell-(time.monotonic()-opened_at)))
                p=self.nav.capture('browse-clan-chat-return')
                if not controls_match('clan-chat',p):
                    raise MenuVisitError('Clan chat changed while open. No further menu input will be sent.',scene='clan-chat')
                self.check()
                if clan_chat_has_ok(p):
                    self.nav.tap('540','1845')
                    self.verify('social');self.check()
                    self.pause(self.rng.uniform(.25,.95))
            except MenuVisitError as err:
                if self._recover_to_lobby(err.scene or 'social'):
                    return
                raise
            self._tap_battle_tab()
        self._wait_for_lobby_after_visit(True,'profile-close' if kind=='profile' else 'clan-return');self.check()
        self.event('lobby_visit_completed',visit=kind)

    def recover_to_lobby(self):
        """Safely return to the verified lobby after a visit could not verify a menu screen.
        Only taps reviewed close/navigation controls; never sends blind taps and always honors stop/guard."""
        self.check()
        if self.nav._still_in_lobby('browse-recover-check'):
            return True
        self.check()
        p=self.nav.capture('browse-recover')
        tapped=False
        if controls_match('profile',p):
            self._close_profile();tapped=True
        elif self._battle_tab_settled('browse-recover',first_frame=p):
            self._tap_battle_tab();tapped=True
        elif self._leave_clan_chat_by_ok('browse-recover-ok',first_frame=p):
            # Clan chat with OK and no bottom bar (also when its Clan War shield, a badge or the Friendly
            # Battle row differ from the reference): OK closes it, then the Battle tab.
            tapped=True
        if tapped:
            self.pause(.35)
        self._wait_for_lobby_after_visit(tapped,'session-recovery')
        self.check()
        return True

    def _profile_settled(self,prefix,first_frame):
        """Two settled frames, 0.25s apart, that both pass the full profile check (close button included)."""
        for attempt in range(2):
            p=first_frame if attempt==0 else None
            if p is None:
                self.check();p=self.nav.capture(f'{prefix}-{attempt}')
            if not isinstance(p,(str,Path)) or not Path(p).is_file():return False
            try:
                if not controls_match('profile',p):return False
            except OSError:
                return False
            if attempt==0:self.pause(.25)
        return True

    def _screen_flags(self,p):
        """Which reviewed screens frame p shows, plus two brightness numbers for the log. Sends no input."""
        flags={}
        try:
            flags['profile']=bool(controls_match('profile',p))
            flags['clan_chat']=bool(clan_chat_partly_matches(p))
            flags['social']=bool(controls_match('social',p))
            flags['tab_bar']=bool(battle_tab_visible(p))
            with open_image(p) as frame:
                gray=np.asarray(frame.convert('L'))
            flags['bright']=int(gray.mean())
            flags['bar']=int(gray[1750:].mean()) if gray.shape[0]>=1920 else None
        except (OSError,ValueError):
            pass
        return flags

    @staticmethod
    def _screen_name(flags):
        for name,key in (('profile','profile'),('clan-chat','clan_chat'),('social','social'),('tab-bar','tab_bar')):
            if flags.get(key):return name
        return 'unknown'

    def _settled_screen(self,prefix):
        """Name the screen after two settled frames 0.25s apart that agree (profile, clan-chat, social or tab-bar);
        'unknown' for anything else, a screen still changing or a missing frame. Returns (name, flags)."""
        names=[];flags={}
        for attempt in range(2):
            self.check()
            try:p=self.nav.capture(f'{prefix}-{attempt}')
            except (OSError,RuntimeError):return 'unknown',flags    # no frame, no tap (a stop or lost window still raises)
            if not isinstance(p,(str,Path)) or not Path(p).is_file():return 'unknown',flags
            flags=self._screen_flags(p);names.append(self._screen_name(flags))
            if names[-1]=='unknown':return 'unknown',flags
            if attempt==0:self.pause(.25)
        return (names[0] if names[0]==names[1] else 'unknown'),flags

    def _return_ladder(self):
        """Climb the bounded ladder of reviewed recovery taps once the lobby wait ran out. Each rung looks at the
        screen and acts only on a recognised one (see RETURN_LADDER_RUNGS); an unknown or changing screen gets no
        tap, only a short wait and another look. Waits for the lobby after each tap. Returns True once the lobby
        is back. Otherwise False, with what it saw and tapped in self._ladder_trail."""
        end=time.monotonic()+RETURN_LADDER_SECONDS
        while self._ladder_rungs<RETURN_LADDER_RUNGS and time.monotonic()<end:
            self._ladder_rungs+=1
            rung=self._ladder_rungs
            screen,flags=self._settled_screen(f'browse-ladder-{rung}')
            control=None;point=None
            if screen=='profile':control='profile_close';point=PROFILE_CLOSE_POINT
            elif screen=='clan-chat' and self._ladder_ok_taps<RETURN_LADDER_OK_TAPS:
                control='clan_chat_ok';point=CLAN_CHAT_OK_POINT;self._ladder_ok_taps+=1
            elif screen in ('social','tab-bar'):control='battle_tab';point=BATTLE_TAB_POINT
            step=dict(rung=rung,screen=screen,control=control)
            self._ladder_trail.append(step)
            self.event('visit_return_attempt',visit=self.kind,bright=flags.get('bright'),bar=flags.get('bar'),**step)
            if control is None:
                self.pause(RETURN_UNKNOWN_PAUSE)    # nothing to tap safely: let the game settle, then look again
                continue
            self.check();self.nav.tap(*point)
            if control=='clan_chat_ok':
                # OK only closes the chat (back to Social): the lobby cannot be there yet, so do not wait it out.
                # The next rung looks again and taps the Battle tab on the Social screen.
                self.pause(BATTLE_TAB_RETRY_WAIT);continue
            self.pause(.35)
            try:
                self.nav.wait_for_lobby();return True
            except ValueError as err:
                if not self._lobby_timed_out(err):raise
                self._ladder_error=err
        return False

    def _lobby_timed_out(self,err):
        """True for the plain lobby timeout (not a stop request, a Lucky Chest or any other reason)."""
        if self.reason() or self.nav.stop():return False
        return str(err).startswith(LOBBY_TIMEOUT_PREFIX)

    def _wait_for_lobby_after_visit(self,tapped,step='return'):
        """Wait for the lobby after a visit or its recovery. If it never comes, climb the bounded return ladder (see
        _return_ladder) and, only when that fails too, stop with a reason that says LarryZero opened the screen,
        instead of the generic lobby timeout. The stop carries its attempts and the stuck screen in the log."""
        try:
            self.nav.wait_for_lobby();return
        except ValueError as err:
            if not self._lobby_timed_out(err):raise
            failure=err
        self._ladder_error=None
        if self._return_ladder():
            self.return_assisted=True    # back in the lobby, but the return needed help
            last=self._ladder_trail[-1]
            self.event('visit_return_retry_recovered',step=step,control=last['control'],attempts=self._ladder_rungs)
            return
        if self._ladder_error is not None:failure=self._ladder_error
        self.aborted=True
        last=self._ladder_trail[-1] if self._ladder_trail else {}
        tapped_controls=[t['control'] for t in self._ladder_trail if t['control']]
        self.event('lobby_visit_unrecovered',tapped=tapped,step=step,visit=self.kind,
                   final_retry=tapped_controls[-1] if tapped_controls else None,
                   attempts=self._ladder_rungs,screen=last.get('screen'),trail=list(self._ladder_trail))
        raise VisitUnrecoveredError(VISIT_UNRECOVERED_MESSAGES.get(self.kind,VISIT_UNRECOVERED_MESSAGE),
                                    attempts=self._ladder_rungs,screen=last.get('screen'),
                                    trail=self._ladder_trail) from failure
