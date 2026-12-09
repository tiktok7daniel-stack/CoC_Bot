"""Challenge counters, reward collection at a run's end, and explicit-permission re-entry; uncertain gestures are never retried."""
import json
from pathlib import Path
import re
import time
import numpy as np
from PIL import Image,ImageOps
from .device import PACKAGE
from .install_config import ROOT
from . import game_strings as gs
FEES={'classic_challenge':10,'grand_challenge':100}

def _zero_overlap(actual,reference,pad=10):
    height,width=actual.shape;padded=np.pad(actual,pad);best=0.
    for dy in range(2*pad+1):
        for dx in range(2*pad+1):
            shifted=padded[dy:dy+height,dx:dx+width];union=int((shifted|reference).sum())
            if union>40:best=max(best,float((shifted&reference).sum())/union)
    return best

def numeric(image,ocr,maximum,zero_reference=None):
    if zero_reference is not None and image.size==zero_reference.size:
        actual=np.asarray(image.convert('RGB')).min(axis=2)>=180
        reference=np.asarray(zero_reference.convert('RGB')).min(axis=2)>=180
        # The stylised "0" reads as the letter "O" in OCR, so it is matched by shape. The
        # Official PC window re-scales the game, so allow a few pixels of shift and accept
        # >=.94 overlap (a real "5" scores about .55, other screens lower still).
        if _zero_overlap(actual,reference)>=.94:return 0
    values=[]
    for scale in (1,2):
        crop=image if scale==1 else image.resize((image.width*2,image.height*2))
        found,_=ocr(np.asarray(crop.convert('RGB')),use_det=False,use_cls=False)
        if not found:raise ValueError('Challenge number is not readable.')
        text,score=found[0];text=re.sub(r'[ ,]','',text)
        if score<.98 or not re.fullmatch(r'\d{1,9}',text) or int(text)>maximum:raise ValueError('Challenge number is uncertain.')
        values.append(int(text))
    if values[0]!=values[1]:raise ValueError('Challenge number readings disagree.')
    return values[0]

def losses(image):
    result=[]
    for left,right in ((397,480),(495,580),(599,683)):
        p=np.asarray(image.crop((left,875,right,951)).convert('RGB')).astype(np.int16)
        fraction=float(((p[:,:,0]>150)&(p[:,:,0]>p[:,:,1]*1.4)&(p[:,:,0]>p[:,:,2]*1.2)).mean())
        if fraction>.035:result.append(True)
        elif fraction<.003:result.append(False)
        else:raise ValueError('Challenge loss marks are uncertain.')
    if result!=sorted(result,reverse=True):raise ValueError('Challenge loss marks are inconsistent.')
    return sum(result)

def wins_numeric(image,ocr,zero_reference=None):
    try:return numeric(image,ocr,12,zero_reference=zero_reference)
    except ValueError:
        # Remove the blue shield background around the pale numeral. A narrow
        # "1" otherwise falls just below confidence at the second OCR scale.
        mask=Image.fromarray(((np.asarray(image.convert('RGB')).min(axis=2)>=180)*255).astype(np.uint8))
        box=mask.getbbox()
        if box is None or min(box[:2])<=0 or box[2]>=image.width or box[3]>=image.height:
            raise ValueError('Challenge win numeral is absent or clipped.')
        numeral=ImageOps.expand(mask.crop(box),border=12,fill=0).convert('RGB')
        # Same confidence, range and independent two-scale agreement checks.
        return numeric(numeral,ocr,12)


# Letters the stylised win numeral can read as once its background is removed (used only beside real digit reads).
LOOKALIKE=str.maketrans({'S':'5','s':'5','O':'0','o':'0','I':'1','l':'1','|':'1','Z':'2','z':'2','B':'8','G':'6'})
TRACK_REGION=(190,1035,900,1110)    # the reward track under the wins badge: one green check per win
BADGE_REGION=(360,560,720,960)      # wins shield + losses boxes inside the challenge wheel
# Empty blue lobby background spots on 1080x1920, clear of the left/right promo icon columns (which can
# stack 3+ offers down to y~1210), the Event box, the reward track, and the Battle bar.
TOOLTIP_DISMISS_POINT=('250','1280')
TOOLTIP_DISMISS_CANDIDATES=(('250','1280'),('830','1280'),('540','1690'))
# The "Wins" label, the wreath tops and the shield's gold top edge above the numeral: the same at every win count.
# Used only to word the stop message when the counters cannot be read (a field report, 2026-12-05: a reward covered the Grand
# Challenge badge at Start and the player saw "Challenge win numeral is absent or clipped"). It never changes a
# count, a retry or a tap.
ANCHOR_BOX=(430,515,650,600)
ANCHOR_SHIFT=40                     # largest offset searched, in pixels, each way
ANCHOR_SCORE=.80                    # challenge screens score .98-.999; every other reviewed screen .27 or less
MODE_NAMES={'grand_challenge':'Grand Challenge','classic_challenge':'Classic Challenge'}
COUNTERS_COVERED=('A reward or pop-up is covering the {mode} screen, so nothing was started. Claim or close it in '
    'Clash Royale, then press Start again. (Challenge counters did not settle.)')
COUNTERS_UNREAD=('Challenge counters did not settle, so nothing was started. In Clash Royale, show the {mode} screen '
    'with the whole Wins badge and the Losses boxes in view, claim any reward and close any pop-up, then press Start '
    'again.')


def badge_offset(image,anchor):
    """(dx,dy) of the wins badge from its reviewed position, or None when the anchor is not found with confidence."""
    import cv2
    if anchor is None or anchor.size!=(ANCHOR_BOX[2]-ANCHOR_BOX[0],ANCHOR_BOX[3]-ANCHOR_BOX[1]):return None
    x0,y0,x1,y1=ANCHOR_BOX;pad=ANCHOR_SHIFT
    window=np.asarray(image.convert('L').crop((x0-pad,y0-pad,x1+pad,y1+pad)))
    template=np.asarray(anchor.convert('L'))
    if float(template.std())<1:return None
    scores=cv2.matchTemplate(window,template,cv2.TM_CCOEFF_NORMED)
    _,best,_,(x,y)=cv2.minMaxLoc(scores)
    if not np.isfinite(best) or best<ANCHOR_SCORE:return None
    # A best match on the edge of the search may lie further out still: not trusted.
    if x in (0,2*pad) or y in (0,2*pad):return None
    return x-pad,y-pad


