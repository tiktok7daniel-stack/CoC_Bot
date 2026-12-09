"""Run only with the existing isolated vision Python. Reads a numeric crop."""
import json
import re
import sys
from pathlib import Path
import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

# A clear read is >=.98. Small emulator windows (Trem's is 714x1271, scaled up) give correct
# digits at .95-.98 (11955 .952/.962, 11451 .966/.974, 10500 .979; n=64 frames). Wrong reads seen
# had letters or two scales disagreeing. Reads between WEAK and STRONG need a third settled frame.
TROPHY_STRONG=.98
TROPHY_WEAK=.93
MEDAL_STRONG=TROPHY_STRONG
MEDAL_WEAK=TROPHY_WEAK
# Medal banner template score (see read_medals): the 1080x1920 reference against the scaled screenshot.
# A blurred 525x930 window (the smallest we ship for) scores .90-.97; a non-Ultimate-Champion screen
# scores <=.29 and flying post-match medal icons .58-.80, so .85 keeps a gap on both sides.
MEDAL_BANNER_MIN=.85

def read_medals(im,ocr):
    """Read only the Ultimate Champion medal banner, never a trophy/league count."""
    if im is None or im.shape[:2]!=(1920,1080):raise ValueError('Wrong medal screenshot dimensions')
    if __package__:
        from .install_config import ROOT as root
    else:root=Path(__file__).resolve().parents[1]
    reference=cv2.imread(str(root/'runtime/rating-reference/ranked-medal.png'))
    badge=im[375:460,375:445]
    window=im[367:468,367:453]
    if reference is None or reference.shape!=badge.shape:
        raise ValueError('Ranked medal banner is not visible. Medal limits require Ultimate Champion.')
    # Tolerate small window-rescale shifts/shimmer (>=MEDAL_BANNER_MIN; non-UC screens score <=.29,
    # while flying post-match medal icons covering the badge drop to .58-.80 and wait to settle).
    if float(cv2.matchTemplate(window,reference,cv2.TM_CCOEFF_NORMED).max())<MEDAL_BANNER_MIN:
        raise ValueError('Ranked medal banner is not visible. Medal limits require Ultimate Champion.')
    crop=im[390:445,450:610]
    mask=cv2.inRange(cv2.cvtColor(crop,cv2.COLOR_BGR2HSV),np.array([125,25,180]),np.array([165,170,255]))
    ys,xs=np.where(mask>0)
    if len(xs)<15:raise ValueError('Medal text missing')
    tight=crop[max(0,ys.min()-3):min(crop.shape[0],ys.max()+4),max(0,xs.min()-3):min(crop.shape[1],xs.max()+4)]
    answers=[]
    for image in (tight,cv2.resize(tight,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)):
        found,_=ocr(image,use_det=False,use_cls=False)
        if not found:raise ValueError('Medal text missing')
        text,confidence=found[0]
        # Canonical digits only (no leading zeros), compared as text, like the trophy reader. A read below
        # MEDAL_STRONG is returned as weak: the session code then needs further settled frames to agree.
        if confidence<MEDAL_WEAK or not re.fullmatch(r'0|[1-9]\d{0,5}',text) or int(text)>100000:raise ValueError('Medal text uncertain')
        answers.append((text,float(confidence)))
    if answers[0][0]!=answers[1][0]:raise ValueError('Medal readings disagree')
    confidence=min(x[1] for x in answers)
    return dict(value=int(answers[0][0]),confidence=confidence,strong=confidence>=MEDAL_STRONG,method='verified-ranked-badge-purple-text-two-scales-agree')

def read_trophies(im,ocr):
    if im is None or im.shape[:2]!=(1920,1080):raise ValueError('Wrong trophy screenshot dimensions')
    crop=im[390:435,450:610]
    mask=cv2.inRange(crop,np.array([0,160,200]),np.array([150,255,255]))
    ys,xs=np.where(mask>0)
    if len(xs)<15:raise ValueError('Trophy text missing')
    tight=crop[max(0,ys.min()-3):min(crop.shape[0],ys.max()+4),max(0,xs.min()-3):min(crop.shape[1],xs.max()+4)]
    answers=[]
    for image in (tight,cv2.resize(tight,None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)):
        found,_=ocr(image,use_det=False,use_cls=False)
        if not found:raise ValueError('Trophy text missing')
        text,confidence=found[0]
        # Canonical digits only (no leading zeros), compared as text: '0040' and '40' disagree.
        if confidence<TROPHY_WEAK or not re.fullmatch(r'0|[1-9]\d{0,5}',text) or int(text)>100000:
            raise ValueError('Trophy text uncertain')
        answers.append((text,float(confidence)))
    if answers[0][0]!=answers[1][0]:raise ValueError('Trophy readings disagree')
    confidence=min(x[1] for x in answers)
    return dict(value=int(answers[0][0]),confidence=confidence,strong=confidence>=TROPHY_STRONG,method='color-bounded-two-scales-agree')

def main():
    cv2.setNumThreads(1)
    im=cv2.imread(sys.argv[1]);ocr=RapidOCR(intra_op_num_threads=1,inter_op_num_threads=1,use_cls=False)
    print(json.dumps((read_medals if '--medals' in sys.argv[2:] else read_trophies)(im,ocr)))

if __name__=='__main__':main()