def badge_covered(image,anchor):
    """True when something covers the wins badge (the white 'Collect now!' tooltip, or the badge's numeral-free top
    not found near its place), False when the badge is in view, None when there is no reference to tell."""
    if reward_tooltip_covering_badge(image):return True
    if anchor is None:return None
    return badge_offset(image,anchor) is None


def reward_tooltip_covering_badge(image):
    """True when Clash Royale's white 'Collect now!' milestone tooltip covers the wins/losses badge."""
    pixels=np.asarray(image.crop(BADGE_REGION).convert('RGB'))
    return float((pixels.min(axis=2)>=230).mean())>=.10


def _is_empty_lobby_blue(image,x,y,half=20):
    """True when the patch around (x, y) is plain Clash Royale blue lobby background, not an offer icon or text."""
    if image.size!=(1080,1920):return False
    patch=np.asarray(image.crop((x-half,y-half,x+half,y+half)).convert('RGB'),dtype=np.int16)
    r,g,b=patch[...,0],patch[...,1],patch[...,2]
    mr,mg,mb=float(r.mean()),float(g.mean()),float(b.mean())
    if not (mb>mg>mr and mb-mr>=20 and mr<70):return False
    if float(patch.std(axis=(0,1)).max())>=35.:return False
    return float(((b>g)&(g>r)&(b-r>=15)&(r<90)).mean())>=.90


def tooltip_dismiss_point(image):
    """Return a verified empty blue background ('x', 'y') to dismiss a challenge reward tooltip, or None if none is clear."""
    for sx,sy in TOOLTIP_DISMISS_CANDIDATES:
        if _is_empty_lobby_blue(image,int(sx),int(sy)):return (sx,sy)
    return None


# The white 'Collect now!' card points at its reward on the track, so it moves along with it: at a run's end it can sit
# left of the badge (a field report, 2026-12-05, 11 wins 3 losses: the card at x 80-405, the Grand Challenge button "Restart 100"
# below), where the badge check above does not see it. It is looked for anywhere above the reward track.
TOOLTIP_AREA=(0,480,1080,1040)
TOOLTIP_MIN_SIZE=(180,220)          # the card is about 325x460 on 1080x1920; text and icons are far smaller
TOOLTIP_MIN_FILL=.30                # white share of its bounding box (the reward picture inside it is not white)
TOOLTIP_MIN_LIGHT=170               # the card is cream (about 216,206,190 on a player's photo after white balance)
TOOLTIP_MAX_TINT=50


def reward_tooltip_box(image):
    """(x0,y0,x1,y1) of the one white reward card above the track, or None when there is none or more than one."""
    import cv2
    x0,y0,_,_=TOOLTIP_AREA
    pixels=np.asarray(image.convert('RGB').crop(TOOLTIP_AREA))
    pixels=pixels.astype(np.int16)
    # Cream white: light and nearly grey (the blue background, green laurels and pale-yellow numerals are coloured).
    mask=((pixels.min(axis=2)>=TOOLTIP_MIN_LIGHT)&(pixels.max(axis=2)-pixels.min(axis=2)<=TOOLTIP_MAX_TINT)).astype(np.uint8)
    count,_,stats,_=cv2.connectedComponentsWithStats(mask,connectivity=8)
    boxes=[]
    for i in range(1,count):
        left,top,width,height,area=(int(v) for v in stats[i])
        if width>=TOOLTIP_MIN_SIZE[0] and height>=TOOLTIP_MIN_SIZE[1] and area>=TOOLTIP_MIN_FILL*width*height:
            boxes.append((x0+left,y0+top,x0+left+width,y0+top+height))
    # The reward picture inside the card has its own white frame: only the outermost shapes count.
    def within(a,b):return a!=b and b[0]<=a[0] and b[1]<=a[1] and a[2]<=b[2] and a[3]<=b[3]
    boxes=[a for a in boxes if not any(within(a,b) for b in boxes)]
    return boxes[0] if len(boxes)==1 else None


# The card's own "Collect now!" header locates it when the colour check above misses it (a dimmer or differently lit
# window: the 0.5.225-0.5.227 run-end stops "Challenge rewards or entry could not be verified", where the word was read
# but no card was found, so nothing was pressed while the word kept the fee blocked). The card is drawn around its
# header: on the reviewed player frame the header sits at (248,626) in the card (67,545,410,1040).
CARD_HEADER=re.compile(r'collect ?now!?|'+gs.CARD_HEADER_PATTERN)
CARD_FROM_HEADER=(-171,-81,171,414)   # card box relative to the header's centre
# The header's own background (outside the dark letters) is the light card: cream on a game frame, warm beige
# (about 195,169,136) on a phone photo, 156,135,109 dimmed. The game's background around the card is blue, so light and not bluish.
HEADER_MIN_LIGHT=95                   # every channel of a card pixel
HEADER_MIN_MEAN=125                   # its mean brightness
HEADER_MAX_BLUE=12                    # blue may exceed red by at most this (the blue background exceeds it by 60+)


def reward_card_from_header(image,tokens):
    """(x0,y0,x1,y1) of the reward card found by its one "Collect now!" header above the track, read with WORD_SCORE
    on the light card's own background; None otherwise (no header, two headers, or a header on the blue background)."""
    found=[]
    for box,text,score in tokens or []:
        x,y=_centre(box)
        if float(score)<WORD_SCORE or not CARD_HEADER.fullmatch(_word(text)) or not _inside(x,y,TOOLTIP_AREA):continue
        xs=[q[0] for q in box];ys=[q[1] for q in box]
        area=(int(max(0,min(xs))),int(max(0,min(ys))),int(min(1080,max(xs))),int(min(1920,max(ys))))
        if area[2]-area[0]<8 or area[3]-area[1]<8:continue
        pixels=np.asarray(image.convert('RGB').crop(area)).astype(np.int16).reshape(-1,3)
        light=(pixels.min(axis=1)>=HEADER_MIN_LIGHT)&(pixels.mean(axis=1)>=HEADER_MIN_MEAN)&(pixels[:,2]-pixels[:,0]<=HEADER_MAX_BLUE)
        # The letters are dark; most of the box around them must be the light card.
        if int(light.sum())<.35*len(pixels):continue
        found.append((round(x+CARD_FROM_HEADER[0]),round(y+CARD_FROM_HEADER[1]),
                      round(x+CARD_FROM_HEADER[2]),round(y+CARD_FROM_HEADER[3])))
    return found[0] if len(found)==1 else None

def win_checks(image):
    """Number of green check marks on the reward track, an independent count of the wins."""
    import cv2
    pixels=np.asarray(image.convert('RGB').crop(TRACK_REGION)).astype(np.int16)
    red,green,blue=pixels[...,0],pixels[...,1],pixels[...,2]
    mask=((green>170)&(red<130)&(blue<130)&(green-red>70)).astype(np.uint8)
    count,_,stats,_=cv2.connectedComponentsWithStats(mask)
    return sum(1 for i in range(1,count) if stats[i,cv2.CC_STAT_AREA]>=40)

def wins_cross_checked(image,ocr,uncertain,zero_reference=None):
    """The win numeral is a stylised font that OCR often reads correctly but at low confidence
    (a "5" on the PC window scores about .44, against the .98 normally required). Accept such a
    reading only when it agrees with the number of green checks on the reward track, so the two
    independent readings must match. For 0 wins on scaled Official PC windows (where bilinear
    scaling softens the stylised "0" just below .94 overlap and OCR reads it as "O"), require
    three agreeing signals: 0 green checks on the track, >=.85 shape overlap with zero_reference,
    and >=2 OCR reads all matching "0"/"O". Otherwise the original uncertainty stands."""
    checks=win_checks(image)
    # Eleven small slots fit on the track; the twelfth win is the big reward icon and ends the run.
    if not 0<=checks<=11:raise uncertain
    crop=image.crop((465,602,615,720));texts=[]
    if checks==0:
        if zero_reference is None or crop.size!=zero_reference.size:raise uncertain
        actual=np.asarray(crop.convert('RGB')).min(axis=2)>=180
        reference=np.asarray(zero_reference.convert('RGB')).min(axis=2)>=180
        if _zero_overlap(actual,reference)<.85:raise uncertain
    mask=Image.fromarray(((np.asarray(crop.convert('RGB')).min(axis=2)>=180)*255).astype(np.uint8))
    box=mask.getbbox();variants=[crop]
    if box is not None and min(box[:2])>0 and box[2]<crop.width and box[3]<crop.height:
        variants.append(ImageOps.expand(mask.crop(box),border=12,fill=0).convert('RGB'))
    for variant in variants:
        for scale in (1,2):
            sample=variant if scale==1 else variant.resize((variant.width*2,variant.height*2))
            found,_=ocr(np.asarray(sample.convert('RGB')),use_det=False,use_cls=False)
            if not found:continue
            text,score=found[0];text=re.sub(r'[ ,]','',text)
            if score>=.30:texts.append(text)
    if checks==0:
        # Stylised "0" commonly reads as "O" in OCR; with 0 track checks + >=.85 zero shape match,
        # require >=2 readings and all of them matching 0/O (rejecting 8/B/6/5/etc.).
        if len(texts)>=2 and all(text=='0' or text.translate(LOOKALIKE)=='0' for text in texts):return 0
        raise uncertain
    # At least two readings must be the digits themselves. The background-removed numeral of the stylised font
    # can read as its look-alike letters ("5" as "S", a field report 2026-11-29, 0.47 vs "5" at 0.74 on the plain crop), so
    # a reading may also be the same number in those letters; a read made only of letters still proves nothing.
    digits=[text for text in texts if text==str(checks)]
    if len(digits)>=2 and all(text==str(checks) or text.translate(LOOKALIKE)==str(checks) for text in texts):return checks
    raise uncertain


# ---- Run end: collect every reward first, then (only with the opt-in setting) pay the one entry fee. ----
# Real 1080x1920 frames (runtime/mode-reference/classic-challenge-entry.png, a Grand Challenge waiting for entry):
# the selected challenge's lobby shows a green "Join" button with the fee ("100" + gem) under it where Battle
# normally is; there is no challenge title on this page, so the mode is proved by its lobby tile instead.
BUTTON_BOX=(330,1380,750,1620)    # the Battle / Join slot
POPUP_BOX=(150,600,930,1650)      # a centred dialog: only accepted straight after this code's own tap
SAFETY_BOX=(0,560,1080,1800)      # everything below the player banner (names and clans live above it)
REWARD_WORD_BOX=(0,480,1080,1800) # where a Collect/Claim word blocks any fee: the reward card can start at y 480
# Every word pattern keeps its English words exactly and adds Spanish, French, German and Portuguese ones
# (live_client.game_strings); OCR text is folded first (lower case, accents removed, 'ß' as 'ss').
CLAIM_WORD=re.compile(r'(collect|claim)( ?now| rewards?)?!?|'+gs.CLAIM_PATTERN)    # OCR often joins it: "Collectnow!"
# A reward still waiting: "Collect", "Collectnow!", "Claim", but not the done labels "Collected" / "Claimed" or a
# "Collection" (they say nothing is waiting, yet blocked the fee for good once a reward was in).
# "Unclaimed" / "Uncollected" still mean waiting. The other languages' claim verbs differ from their done forms
# (recoger / recogido, einsammeln / eingesammelt, coletar / coletado), so the verbs alone are matched.
PENDING_WORD=re.compile(r'uncollected|unclaimed|collect(?!ed|ion)|claim(?!ed)|'+gs.alternation(gs.PENDING_WORDS))
# A finished run's button reads "Restart" with the fee under it (a field report, 2026-12-05), a new one's "Join".
# Free claim words and paid entry words never share a word, in any language (test_multilang_ocr).
ENTRY_WORD=re.compile(r'(join|restart|enter|re-?enter|confirm)!?|(?:'+gs.alternation(gs.FEE_ENTRY_WORDS)+r')!?')
# Any of these words on the play area means a shop, top-up or upgrade offer is up: nothing is tapped at all.
SPEND_WORD=re.compile(r'buy|shop|purchase|upgrade|offer|top.?up|gem|unlock|speed|skip|open now|pass|[$€£¥₹]|usd|eur|'
                      +gs.bounded(gs.SPEND_WORDS+gs.UPGRADE_WORDS+gs.GEMS))
WORD_SCORE=.80                    # the stylised button font reads "JoiN" at .86 on a real frame
FEE_SCORE=.97                     # the fee digits themselves must be read with certainty
CLAIM_LIMIT=16                    # Collect presses per run end (a 12-win run pays every milestone it reached)
SWEEP_LIMIT=60                    # chest / reward tap-through sequences per run end (a long run can pay many
                                  # rewards, and a sweep may end on the challenge page between two of them)
IDLE_LIMIT=3                      # looks with nothing verified before stopping (and at least IDLE_SECONDS)
IDLE_SECONDS=12.                  # reward reveals and the hand-over after Join can take this long; the window also
                                  # starts again whenever the screen changes (an animating reward is waited out)
ENTRY_LIMIT=2                     # Join + one confirmation dialog right after it, while the balance is unchanged
STEP_LIMIT=120
RUN_END_SECONDS=180.              # the whole run end, however much the screen keeps changing
SETTLE_SECONDS=2.                 # the Join page must still show, with nothing else in between, this long before
                                  # collect() counts the rewards as all in
CLAIM_JITTER=24                   # a Collect button may float this far between the two frames (the reward card
                                  # bobs); the second frame's place is pressed. The fee button keeps ENTRY_JITTER.
ENTRY_JITTER=8
SETTLE_LOOKS=3                    # ...on at least this many looks in a row (twice as many end the wait on their own)
REWARD_WAITING=('A challenge reward is still showing but could not be collected safely. No fee was paid. Collect it in the '
                'game, then restart autoplay.')


def _centre(box):return sum(p[0] for p in box)/4,sum(p[1] for p in box)/4
def _inside(x,y,box):return box[0]<=x<=box[2] and box[1]<=y<=box[3]
def _word(text):return gs.fold(text)     # lower case, accents removed, single spaces (English reads as before)


def find_action(tokens,mode,tooltip=False,popup=False,rewards_first=True):
    """The single button the OCR proves: ('claim',x,y,place) for a free Collect/Claim, or ('entry',x,y,place) for a
    Join/Restart/Enter/Confirm with exactly this mode's fee beside it. place is 'button', 'tooltip' or 'popup'. None
    when nothing (or more than one thing) is proved, or when any shop / purchase / upgrade word is on screen.
    tooltip: False, True (a card covering the wins badge: its Collect word is pressed) or the (x0,y0,x1,y1) box of the
    one white reward card found above the track: a Collect word in its top part is a claim, pressed at the card's
    centre (on the reward itself, inside the card).
    popup: False (no dialog accepted), 'claim' (a dialog may hold only a free Collect: after our own Collect) or
    'entry' (a dialog may also hold the fee confirmation: only straight after our own Join press).
    rewards_first: no entry while any reward or Collect word shows. Only the session-start page check, which presses
    nothing (finish_run collects first), turns it off."""
    items=[(*_centre(box),_word(text),float(score)) for box,text,score in tokens]
    if any(SPEND_WORD.search(w) and _inside(x,y,SAFETY_BOX) for x,y,w,_ in items):return None
    numbers=[(x,y,re.sub(r'[ ,.]','',w),s) for x,y,w,s in items if re.search(r'\d',w)]
    card=tooltip if isinstance(tooltip,tuple) else None
    def place(x,y):
        if _inside(x,y,BUTTON_BOX):return 'button'
        if card is not None and _inside(x,y,(card[0],card[1],card[2],card[1]+(card[3]-card[1])/3)):return 'tooltip'
        if tooltip is True and _inside(x,y,BADGE_REGION):return 'tooltip'
        if popup in ('claim','entry') and _inside(x,y,POPUP_BOX):return 'popup'
        return None
    claims=[];entries=[]
    for x,y,w,s in items:
        if s<WORD_SCORE:continue
        where=place(x,y)
        if where is None:continue
        near=[n for n in numbers if abs(n[0]-x)<110 and -40<n[1]-y<150]
        if CLAIM_WORD.fullmatch(w):
            # A number beside it would be a price; in the button slot or a dialog, any number at all is refused.
            box=BUTTON_BOX if where=='button' else POPUP_BOX if where=='popup' else None
            priced=near or (box is not None and any(_inside(n[0],n[1],box) for n in numbers))
            if not priced:
                if where=='tooltip' and card is not None:x,y=(card[0]+card[2])/2,(card[1]+card[3])/2
                claims.append(('claim',round(x),round(y),where))
        elif ENTRY_WORD.fullmatch(w) and where!='tooltip' and (where!='popup' or popup=='entry'):
            if len(near)==1 and near[0][2]==str(FEES[mode]) and near[0][3]>=FEE_SCORE:
                fy=near[0][1]
                entries.append(('entry',round(x),round((y+fy)/2) if fy-y>40 else round(y),where))
    if claims:return claims[0] if len(claims)==1 else None    # rewards always come first
    # A reward card is showing but its Collect word was not proved: no fee is paid while a reward may be waiting.
    if rewards_first and (tooltip is True or card is not None):return None
    # Any Collect/Claim word left on the play area (a reward card the colour check missed, "Collectnow!" read
    # merged, a word outside every button place) also means a reward may be waiting: no fee (review M1).
    # A blocking check: any read of the word counts, however faint, from the top of the card area down (desk M1).
    if rewards_first and any(PENDING_WORD.search(w) and _inside(x,y,REWARD_WORD_BOX) for x,y,w,_ in items):
        return None
    return entries[0] if len(entries)==1 else None


def entry_button_green(image,x,y):
    """The Join button is green; the paid Battle button is yellow and the Cancel button red."""
    pixels=np.asarray(image.convert('RGB').crop((max(0,x-120),max(0,y-50),x+120,y+50))).astype(np.int16)
    r,g,b=(float(np.median(pixels[...,i])) for i in range(3))
    return g>r+20 and g>b+20


def gems(image,ocr,min_score=.90):
    """The gem balance at the top right. The game draws a top-up "+" after the number; it is never tapped, only
    dropped from the reading. Both OCR scales must read the same digits. min_score is lowered only for a dimmed
    confirmation dialog, where the reading must then also equal the balance read before the Join press."""
    crop=image.crop((845,18,1033,82));values=[]
    for scale in (1,2):
        sample=crop if scale==1 else crop.resize((crop.width*2,crop.height*2))
        found,_=ocr(np.asarray(sample.convert('RGB')),use_det=False,use_cls=False)
        if not found:raise ValueError('Gem balance is not readable.')
        text,score=found[0];text=re.sub(r'[ ,]','',text).rstrip('+')
        if score<min_score or not re.fullmatch(r'\d{1,9}',text):raise ValueError('Gem balance is uncertain.')
        values.append(int(text))
    if values[0]!=values[1]:raise ValueError('Gem balance readings disagree.')
    return values[0]


class ChallengeBoard:
    def __init__(self,nav):
        from rapidocr_onnxruntime import RapidOCR
        self.nav=nav;self.ocr=RapidOCR(intra_op_num_threads=1,inter_op_num_threads=1,use_cls=False)
    def image(self,name,lobby=False):
        path=self.nav.lobby(name) if lobby else self.nav.capture(name)
        image=Image.open(path).convert('RGB')
        if image.size!=(1080,1920):raise ValueError('Challenge display calibration changed.')
        return image
    def read(self):
        previous=None;last_error=None;dismissed=0
        reference_path=ROOT/'runtime/challenge-reference/zero-wins.png'
        reference=Image.open(reference_path).convert('RGB') if reference_path.exists() else None
        development=ROOT/'runtime/challenge-minion-001/home-after.png'
        if reference is None and not (ROOT/'bundle-manifest.json').exists() and development.exists():
            reference=Image.open(development).convert('RGB').crop((465,602,615,720))
        # Only words the stop message: a missing or unreadable anchor never changes the outcome.
        try:
            anchor_path=ROOT/'runtime/challenge-reference/wins-anchor.png'
            anchor=Image.open(anchor_path).convert('RGB') if anchor_path.exists() else None
            if anchor is None and not (ROOT/'bundle-manifest.json').exists() and development.exists():
                anchor=Image.open(development).convert('RGB').crop(ANCHOR_BOX)
        except Exception:anchor=None
        covered=None
        for i in range(8):
            image=self.image('challenge-counters-'+str(i),lobby=True)
            try:
                crop=image.crop((465,602,615,720))
                try:wins=wins_numeric(crop,self.ocr,zero_reference=reference)
                except ValueError as uncertain:wins=wins_cross_checked(image,self.ocr,uncertain,zero_reference=reference)
                current=(wins,losses(image))
            except ValueError as error:
                # Animation can briefly lower OCR confidence, or Clash Royale's white 'Collect now!'
                # milestone tooltip can cover the wins/losses badge. Dismiss the tooltip via a safe
                # empty-background tap (at most twice), never clicking Battle/Join/Claim controls.
                previous=None;last_error=error
                # Only words the stop message below; any other reward or pop-up is never tapped.
                try:covered=badge_covered(image,anchor)
                except Exception:covered=None
                if dismissed<2 and reward_tooltip_covering_badge(image):
                    dismiss_at=tooltip_dismiss_point(image)
                    if dismiss_at is not None:
                        self.nav.tap(*dismiss_at)
                        dismissed+=1
                        time.sleep(.45)
                        continue
            else:
                covered=None
                if current==previous and current!=(12,3):return dict(wins=current[0],losses=current[1])
                previous=current
            if i<7:time.sleep(.18)
        mode=MODE_NAMES.get(getattr(self.nav,'mode',None),'challenge')
        if covered:raise ValueError(COUNTERS_COVERED.format(mode=mode))
        raise ValueError(COUNTERS_UNREAD.format(mode=mode)+((' (Last reading: '+str(last_error).rstrip('.')+'.)') if last_error else ''))
    def balance(self,image,min_score=.90):return gems(image,self.ocr,min_score)
    def settled_balance(self,seconds=3.):
        """Two agreeing balance readings in a row (the gem counter animates after a spend)."""
        deadline=time.monotonic()+seconds;previous=None;error=None
        while True:
            if self.nav.stop():raise ValueError('Stop now requested')
            try:
                value=self.balance(self.image('challenge-new-balance'))
                if value==previous:return value
                previous=value
            except ValueError as failure:error=failure;previous=None
            if time.monotonic()>=deadline:raise error or ValueError('Gem balance did not settle.')
            time.sleep(.4)
    # -- recognisers (no input) --
    def _mode_tile(self,path):
        from .navigation import LOBBY_MIN,TILE_REFERENCES,tile_score
        if self.nav.mode not in TILE_REFERENCES:return False
        try:return tile_score(self.nav.mode,path)>=LOBBY_MIN    # every reviewed season skin of this mode's tile
        except (ValueError,OSError):return False                 # reviewed reference not on this PC
    def _paid_lobby(self,path):
        try:self.nav.check_lobby(path);return True
        except ValueError:
            if self.nav.stop():raise
            return False
    def _action(self,image,tooltip,popup,rewards_first=True):
        tokens,_=self.ocr(np.asarray(image),use_cls=False)
        self._last_words=[(round(_centre(b)[0]),round(_centre(b)[1]),str(t),round(float(v),3)) for b,t,v in tokens or []][:40]
        if tooltip:
            # The white reward card wherever it points; the older badge-covering check stays as it was.
            box=reward_tooltip_box(image)
            tooltip=box if box is not None else reward_tooltip_covering_badge(image)
        if rewards_first and not tooltip:
            # The colour check missed the card: its own "Collect now!" header still finds it (it only adds a claim).
            card=reward_card_from_header(image,tokens)
            if card is not None:tooltip=card
        return find_action(tokens or [],self.nav.mode,tooltip=tooltip,popup=popup,rewards_first=rewards_first)
    def _reward_waiting(self):
        """The last OCR read showed a reward word still waiting on the play area."""
        return any(PENDING_WORD.search(_word(w)) and _inside(x,y,REWARD_WORD_BOX) for x,y,w,_ in getattr(self,'_last_words',[]))
    def start_screen(self,path):
        """At session start: only a Collect or Join in the Battle slot. A mid-run "Collect now!" card is left to the
        usual lobby path."""
        return self.run_end_screen(path,tooltips=False)
    def run_end_screen(self,path,tooltips=True):
        """The selected challenge's own lobby showing a free Collect or the green Join + exact fee. Sends nothing."""
        try:
            from .navigation import lobby_unobstructed
            with Image.open(path) as opened:image=opened.convert('RGB')
            if image.size!=(1080,1920) or not self._mode_tile(path):return False
            tooltip=reward_tooltip_covering_badge(image) or reward_tooltip_box(image) is not None
            # A card the colour check missed obstructs the lobby too: at the run end (tooltips=True) the OCR below may
            # still find it by its header, so an obstructed page is only refused once no claim is proved.
            if not tooltip and not tooltips and not lobby_unobstructed(path):return False
            # Session start (tooltips=False) only recognises the page; finish_run then collects before any fee.
            action=self._action(image,tooltip and tooltips,False,rewards_first=tooltips)
            if action is not None and action[0]!='claim' and not tooltip and not lobby_unobstructed(path):return False
            if action is None or (not tooltips and action[3]!='button'):return False
            return action[0]=='claim' or entry_button_green(image,action[1],action[2])
        except (OSError,ValueError):
            if self.nav.stop():raise
            return False
    def _tap(self,x,y):
        if hasattr(self.nav,'tap'):self.nav.tap(str(x),str(y));return
        mouse=getattr(self.nav,'mouse',None)
        if mouse is not None:mouse.tap(x,y)
        else:self.nav.device.call('shell','input','tap',str(x),str(y))
    def _foreground(self):
        check=getattr(self.nav,'_foreground_ok',None)
        if callable(check):return bool(check())
        return self.nav.device.foreground_package()==PACKAGE
    # -- the run end --
    def reenter(self,folder,permission,after_result=False):
        return self.finish_run(folder,permission,enter=True,after_result=after_result)
    def collect(self,folder,after_result=False):
        return self.finish_run(folder,False,enter=False,after_result=after_result)
    def _spend_free(self,image):
        """OCR finds no shop, purchase, price, upgrade or entry-fee cue on the frame (the run end's own fee excepted)."""
        from .screen_kind import spend_reason
        try:
            tokens,_=self.ocr(np.asarray(image),use_cls=False)
        except Exception:
            return False
        # An empty or faint read is no read: not proved free of a spend cue.
        from .overlay_recovery import words_enough
        if not words_enough(tokens):return False
        return spend_reason(tokens,image,entry_allowed=True) is None
    def _report(self,enter,outcome,started,reason=None,**extra):
        """The run end's outcome for between-match telemetry (kinds and counts only)."""
        hook=getattr(self.nav,'on_screen',None)
        if not callable(hook):return
        try:
            from .overlay_recovery import _app_version,_platform,safe_reason
            fields=dict(screen_kind='challenge_run_end',sub_kind='reentry' if enter else 'collect',action_taken='none',
                        outcome=outcome,attempt=extra.pop('claims',0),elapsed_s=round(time.monotonic()-started,1),
                        mode=getattr(self.nav,'mode',None),app_version=_app_version(),platform=_platform(self.nav),
                        phase='challenge_run_end')
            if reason is not None:fields['stop_reason']=safe_reason(reason)
            fields.update(extra)
            hook(**fields)
        except Exception:
            pass
    def finish_run(self,folder,permission,enter=True,after_result=False):
        started=time.monotonic();self._run_counts={}
        try:
            result=self._finish_run(folder,permission,enter=enter,after_result=after_result)
        except Exception as error:
            counts=getattr(self,'_run_counts',{}) or {}
            self._report(enter,'stopped',started,reason=str(error),claims=counts.get('claims',0),
                         sweeps=counts.get('sweeps',0),carried_claims=counts.get('carried',0))
            raise
        counts=getattr(self,'_run_counts',{}) or {}
        if isinstance(result,dict):outcome='entered' if counts.get('entries') else 'settled_lobby'
        else:outcome={'collected':'settled_join','run-open':'settled_lobby'}.get(result,'unverified')
        self._report(enter,outcome,started,claims=counts.get('claims',0),sweeps=counts.get('sweeps',0),
                     carried_claims=counts.get('carried',0))
        return result
    def _finish_run(self,folder,permission,enter=True,after_result=False):
        """Collect every reward of the finished run, then, only with enter=True and the opt-in permission, pay this
        mode's entry fee exactly once and return the new run's counters (0 wins, 0 losses). With enter=False it
        never touches an entry button and returns 'collected' once the rewards are in (the Join button is showing),
        'run-open' when the paid lobby of a run still open shows, or 'unverified' when nothing could be proved.
        Every tap is on a screen recognised twice: the shared chest tap-through (Navigator.wait_for_lobby), a free
        Collect proved by OCR, the green Join with this mode's exact fee, or (before any Join press, away from the
        challenge page) one step of the bounded recovery ladder, which never taps a shop or purchase screen. Nothing
        else is pressed: no shop, top-up, upgrade or second entry. The fee is checked against the gem balance before
        and after.
        One run end can span two calls: collect() right after the last match, then reenter() before the next one.
        reenter() carries collect()'s state (its claims) from challenge-collect.json in the same folder, so a card
        reveal still on screen is tapped through there too, never reset to nothing claimed. The rewards count as all
        in only once the Join page has stayed, with nothing else in between, for SETTLE_SECONDS."""
        from .celebration import celebration_scene,reward_reveal_scene
        from .lucky_chest import lucky_chest_scene,reward_backdrop
        from .navigation import road_screen
        if enter and permission is not True:raise ValueError('Challenge re-entry permission is off.')
        folder=Path(folder);folder.mkdir(parents=True,exist_ok=True)
        journal=folder/('challenge-reentry.json' if enter else 'challenge-collect.json')
        if journal.exists():raise ValueError('This challenge run end was already handled. No automatic retry is allowed.')
        mode=self.nav.mode;fee=FEES[mode];baseline=None
        counts=dict(claims=0,entries=0,sweeps=0,idle=0);last='result' if after_result else None
        self._run_counts=counts
        # The same run end's collect() state (step 1), when this is its reenter() (step 2): its claims carry over.
        carried=dict(claims=0,sweeps=0);begun=False
        if enter:
            earlier=folder/'challenge-collect.json'
            try:
                if earlier.is_file():
                    begun=True
                    data=json.loads(earlier.read_text(encoding='utf-8'))
                    if isinstance(data,dict):
                        carried=dict(claims=max(0,int(data.get('claims') or 0)),sweeps=max(0,int(data.get('sweeps') or 0)))
            except (OSError,ValueError,TypeError):
                pass
        counts['carried']=carried['claims']
        progress_at=[time.monotonic()]       # last tap, recognised screen or screen change: the idle window runs from here
        run_started=time.monotonic()
        settle_at=[None]                     # first look at the Join page with nothing else since
        settle_looks=[0]                     # looks at the Join page since then
        pending_seen=[False]                 # a reward word was read waiting on the challenge page in this call
        frame_sig=[None]
        ladder=[None]
        def note(state,**fields):
            # A stop keeps the last screen's words in the local journal (diagnostics beside the session's captures).
            if state=='stopped':fields.setdefault('words',getattr(self,'_last_words',[]))
            journal.write_text(json.dumps(dict(state=state,fee=fee,enter=enter,permission=bool(permission),**counts,**fields)),encoding='utf-8')
        def moved():counts['idle']=0;progress_at[0]=time.monotonic();settle_at[0]=None
        def changed(image):
            # A coarse grey thumbnail: a reward animating or a screen change moves it, sensor noise does not.
            sig=np.asarray(image.convert('L').resize((27,48),Image.BILINEAR),dtype=np.int16)
            before=frame_sig[0];frame_sig[0]=sig
            return before is not None and float(np.abs(sig-before).mean())>=6.
        def idle(message):
            # Nothing is sent while idle. Stop only after IDLE_LIMIT looks AND IDLE_SECONDS without progress, so a long
            # reward reveal or the hand-over after Join is waited out.
            counts['idle']+=1
            if counts['idle']>=IDLE_LIMIT and time.monotonic()-progress_at[0]>=IDLE_SECONDS:
                note('stopped',reason=message)
                if not enter:return True
                raise ValueError(message)
            time.sleep(.6);return False
        note('started',carried_claims=carried['claims'])
        for step in range(STEP_LIMIT):
            self.nav.guard()
            if self.nav.stop():raise ValueError('Stop now requested')
            if time.monotonic()-run_started>=RUN_END_SECONDS:break
            path=self.nav.capture(f'challenge-end-{step}-a')
            with Image.open(path) as opened:image=opened.convert('RGB')
            if image.size!=(1080,1920):raise ValueError('Challenge display calibration changed.')
            if changed(image):counts['idle']=0;progress_at[0]=time.monotonic()
            # 1. Chest, reward reveal or Trophy-Road-style screens: the shared tap-through handles them.
            scene=lucky_chest_scene(path)
            # A reward reveal is tapped only straight after this code's own Collect press (as the shared
            # tap-through does after its own chest tap); after the result OK the chest page comes first.
            opened_here=last=='claim'
            # The card reveal on the plain blue backdrop has no buttons and only ever shows rewards. After a Collect
            # the game can go on to a later card by itself once a sweep has already ended on the challenge page
            # (seen twice between two cards), so it is tapped through any time after this run end's own Collect,
            # never after a Join press.
            # The same holds across the two calls of one run end (collect, then reenter: a card left on screen when the
            # first call ended), and once a reward word was read waiting in this call. A reveal not straight after our
            # own Collect is tapped only when OCR finds no shop, price or purchase cue on it.
            own=bool(counts['claims']) and not counts['entries']
            carried_over=not counts['entries'] and not own and bool(carried['claims'] or begun or pending_seen[0])
            blue_reveal=(own or carried_over) and reward_reveal_scene(image) and (own or self._spend_free(image))
            # The full-screen badge / reward celebration that follows a Collect is tapped through there too.
            if (scene=='chest' or road_screen(mode,path) or celebration_scene(image) or blue_reveal
                    or (opened_here and (scene=='reward' or reward_backdrop(path) or reward_reveal_scene(image)))):
                if counts['sweeps']>=SWEEP_LIMIT:
                    note('stopped',reason='reward screens')
                    raise ValueError('Reward screens kept coming. Finish collecting them in the game, then restart autoplay.')
                counts['sweeps']+=1;note('sweep',step=step)
                self.nav.wait_for_lobby(also_done=self.run_end_screen,opened=opened_here or blue_reveal)
                last='sweep';moved();continue
            tooltip=reward_tooltip_covering_badge(image) or reward_tooltip_box(image) is not None
            # A dialog may hold the fee confirmation only straight after our own Join press; after our own
            # Collect it may hold only another free Collect.
            popup='entry' if last=='entry' and baseline is not None else 'claim' if last in ('claim','entry') else False
            action=self._action(image,tooltip,popup)
            # 2. The paid lobby with a run that is still open: the new run is under way (or was never over).
            if (action is None or action[0]!='claim') and not tooltip and self._paid_lobby(path):
                try:state=self.read()
                except ValueError:state=None
                if state is not None and state['wins']<12 and state['losses']<3:
                    if counts['entries']:
                        try:spent=baseline-self.settled_balance()
                        except ValueError:spent=None
                        if spent!=fee or state!=dict(wins=0,losses=0):
                            note('uncertain',spent=spent)
                            raise ValueError('Challenge fee deduction is uncertain. Verify it manually.')
                        note('confirmed');return state
                    note('run-open',wins=state['wins'],losses=state['losses'])
                    return state if enter else 'run-open'
            if action is None:
                settle_at[0]=None
                if self._reward_waiting():pending_seen[0]=True
                # Not the challenge page (a pop-up, a badge or an unknown screen over it) and no Join pressed yet: one
                # step of the bounded recovery ladder (never a tap on a shop or purchase screen; it stops there).
                if not counts['entries'] and not tooltip and not self._mode_tile(path):
                    from .overlay_recovery import OverlayLadder,OverlayStopError
                    if ladder[0] is None:ladder[0]=OverlayLadder(self.nav,'challenge_run_end',entry_allowed=True,ocr=self.ocr)
                    if not ladder[0].spent():
                        try:result=ladder[0].step(path,name=f'challenge-end-{step}-ladder')
                        except OverlayStopError as stop:
                            note('stopped',reason='ladder:'+str(stop.reason));raise
                        if result in ('acted','lobby'):
                            last='ladder';moved();continue
                if ladder[0] is not None and ladder[0].attempts and counts['idle']+1>=IDLE_LIMIT:
                    # The run end is giving up while the ladder has been working: keep the frame for Diagnostics.
                    ladder[0].save_diagnostic(path,ladder[0].last_kind,None,'run_end_unverified')
                if counts['entries']:message='The challenge entry was not verified. No further fee button will be pressed. Check the game.'
                elif self._reward_waiting():message=REWARD_WAITING
                else:message='Challenge rewards or entry could not be verified on screen. No fee was paid. Collect and re-enter in the game, then restart autoplay.'
                if idle(message):return 'unverified'
                continue
            # 3. Two frames must agree on the same button before anything is pressed.
            time.sleep(.2)
            second_path=self.nav.capture(f'challenge-end-{step}-b')
            with Image.open(second_path) as opened:second=opened.convert('RGB')
            other=self._action(second,reward_tooltip_covering_badge(second) or reward_tooltip_box(second) is not None,popup)
            jitter=CLAIM_JITTER if action[0]=='claim' else ENTRY_JITTER
            if other is None or other[0]!=action[0] or other[3]!=action[3] or abs(other[1]-action[1])>jitter or abs(other[2]-action[2])>jitter:
                settle_at[0]=None
                if idle('The challenge button moved or changed. No click sent.'):return 'unverified'
                continue
            kind,x,y,where=other
            if where!='popup' and not self._mode_tile(second_path):
                if idle('The selected challenge is not showing. No click sent.'):return 'unverified'
                continue
            if kind=='claim':
                settle_at[0]=None
                if counts['claims']>=CLAIM_LIMIT:
                    note('stopped',reason='collect stayed')
                    raise ValueError('The Collect button stayed after '+str(CLAIM_LIMIT)+' presses. Collect the rewards in the game, then restart autoplay.')
                counts['claims']+=1
            else:
                if not enter and where=='button':
                    # The Join page must stay, with nothing else in between, before the rewards count as all in (a
                    # later reward card can still follow). reenter() needs no wait of its own: Join is never pressed
                    # while a reward word or card shows, and a card that comes later is tapped through there too.
                    now=time.monotonic()
                    if settle_at[0] is None:settle_at[0]=now;settle_looks[0]=0
                    settle_looks[0]+=1
                    if settle_looks[0]<SETTLE_LOOKS or (now-settle_at[0]<SETTLE_SECONDS and settle_looks[0]<2*SETTLE_LOOKS):
                        time.sleep(.5);continue
                if not enter:
                    note('collected');return 'collected'      # the rewards are in; the Join button is next
                if counts['entries']>=ENTRY_LIMIT or (counts['entries'] and where!='popup'):
                    # Join itself is pressed once; a confirmation dialog straight after it gets at most one press.
                    # If an entry button is still showing afterwards, wait it out and never press it again.
                    if idle('The challenge entry was not verified. No further fee button will be pressed. Check the game.' if counts['entries']<ENTRY_LIMIT else
                            'Entry was not verified. No further fee button will be pressed.'):return 'unverified'
                    continue
                if where=='button' and not entry_button_green(second,x,y):
                    if idle('The Join button is not verified. No click sent.'):return 'unverified'
                    continue
                if baseline is None:
                    try:balance=self.balance(second)
                    except ValueError:raise ValueError('The gem balance could not be read. No entry fee was paid.')
                    baseline=balance
                else:
                    # The confirmation dialog may dim the counter: read it more leniently, but it must still be
                    # exactly the balance from before the Join press, proving nothing was charged yet.
                    try:balance=self.balance(second,min_score=.70)
                    except ValueError:
                        note('stopped',reason='balance unreadable on dialog')
                        raise ValueError('The gem balance could not be read on the confirmation. No further fee button will be pressed.')
                    if balance!=baseline:
                        note('stopped',reason='balance changed',balance=balance)
                        raise ValueError('The gem balance changed. No additional click sent.')
                if baseline<fee:raise ValueError('Not enough gems for this entry. Top-ups are never opened automatically.')
                counts['entries']+=1
                if hasattr(self.nav,'check_access'):self.nav.check_access()
            if self.nav.stop() or not self._foreground():raise ValueError('Stopped or game lost foreground before the challenge tap.')
            self.nav.guard()
            note('click-consumed',kind=kind,where=where,step=step,baseline=baseline)
            self._tap(x,y)
            last=kind;moved()
            time.sleep(.8)
        note('stopped',reason='step limit')
        if not enter:return 'unverified'
        raise ValueError('New challenge run was not verified. No automatic retry was made.')
