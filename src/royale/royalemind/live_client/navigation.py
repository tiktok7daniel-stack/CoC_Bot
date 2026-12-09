"""Bounded controller. Challenge fees require explicit permission and verified UI state."""
from dataclasses import asdict
from datetime import datetime,timezone
import argparse
import gc
import inspect
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import sys
import threading
from PIL import Image
from .device import Device,PACKAGE
from .image_match import correlation,forget_image,open_image,remember_image,roi
from .install_config import ROOT
from .lucky_chest import chest_backdrop,lucky_chest_scene,reward_backdrop,same_backdrop
from .celebration import TAP_POINT as CELEBRATION_TAP_POINT,celebration_scene,reward_reveal_scene
from . import game_strings as gs

VISION_PYTHON=ROOT/'.vision-venv/Scripts/python.exe'
if (ROOT/'runtime/vision-python.json').exists():
    VISION_PYTHON=Path(json.loads((ROOT/'runtime/vision-python.json').read_text())['python'])

from .autoplay import atomic_json

def image_score(reference,path,box):
    with open_image(reference) as a,open_image(path) as b:
        if a.size!=(1080,1920) or b.size!=(1080,1920):return 0.
        return correlation(roi(a,box,(160,80)),roi(b,box,(160,80)))


# Lobby checks used to need a >=.97 pixel correlation at one fixed spot, which only
# a pixel-identical MuMu render reaches. The Official PC window is re-scaled from its
# own size and sits a few pixels differently, so the lobby was never recognised.
# Match the reviewed icon anywhere in a small window instead, in grey, and accept
# >=.85. Other modes' icons score about .5 or less, so mode identity is kept.
LOBBY_MIN=.85
RESULT_OK_MIN=.85
RESULT_OK_SEARCH_BOX=(360,1615,720,1845)
RESULT_OK_RIGHT_SEARCH_BOX=(560,1615,920,1860)
# Chest reveals after a challenge: quick, bounded taps in the middle of the screen.
# 2026-12-03 (a 16-win, 53-minute run): a run of Lucky Chests outlasted 40 taps / 90 s and autoplay stopped on an
# unopened chest. Taps still go only to recognised chest and reward screens; the budget covers several chests.
LOBBY_WAIT_SECONDS=35
# The lobby wait ran out on the game's Battle screen, but its button is not a free Battle button (an event run that
# has ended shows a paid Restart or Join). LarryZero never pays, so this stop is correct; say why.
NO_FREE_BATTLE_MESSAGE=('The game is on the Battle screen, but there is no free Battle button (for example, an event '
    'run has ended and only a paid Restart or Join is offered). LarryZero never pays entry fees, so autoplay stopped. '
    'Claim any rewards, choose a mode with a Battle button, then start autoplay again.')
# An event / news / promo pop-up that covers the lobby (a field report, 2026-12-05): wait_for_lobby closes it
# only by its recognised red close X (between_matches.event_popup_target), and stops with this message when it cannot.
POPUP_UNCLOSED_MESSAGE='A pop-up is covering the game. Close it in the game and start again.'
POPUP_TAP_LIMIT=4            # close taps per lobby wait (a second pop-up may follow the first)
POPUP_TOTAL_SECONDS=40       # no new close tap starts after this long from the first sighting
POPUP_RETRY_PAUSE=1.2        # after a close tap: let the pop-up animate away before looking again
POPUP_SAME_SPOT=16           # two settled frames must agree on the close button's place, within this many pixels
# The full-screen badge / reward celebration (a field report, 2026-12-06: a 'Battle Wins Level 2' badge after a
# Grand Challenge match, and the reward screen after the first challenge Collect, stopped autoplay). It has no buttons
# and closes on a tap: tapped in the middle only after two settled frames show it, with bounded taps and time.
CELEBRATION_TAP_LIMIT=8      # taps per lobby wait (several badges can level up after one match, then a reward)
CELEBRATION_TOTAL_SECONDS=40 # no new tap starts after this long from the first sighting
# A celebration still showing when the taps or time run out stops with the pop-up message (not the Lucky Chest one, even
# after earlier chest taps in the same wait), logged as popup_unclosed with popup='celebration'.
CELEBRATION_TAP_PAUSE=.8     # after a tap: let the celebration animate away before looking again


class PopupUnclosedError(ValueError):
    """A recognised pop-up could not be closed in time. str() is the customer message (translated by its exact text);
    the pop-up's title and the number of close taps ride along for the log only."""
    def __init__(self,message=POPUP_UNCLOSED_MESSAGE,attempts=0,popup=None,seconds=None):
        super().__init__(message)
        self.attempts=attempts;self.popup=popup;self.seconds=seconds


CHEST_TAP_PAUSE=.3
CHEST_TAP_LIMIT=100
CHEST_IDLE_SECONDS=15
CHEST_TOTAL_SECONDS=240
TILE_BOX=(785,1470,880,1570)
BATTLE_WORD_BOX=(440,1465,650,1505)


def tolerant_score(reference,path,box,pad=(24,24)):
    try:
        import cv2
        import numpy as np
    except ImportError:
        return 0.
    with open_image(reference) as a,open_image(path) as b:
        if a.size!=(1080,1920) or b.size!=(1080,1920):return 0.
        x0,y0,x1,y1=box
        template=np.asarray(a.convert('L').crop(box))
        window=np.asarray(b.convert('L').crop((max(0,x0-pad[0]),max(0,y0-pad[1]),min(1080,x1+pad[0]),min(1920,y1+pad[1]))))
    if template.std()<2 or window.shape[0]<template.shape[0] or window.shape[1]<template.shape[1]:return 0.
    return float(cv2.matchTemplate(window,template,cv2.TM_CCOEFF_NORMED).max())


def region_score(reference,path,box,size,pad=(24,24)):
    with open_image(reference) as a,open_image(path) as b:
        if a.size!=(1080,1920) or b.size!=(1080,1920):return 0.
        exact=correlation(roi(a,box,size),roi(b,box,size))
    return max(exact,tolerant_score(reference,path,box,pad))


def _ok_patch_bright_blue(im_rgb,box):
    """True when the matched RGB patch has Clash Royale's bright blue OK button and white OK text."""
    try:
        import numpy as np
    except ImportError:
        return False
    x0,y0,x1,y1=box
    if x0<0 or y0<0 or x1>im_rgb.width or y1>im_rgb.height or x1<=x0 or y1<=y0:
        return False
    arr=np.asarray(im_rgb.crop(box),dtype=np.float32)
    r,g,b=arr[:,:,0],arr[:,:,1],arr[:,:,2]
    blue_frac=float(((b>=180)&(b-r>=60)&(b-g>=20)).mean())
    white_frac=float(((r>=210)&(g>=210)&(b>=210)).mean())
    return blue_frac>=.30 and white_frac>=.03


def _crimson_mask(rgb):
    """Crimson opponent-banner pixels while excluding warm golden crowns/highlights."""
    r,g,b=rgb[:,:,0],rgb[:,:,1],rgb[:,:,2]
    return (r>=135)&(r-g>=65)&(r-b>=20)&(g<=95)&(g<=b+15)


def _blue_banner_mask(rgb):
    r,g,b=rgb[:,:,0],rgb[:,:,1],rgb[:,:,2]
    return (b>=145)&(b-r>=55)&(b-g>=15)


def _result_screen_banners(im_rgb):
    """True when the frame shows Clash Royale's opponent-red + player-blue battle result banners."""
    try:
        import numpy as np
    except ImportError:
        return False
    if im_rgb.size!=(1080,1920):
        return False
    arr=np.asarray(im_rgb,dtype=np.float32)
    top=arr[400:780,170:910]
    top_red=_crimson_mask(top).mean(axis=1)
    top_blue=_blue_banner_mask(top).mean(axis=1)
    if int(((top_red>=.40)&(top_blue<=.15)).sum())<55:
        return False
    bot=arr[940:1340,170:910]
    bot_blue=_blue_banner_mask(bot).mean(axis=1)
    bot_red=_crimson_mask(bot).mean(axis=1)
    if int(((bot_blue>=.40)&(bot_red<=.15)).sum())<55:
        return False
    mid=arr[740:880,170:910]
    mid_red=float(_crimson_mask(mid).mean())
    mid_blue=float(_blue_banner_mask(mid).mean())
    return mid_red<.25 and mid_blue<.25


def _matched_ok_target(reference,path,box,face_box,where,*,pad=(24,24),search_box=None):
    """Match a result-screen OK button and verify bright white-on-blue strictly at the matched offset."""
    if not Path(reference).is_file() or not Path(path).is_file():
        return None
    try:
        with open_image(reference) as a,open_image(path) as b:
            if a.size!=(1080,1920) or b.size!=(1080,1920):
                return None
            im_rgb=b.convert('RGB')
            if not _result_screen_banners(im_rgb):
                return None
            best_score=0.
            best_dx,best_dy=0,0
            if search_box is None:
                exact=correlation(roi(a,box,(160,80)),roi(b,box,(160,80)))
                if exact>best_score:
                    best_score=exact
            try:
                import cv2
                import numpy as np
            except ImportError:
                cv2=None;np=None
            if cv2 is not None and np is not None:
                x0,y0,x1,y1=box
                if search_box is not None:
                    wx0,wy0,wx1,wy1=search_box
                else:
                    wx0,wy0,wx1,wy1=max(0,x0-pad[0]),max(0,y0-pad[1]),min(1080,x1+pad[0]),min(1920,y1+pad[1])
                template=np.asarray(a.convert('L').crop(box))
                window=np.asarray(b.convert('L').crop((wx0,wy0,wx1,wy1)))
                if template.std()>=2 and window.shape[0]>=template.shape[0] and window.shape[1]>=template.shape[1]:
                    _,max_val,_,max_loc=cv2.minMaxLoc(cv2.matchTemplate(window,template,cv2.TM_CCOEFF_NORMED))
                    if float(max_val)>best_score:
                        best_score=float(max_val)
                        best_dx=(wx0+int(max_loc[0]))-x0
                        best_dy=(wy0+int(max_loc[1]))-y0
            if best_score<RESULT_OK_MIN:
                return None
            fx0,fy0,fx1,fy1=face_box
            matched_face=(fx0+best_dx,fy0+best_dy,fx1+best_dx,fy1+best_dy)
            if not _ok_patch_bright_blue(im_rgb,matched_face):
                return None
            tx=max(0,min(1079,int(where[0])+best_dx))
            ty=max(0,min(1919,int(where[1])+best_dy))
            return (str(tx),str(ty))
    except OSError:
        return None


# The result screen's OK in another supported language (a game not in English): the reviewed OK images hold the
# English word, so when none of them matches, the OCR may find the button's own word instead. Only on a verified
# result screen (the red and blue battle banners), only a whole-token OK word of another supported language
# (game_strings.RESULT_OK; never English, which stays image-only, and never a Play Again word), only in the OK
# button's places (centre or right of the bottom band), only on Clash Royale's bright white-on-blue OK face, and only
# when exactly one such word is read.
RESULT_OK_OCR_BOX=(300,1600,960,1870)
RESULT_OK_OCR_X=(380,860)
RESULT_OK_OCR_SCORE=.80
RESULT_OK_FACE_PAD=(34,16)
_RESULT_OK_LETTERS=frozenset(gs.letters(w) for w in gs.RESULT_OK_WORDS)
_PLAY_AGAIN_LETTERS=frozenset(gs.letters(w) for w in gs.PLAY_AGAIN_WORDS)


def localized_result_ok(path,get_reader):
    """(x, y) strings of the result screen's OK button read in another supported language, or None. get_reader: a
    callable returning the RapidOCR reader, called only once the battle banners are seen. Sends no input."""
    try:
        import numpy as np
        with open_image(path) as image:
            if image.size!=(1080,1920):return None
            im_rgb=image.convert('RGB')
        if not _result_screen_banners(im_rgb):return None
        ocr=get_reader()
        if ocr is None:return None
        x0,y0,_,_=RESULT_OK_OCR_BOX
        found,_=ocr(np.asarray(im_rgb.crop(RESULT_OK_OCR_BOX)),use_cls=False)
        hits=[]
        for box,text,score in (found or []):
            if float(score)<RESULT_OK_OCR_SCORE:continue
            plain=gs.letters(text)
            if plain in _PLAY_AGAIN_LETTERS or plain not in _RESULT_OK_LETTERS:continue
            xs=[float(p[0])+x0 for p in box];ys=[float(p[1])+y0 for p in box]
            cx,cy=sum(xs)/len(xs),sum(ys)/len(ys)
            if not RESULT_OK_OCR_X[0]<=cx<=RESULT_OK_OCR_X[1]:continue
            face=(int(min(xs))-RESULT_OK_FACE_PAD[0],int(min(ys))-RESULT_OK_FACE_PAD[1],
                  int(max(xs))+RESULT_OK_FACE_PAD[0],int(max(ys))+RESULT_OK_FACE_PAD[1])
            if not _ok_patch_bright_blue(im_rgb,face):continue
            hits.append((str(max(0,min(1079,int(round(cx))))),str(max(0,min(1919,int(round(cy)))))))
        return hits[0] if len(hits)==1 else None
    except Exception:
        return None


def classic_lobby(path):
    return region_score(ROOT/'runtime/memory-next/classic-lobby-verified.png',path,(785,1440,925,1570),(100,90))


# Season skins. Each season the game may restyle the lobby's mode tile: Season 90 (December 2026) puts the same mode icon
# on a round blue tile inside a red festive Battle bar, where earlier seasons used a pink ticket. The Trophy Road cup is
# small, so the new background alone dropped its tile score from about .96 to .79. Each mode keeps its first reviewed
# reference (index 0) and adds reviewed newer-skin frames; the tile scores the best of them. These frames are used for
# the mode tile only, never as Battle-button references (the Grand Challenge one shows a paid Restart button).
TILE_REFERENCES={
    'seasonal':('runtime/memory-next/home-ready.png','runtime/mode-reference/seasonal-s90.png'),
    'ranked':('runtime/mode-reference/ranked.png',),
    'classic_challenge':('runtime/mode-reference/classic_challenge.png','runtime/mode-reference/classic_challenge-s90.png'),
    'grand_challenge':('runtime/mode-reference/grand_challenge.png','runtime/mode-reference/grand_challenge-s90.png'),
}
# The pink ticket behind the icon in the first Seasonal and Ranked references. icon_score leaves these pixels out, so the
# small Trophy Road cup is matched on its own whatever tile the season draws behind it. The Ranked shield fills almost
# all of its tile (under 1% is ticket), so for Ranked this is nearly a whole-tile match, like the challenge tiles that
# kept scoring about .95 on the Season 90 skin. Add a reviewed Season 90 Ranked frame once one can be captured.
ICON_MASK_MODES=('seasonal','ranked')


def _ticket_background(rgb):
    r,g,b=rgb[...,0],rgb[...,1],rgb[...,2]
    return (r>=235)&(g>=60)&(g<=115)&(b>=70)&(b<=125)&(b>=g)


def icon_score(reference,path,box=TILE_BOX,pad=(24,24)):
    """Grey correlation of the reference's tile icon only (its pink ticket background masked out), searched in a small
    window like tolerant_score. Other modes' icons and non-lobby screens score about .45 or less."""
    try:
        import cv2
        import numpy as np
    except ImportError:
        return 0.
    with open_image(reference) as a,open_image(path) as b:
        if a.size!=(1080,1920) or b.size!=(1080,1920):return 0.
        x0,y0,x1,y1=box
        tile=np.asarray(a.convert('RGB').crop(box),dtype=np.float32)
        window=np.asarray(b.convert('L').crop((max(0,x0-pad[0]),max(0,y0-pad[1]),min(1080,x1+pad[0]),min(1920,y1+pad[1]))),
                          dtype=np.float32)
    keep=~_ticket_background(tile)
    template=np.asarray(Image.fromarray(tile.astype(np.uint8)).convert('L'),dtype=np.float32)
    # Most of the tile must be icon, and the icon must have detail, or the match means nothing.
    if keep.mean()<.5 or template[keep].std()<2 or window.shape[0]<template.shape[0] or window.shape[1]<template.shape[1]:
        return 0.
    result=cv2.matchTemplate(window,template,cv2.TM_CCOEFF_NORMED,mask=keep.astype(np.uint8)*255)
    result=result[np.isfinite(result)]
    return float(min(1.,result.max())) if result.size else 0.


def tile_score(mode,path):
    """The mode tile beside the Battle button, scored against every reviewed skin of that mode."""
    references=[ROOT/name for name in TILE_REFERENCES[mode]]
    if not references[0].exists():
        if mode=='seasonal':raise OSError('Reviewed seasonal lobby reference missing')
        raise ValueError('Reviewed '+mode+' lobby reference missing')
    score=max(region_score(reference,path,TILE_BOX,(95,100)) for reference in references if reference.exists())
    if mode in ICON_MASK_MODES:score=max(score,icon_score(references[0],path))
    return score


def seasonal_lobby(path):
    # Reviewed Seasonal lobby tiles (every season skin). Exclude the changing reward badge.
    return tile_score('seasonal',path)


def battle_word_score(reference,path):
    # The "Battle" word only: stays the same whether or not the button shows event
    # progress under it, and is absent from the Join / gem entry button.
    return tolerant_score(reference,path,BATTLE_WORD_BOX,(30,50))


# 'current' plays whichever mode the game is showing: a lobby or Battle button of any known mode counts, and the
# result screen of any known family is dismissed. Nothing here ever presses a Join or gem-entry button.
CURRENT_FAMILIES=('seasonal','ranked','classic','classic_challenge','grand_challenge')


def best_of_modes(score,path):
    results=[]
    for family in CURRENT_FAMILIES:
        try:results.append(score(family,path))
        except (ValueError,OSError):pass          # a mode whose reference image is not on this PC
    return max(results,default=0.)


def battle_button_score(mode,path):
    """The free Battle button: the reviewed English images, or (only when they fail) the same free button showing the
    Battle word of another supported game language (localized_free_battle_button), which scores exactly LOBBY_MIN."""
    score=english_battle_button_score(mode,path)
    if score<LOBBY_MIN and localized_free_battle_button(mode,path):return LOBBY_MIN
    return score


def english_battle_button_score(mode,path):
    if mode=='current':return best_of_modes(english_battle_button_score,path)
    reference=ROOT/(f'runtime/mode-reference/{mode}.png' if mode in ('classic_challenge','grand_challenge')
                    else 'runtime/memory-next/classic-lobby-verified.png' if mode=='classic'
                    else 'runtime/mode-reference/ranked.png')
    references=[reference]
    if mode=='classic' and (ROOT/'runtime/mode-reference/classic-free-reviewed.png').exists():
        references.append(ROOT/'runtime/mode-reference/classic-free-reviewed.png')
    if mode in ('seasonal','ranked'):references.append(ROOT/'runtime/memory-next/home-ready.png')
    if mode in ('classic_challenge','grand_challenge'):
        # This is only an already-paid Battle / Daily Bonus button variant.
        # The separate mode-picker check must still match the selected challenge.
        daily=ROOT/'runtime/mode-reference/challenge-daily-bonus.png'
        if daily.exists():references.append(daily)
    return max(max(image_score(reference,path,(380,1420,700,1580)),battle_word_score(reference,path))
               for reference in references if reference.exists())if any(r.exists() for r in references) else 0.


def lobby_score(mode,path):
    # Whatever mode the game is on: it may be a new event with no reviewed tile, so the home screen's
    # paid-up Battle button (never Join or a gem entry) is the proof that a battle can be started.
    if mode=='current':return battle_button_score(mode,path)
    if mode=='classic':return classic_lobby(path)
    if mode=='seasonal':return seasonal_lobby(path)
    if mode in ('ranked','classic_challenge','grand_challenge'):
        # Private reference is saved only after visually reviewing the selected
        # mode. The model never selects a mode or pays challenge entry fees.
        score=tile_score(mode,path)
        if mode in ('classic_challenge','grand_challenge'):
            # Require an already-paid Battle button, not the Join/gem entry.
            score=min(score,battle_button_score(mode,path))
        return score
    raise ValueError('Unsupported lobby mode: '+mode)


# Game languages (a field report, 2026-12-04, then multi-language support): the Battle button is matched against the
# reviewed English images, word "Battle" included. A game in Spanish, French, German or Portuguese passes through
# localized_free_battle_button instead: the same free-looking yellow button (no gem, no green), the selected mode's
# tile, an unobstructed lobby, AND the OCR positively reading that language's Battle word (game_strings.BATTLE). A
# game in any other language still never passes; when its button word is positively another language's (or non-Latin
# text), autoplay names the language problem instead of "not ready".
LANGUAGE_MESSAGE=("Clash Royale's language is not supported for autoplay. Set it to English, Spanish, French, German or "
    'Portuguese in Clash Royale (Settings > Language), then check again.')
BUTTON_BODY_BOX=(385,1420,705,1585)
BUTTON_TEXT_BOX=(395,1440,695,1535)


def lobby_tile_score(mode,path):
    """The mode tile beside the Battle button only (no button text), so it does not depend on the game's language."""
    if mode=='current':
        best=0.
        for family in CURRENT_FAMILIES:
            try:best=max(best,lobby_tile_score(family,path))
            except (ValueError,OSError):pass      # a mode whose reference image is not on this PC
        return best
    if mode=='classic':return classic_lobby(path)
    if mode=='seasonal':return seasonal_lobby(path)
    if mode in ('ranked','classic_challenge','grand_challenge'):return tile_score(mode,path)
    raise ValueError('Unsupported lobby mode: '+mode)


def free_button_colours(path):
    """The free Battle button's look, whatever its word: a mostly yellow button with light text and no gem (green or
    pink/purple) anywhere on it. The paid Join entry is green and carries a gem price."""
    try:
        import numpy as np
    except ImportError:
        return False
    with open_image(path) as image:
        if image.size!=(1080,1920):return False
        rgb=image.convert('RGB')
        body=np.asarray(rgb.crop(BUTTON_BODY_BOX),dtype=np.int16)
        text=np.asarray(rgb.crop(BUTTON_TEXT_BOX),dtype=np.int16)
    r,g,b=body[...,0],body[...,1],body[...,2]
    yellow=float(((r>=220)&(g>=140)&(g<=215)&(b<=90)).mean())
    gem=float((((g>r+30)&(g>b+30))|((r>=150)&(b>=150)&(g<=120))).mean())
    white=float(((text[...,0]>=225)&(text[...,1]>=225)&(text[...,2]>=225)).mean())
    return yellow>=.5 and gem<.005 and .02<=white<=.4


# English words the main button (or a post-match / event-end button) can carry. A token that reads as one of these,
# even misread ("bottle" for Battle, "battieii" with icon noise), means the game is in English: never blame the language.
ENGLISH_BUTTON_WORDS=('battle','restart','retry','rejoin','join','rematch','continue','collect','claim','play','fight',
    'start','next','done','okay','ok','rewards','reward')
# The same buttons' words in the other supported languages (letters only): never blamed either.
SUPPORTED_BUTTON_WORDS=tuple(dict.fromkeys(gs.letters(w) for w in (gs.BATTLE_WORDS+gs.DAILY_BONUS_WORDS+gs.DISMISS_WORDS
    +gs.CLAIM_WORDS+gs.ENTRY_WORDS+gs.RESULT_OK_WORDS+gs.PLAY_AGAIN_WORDS)))
# The language is blamed only on a POSITIVE match: the Battle button's word in a language autoplay does not support
# (accents removed, as the OCR often drops them), or text in a non-Latin script. Anything else keeps the ordinary message.
LOCALIZED_BATTLE_WORDS=gs.UNSUPPORTED_BATTLE
# Paid or reward words a free Battle button never carries, in any supported language (letters only): any of these on
# the button means it is not the free Battle button.
NOT_BATTLE_WORDS=tuple(dict.fromkeys(('join','rejoin','restart','retry','enter','reenter','confirm','collect','claim')
    +tuple(gs.letters(w) for w in gs.ENTRY_WORDS+gs.CLAIM_WORDS+gs.UPGRADE_WORDS+gs.SPEND_WORDS+gs.GEMS)))


_BUTTON_OCR=None
_BUTTON_OCR_LOCK=threading.Lock()
_BUTTON_TOKENS_CACHE={}       # crop digest -> tokens: one lobby check can read the same frame's button twice
_BUTTON_TOKENS_CACHE_SIZE=8


def button_tokens(path):
    """The OCR's words on the Battle button: lower case, accents removed, letters only; [] when nothing is read and
    None when it cannot be read."""
    global _BUTTON_OCR
    try:
        import hashlib
        import numpy as np
        with open_image(path) as image:
            crop=np.ascontiguousarray(np.asarray(image.convert('RGB').crop(BUTTON_TEXT_BOX)))
        key=hashlib.blake2b(crop.tobytes(),digest_size=16).hexdigest()
        with _BUTTON_OCR_LOCK:
            cached=_BUTTON_TOKENS_CACHE.get(key)
            if cached is not None:return list(cached)
            if _BUTTON_OCR is None:
                from rapidocr_onnxruntime import RapidOCR
                _BUTTON_OCR=RapidOCR(intra_op_num_threads=1,inter_op_num_threads=1,use_cls=False)
            found,_=_BUTTON_OCR(crop,use_cls=False)
            tokens=[t for t in (normalize_button_word(str(item[1])) for item in (found or [])) if t]
            if len(_BUTTON_TOKENS_CACHE)>=_BUTTON_TOKENS_CACHE_SIZE:
                _BUTTON_TOKENS_CACHE.pop(next(iter(_BUTTON_TOKENS_CACHE)))
            _BUTTON_TOKENS_CACHE[key]=tuple(tokens)
    except Exception:
        return None
    return tokens


def normalize_button_word(text):
    """Letters only, lower case, accents removed ('Kämpfen' -> 'kampfen', 'ß' -> 'ss')."""
    return gs.letters(text)


def _partial_ratio(token,word):
    """How well word appears in token: the best ratio over token windows of the word's length (the whole token when
    it is shorter)."""
    import difflib
    if len(token)<=len(word):return difflib.SequenceMatcher(None,token,word).ratio()
    return max(difflib.SequenceMatcher(None,token[i:i+len(word)],word).ratio() for i in range(len(token)-len(word)+1))


def _non_latin(token):
    # CJK, kana, Hangul, Cyrillic, Greek, Arabic, Thai, ...: letters a Latin-only game (every supported language) never
    # shows. The OCR also turns icons into stray CJK letters ("口", "一"), so it takes at least two such letters, and
    # most of the token.
    other=sum(ord(ch)>=0x370 for ch in token)
    return other>=2 and other*2>len(token)


def _latin(token):
    return ''.join(ch for ch in token if ord(ch)<0x370)


def english_button_word(token):
    # The Latin letters only, so "battle" with a stray icon letter is still English. Short words (join, play, next, ...)
    # only as they are: fuzzy matching them finds them inside other languages' words.
    latin=_latin(token)
    return bool(latin) and any(word in latin or (len(word)>=5 and _partial_ratio(latin,word)>=.75)
                               for word in ENGLISH_BUTTON_WORDS)


def supported_button_word(token):
    """A button word of a supported language other than English (never blamed). Short words only as the whole token."""
    latin=_latin(token)
    return bool(latin) and any(latin==word or (len(word)>=7 and _partial_ratio(latin,word)>=.85)
                               for word in SUPPORTED_BUTTON_WORDS)


def localized_button_word(token):
    """A Battle word of a language autoplay does not support, or non-Latin text."""
    if _non_latin(token):return True
    if len(token)<4:return False
    # Short words (kamp, strid, bitwa, ...) only as the exact whole token, so they are never found in, or misread from,
    # English or supported words such as "stride", "strip" or "kampf". A misread short word keeps the old message.
    return any(token==word if len(word)<=6 else _partial_ratio(token,word)>=.85 for word in LOCALIZED_BATTLE_WORDS)


def button_language_is_unsupported(tokens):
    """True only when no token reads as an English or other supported-language button word and at least one is a known
    unsupported-language Battle word or non-Latin text. None (unreadable), no tokens, or anything doubtful gives False."""
    tokens=[t for t in (tokens or []) if len(t)>=2]       # one-letter tokens are OCR noise or split-off letters
    if not tokens:return False
    if any(english_button_word(t) or supported_button_word(t) for t in tokens):return False
    return any(localized_button_word(t) for t in tokens)


button_language_is_not_english=button_language_is_unsupported      # the earlier name


def _same_word(token,word):
    """The whole token is the word; a long word (7+ letters) may carry one OCR slip ('kampfcn', 'batalia')."""
    if token==word:return True
    if len(word)<7 or abs(len(token)-len(word))>1:return False
    import difflib
    return difflib.SequenceMatcher(None,token,word).ratio()>=.85


def localized_battle_word(tokens,mode='current'):
    """The supported language ('es', 'fr', 'de', 'pt') whose free Battle word the button's tokens show, or None. English
    is never answered here (its button is the reviewed images). A Join / Restart / Collect / Upgrade word of any
    supported language anywhere on the button, an English word, or nothing readable gives None. The Daily Bonus
    variant counts only in the challenge modes (and 'current', which plays them too), as for the English references."""
    tokens=[t for t in (tokens or []) if len(t)>=2]
    if not tokens:return None
    if any(t==word or (len(word)>=6 and word in t) for t in tokens for word in NOT_BATTLE_WORDS):return None
    def battle_language(token):
        # An exact word first ("batalha" is Portuguese, though one slip from the Spanish "batalla"), then one slip.
        for same in (lambda t,w:t==w,_same_word):
            found=next((language for language,words in gs.BATTLE.items() if any(same(token,w) for w in words)),None)
            if found is not None:return found
        return None
    # English goes through the reviewed images only ("combattre" reads close to "battle", so a supported Battle word
    # itself is not counted as English).
    if any(english_button_word(t) and battle_language(t) is None for t in tokens):return None
    for t in tokens:
        language=battle_language(t)
        if language is not None:return language
    if mode in ('classic_challenge','grand_challenge','current'):
        joined=''.join(tokens)
        for language,words in gs.DAILY_BONUS.items():
            if any(_same_word(joined,word) for word in words):return language
    return None


def localized_free_battle_button(mode,path):
    """True only when the selected mode's lobby is showing, unobstructed, with the free Battle button's look (yellow,
    light text, no gem, not green) and the OCR positively reads a supported language's Battle word on it. Any doubt
    (an unreadable or unknown word, a paid or reward word, an error) gives False: the lobby is not ready."""
    try:
        if not free_button_colours(path):return False
        if lobby_tile_score(mode,path)<LOBBY_MIN or not lobby_unobstructed(path):return False
        return localized_battle_word(button_tokens(path),mode) is not None
    except Exception:
        return False


def unsupported_language_battle_button(mode,path):
    """True only when the selected mode's lobby is showing, unobstructed, with a free-looking Battle button that fails
    both the English references and the supported languages' words, and whose word is positively an unsupported
    language's. Any doubt (an unreadable or unknown word, an English or supported word, an error) gives False, which
    keeps the ordinary message."""
    try:
        if not (free_button_colours(path) and battle_button_score(mode,path)<LOBBY_MIN
                and lobby_tile_score(mode,path)>=LOBBY_MIN and lobby_unobstructed(path)):
            return False
        return button_language_is_unsupported(button_tokens(path))
    except Exception:
        return False


non_english_battle_button=unsupported_language_battle_button        # the earlier name (setup_check, tests)


# Post-match trophy digits roll for about 2-4 s; a weak (lower-confidence) reading must hold this long.
WEAK_SETTLE_SECONDS=2.5
UNCHANGED_SETTLE_SECONDS=4.5  # post-match flying medal/trophy animation can start 1-3 s after lobby appears
TROPHY_SETTLE_TIMEOUT=15.   # room for the weak span on a slow PC
MEDAL_SETTLE_TIMEOUT=15.    # same: a weak medal read needs three frames spanning WEAK_SETTLE_SECONDS
MEDAL_UNREADABLE='Couldn’t read your medal count. Make the MuMu Player window larger and try again.'
# Reading failures of the medal count (not "banner not visible", stop or screen errors): shown as MEDAL_UNREADABLE.
MEDAL_READ_FAILURES=('Medal text uncertain','Medal text missing','Medal readings disagree','Medals readings disagree','Medals could not be verified')
PROMOTION_BOXES=((0,1775,1080,1920),(460,1380,620,1465))
LOBBY_TOOLBAR_BOX=(950,165,1030,270)
LOBBY_MENU_TIGHT=(950,175,1020,232)
LOBBY_MENU_SEARCH=(820,130,1065,420)


def lobby_unobstructed(path):
    # Correlation alone also matches dimmed controls behind reward overlays.
    # Require the reviewed menu's white bars to remain visible at normal brightness.
    import numpy as np
    with open_image(ROOT/'runtime/mode-reference/lobby-toolbar.png') as reference,open_image(path) as image:
        if image.size!=(1080,1920):return False
        ref_rgb=np.asarray(reference.convert('RGB'))
        img_rgb=np.asarray(image.convert('RGB'))
    x0,y0,x1,y1=LOBBY_TOOLBAR_BOX;pad=8
    ref_box=ref_rgb[y0:y1,x0:x1]
    mask=ref_box.min(axis=2)>=220
    dark_mask=ref_box.max(axis=2)<=130
    if mask.sum()<=100 or dark_mask.sum()<=100:return False
    wide_rgb=img_rgb[y0-pad:y1+pad,x0-pad:x1+pad]
    wide=wide_rgb.min(axis=2)>=180
    wide_dark=wide_rgb.max(axis=2)<=140
    # Fast path for MuMu 1080x1920 (and closely aligned captures).
    h,w=mask.shape
    if any(wide[dy:dy+h,dx:dx+w][mask].mean()>=.90 and wide_dark[dy:dy+h,dx:dx+w][dark_mask].mean()>=.70
           for dy in range(0,2*pad+1,2) for dx in range(0,2*pad+1,2)):
        return True
    # Official PC (e.g. Google Play Games 560x996) scales and shifts the top banner
    # vertically relative to MuMu DPI 270. Match BOTH the bright white hamburger bars
    # AND the dark navy gaps between them so neither dimmed overlays nor solid white
    # popups can false-pass.
    try:
        import cv2
    except ImportError:
        return False
    tx0,ty0,tx1,ty1=LOBBY_MENU_TIGHT
    tight=ref_rgb[ty0:ty1,tx0:tx1]
    t_white=(tight.min(axis=2)>=220).astype(np.float32)
    t_dark=(tight.max(axis=2)<=130).astype(np.float32)
    sx0,sy0,sx1,sy1=LOBBY_MENU_SEARCH
    search=img_rgb[sy0:sy1,sx0:sx1]
    img_white=(search.min(axis=2)>=180).astype(np.float32)
    img_dark=(search.max(axis=2)<=140).astype(np.float32)
    sh,sw=img_white.shape
    for scale in (1.0,0.9,1.15,1.30):
        nh=max(1,int(round(t_white.shape[0]*scale)))
        nw=max(1,int(round(t_white.shape[1]*scale)))
        if nh>sh or nw>sw:continue
        tw=t_white if scale==1.0 else cv2.resize(t_white,(nw,nh),interpolation=cv2.INTER_NEAREST)
        td=t_dark if scale==1.0 else cv2.resize(t_dark,(nw,nh),interpolation=cv2.INTER_NEAREST)
        w_sum=float(tw.sum());d_sum=float(td.sum())
        if w_sum<=50 or d_sum<=50:continue
        w_match=cv2.matchTemplate(img_white,tw,cv2.TM_CCORR)/w_sum
        d_match=cv2.matchTemplate(img_dark,td,cv2.TM_CCORR)/d_sum
        if bool(((w_match>=0.85)&(d_match>=0.70)).any()):
            return True
    return False

def ranked_promotion(path):
    # Reviewed road-screen footer AND its crown arch. An arbitrary blue OK
    # button (result, purchase, reward, etc.) is insufficient.
    reference=ROOT/'runtime/mode-reference/ranked-promotion.png'
    if not reference.exists() or image_score(reference,path,PROMOTION_BOXES[0])<.97:return False
    # The road scrolls during promotion. Its crown arch moves vertically;
    # the footer stays fixed. Match the arch along its fixed horizontal lane.
    import cv2
    import numpy as np
    with open_image(reference) as a,open_image(path) as b:
        arch=np.asarray(a.convert('RGB').crop(PROMOTION_BOXES[1]))
        lane=np.asarray(b.convert('RGB').crop((460,200,620,1680)))
    return float(cv2.matchTemplate(lane,arch,cv2.TM_CCOEFF_NORMED).max())>=.97


ROAD_CUP_BOX=(64,862,112,910)
ROAD_SIDE_BOX=(1000,250,1075,1500)


def road_background(image):
    # The road's blue diamond-tiled background, right of the reward tiles (which end near x=972). Clan chat
    # has the same OK footer and is blue too, but flat; the crown road is purple. Measured 2026-11-27: road
    # blue 0.92 to 0.99 and diagonal texture 1.06 to 1.17; clan chat texture 0.02 to 0.25; crown road blue 0.06.
    import numpy as np
    rgb=np.asarray(image.convert('RGB').crop(ROAD_SIDE_BOX)).astype(np.int16)
    blue=((rgb[...,2]>rgb[...,0]+40)&(rgb[...,2]>rgb[...,1]+10)&(rgb[...,2]>60)).mean()
    g=np.asarray(image.convert('L').crop(ROAD_SIDE_BOX)).astype(np.float32)
    texture=(np.abs(g[1:,1:]-g[:-1,:-1]).mean()+np.abs(g[1:,:-1]-g[:-1,1:]).mean())/2
    return blue>=.8 and texture>=.6


def trophy_road(path):
    # Trophy Road opens by itself when a match reaches a new road reward (a field report, 2026-11-27, 10,329 and
    # 10,924 trophies). Same fixed OK footer as the ranked road, plus either the road's trophy-cup badge
    # (it scrolls with the road: matched along the left lane) or the road's tiled background; the badge
    # alone failed when the player's avatar marker covered the cup. Collect is never pressed; only the OK.
    reference=ROOT/'runtime/mode-reference/trophy-road.png'
    if not reference.exists() or image_score(reference,path,PROMOTION_BOXES[0])<.97:return False
    import cv2
    import numpy as np
    with open_image(reference) as a,open_image(path) as b:
        cup=np.asarray(a.convert('RGB').crop(ROAD_CUP_BOX))
        lane=np.asarray(b.convert('RGB').crop((0,150,320,1770)))
        if road_background(b):return True
    return float(cv2.matchTemplate(lane,cup,cv2.TM_CCOEFF_NORMED).max())>=.90


def road_screen(mode,path):
    if mode in ('ranked','current') and ranked_promotion(path):return True
    # The Trophy Road also opens by itself after a challenge match (a road reward reached on the side), so it is
    # closed by its OK there too; only its OK is ever pressed.
    if mode in ('seasonal','current'):return trophy_road(path)
    if mode in ('classic_challenge','grand_challenge'):
        try:return trophy_road(path)
        except (OSError,ValueError):return False
    return False


def _noop_continue():
    return None


def _mouse_accepts_before_click(tap_fn):
    try:
        sig=inspect.signature(tap_fn)
    except (TypeError,ValueError):
        return False
    return any(name=='before_click' or p.kind==inspect.Parameter.VAR_KEYWORD for name,p in sig.parameters.items())


class Navigator:
    def __init__(self,device,mode,folder,stop,mouse=None,window_capture=None):
        self.device,self.mode,self.folder,self.stop,self.mouse=device,mode,folder,stop,mouse
        self.window_capture=window_capture
        self.guard=lambda:None
        self.before_match=lambda:None
        self.can_continue=_noop_continue
        self.on_match_attempt=lambda:None
        self._checking_continue=False
        self._record_attempt=False
        self._ocr_reader=None
        self._last_lobby_ok_at=None
        self._verified_lobby_once=None
        self.on_popup=lambda kind,**fields:None     # event log hook: popup_recognised / popup_closed / popup_unclosed
        self.on_screen=lambda **fields:None         # between-match screen telemetry (overlay_recovery.OverlayLadder)
    def _event_popup(self,frame):
        """Where the close X of a recognised full-screen event / news / promo pop-up is, or None. Sends no input."""
        try:
            from .between_matches import event_popup_target
            return event_popup_target(frame)
        except Exception:
            return None
    def _popup_event(self,kind,**fields):
        try:self.on_popup(kind,**fields)
        except Exception:pass
    def _popup_name(self,frame,target):
        """The pop-up's title for the log only (never used to decide a tap); None when it cannot be read."""
        try:
            from .between_matches import popup_title
            return popup_title(frame,target,self._get_ocr_reader())
        except Exception:
            return None
    def _get_ocr_reader(self):
        reader=getattr(self,'_ocr_reader',None)
        if reader is None:
            from rapidocr_onnxruntime import RapidOCR
            reader=RapidOCR(intra_op_num_threads=1,inter_op_num_threads=1,use_cls=False)
            self._ocr_reader=reader
        return reader
    def _clear_lobby(self):
        self._last_lobby_ok_at=None
        self._verified_lobby_once=None
    def _note_lobby_ok(self,path,*,reusable=False):
        now=time.monotonic()
        self._last_lobby_ok_at=now
        self._verified_lobby_once=(now,path) if reusable else None
    def _consume_verified_lobby(self,max_age=2.0):
        cached=getattr(self,'_verified_lobby_once',None)
        self._verified_lobby_once=None
        if not cached:
            return None
        ts,path=cached
        if time.monotonic()-ts<=max_age and Path(path).is_file():
            return path
        return None
    def capture(self,name):
        if self.stop():raise ValueError('Stop now requested')
        p=self.folder/(name+'.png')
        for attempt in range(2):
            try:
                if self.window_capture is not None:
                    # Overwritten navigation evidence: fast lossless compression (same pixels, ~3x quicker to
                    # write than the default level), and the checks reuse the captured pixels instead of the file.
                    record=self.window_capture.save_png(p,compress_level=1,keep_rgb=True)
                    rgb=record.get('rgb') if isinstance(record,dict) else None
                    if rgb is not None:remember_image(p,rgb)
                    else:forget_image(p)        # no pixels handed back: the file is decoded on demand
                    return p
                self.device.capture(p);forget_image(p);return p
            except (OSError,RuntimeError,ValueError,subprocess.TimeoutExpired) as err:
                if self.stop():raise ValueError('Stop now requested') from err
                msg=str(err).lower()
                if (attempt>0 or 'stop now requested' in msg or 'foreground' in msg
                        or 'endpoint changed' in msg):
                    raise
                self._sleep_interruptible(.25)
                if self.window_capture is not None and hasattr(self.window_capture,'calibrate'):
                    try:self.window_capture.calibrate()
                    except Exception:pass
                elif hasattr(self.device,'reconnect'):
                    try:self.device.reconnect()
                    except Exception:pass
                if self.stop():raise ValueError('Stop now requested')
    def recoverable_lobby_screen(self,name='start-recovery-check'):
        """True when the current screen is a known post-match/reward overlay that wait_for_lobby() clears."""
        p=self.capture(name)
        if road_screen(self.mode,p):
            return True
        chest=lucky_chest_scene(p)
        if chest=='chest':
            return True
        if chest=='reward':
            raise ValueError('Finish opening the Lucky Chest in MuMu, then restart autoplay.')
        if self._event_popup(p) is not None:
            return True
        # A badge / medal / mastery celebration or a reward reveal left on screen: the lobby wait taps it through.
        if celebration_scene(p) or reward_reveal_scene(p):
            return True
        if self.mode in ('classic_challenge','grand_challenge'):
            try:
                from .screen_kind import challenge_tooltip
                with open_image(p) as img:
                    if challenge_tooltip(img.convert('RGB')):return True
            except Exception:
                pass
        # Any other overlay over the game (its main screen's menu is dimmed or hidden): the lobby wait's bounded
        # recovery ladder handles it (it never taps a shop or purchase screen). The game's own main screens (any tab,
        # another mode) and a battle are left alone, as before.
        return self._overlay_frame(p)
    def _overlay_frame(self,p):
        """True when something covers the game's main screen (not the main screen itself, not a battle, not a blank
        or loading frame). Sends no input; any doubt is False."""
        try:
            from .overlay_recovery import game_main_screen
            if game_main_screen(p):return False      # any main tab (Battle, Cards, Shop, Clan, Events)
            from .attachment_watch import battle_hud
            if battle_hud(p):return False
            from .overlay_recovery import blank_frame
            with open_image(p) as img:
                if img.size!=(1080,1920):return False
                return not blank_frame(img.convert('RGB'))
        except Exception:
            return False
    def _foreground_ok(self):
        if self.mouse is not None and not getattr(self.device,'require_adb',True):
            try:
                self.mouse.verify_ready()
                return True
            except Exception:
                return False
        return self.device.foreground_package()==PACKAGE
    def check_lobby(self,path):
        from .navigation import lobby_score
        if lobby_score(self.mode,path)<LOBBY_MIN:
            self._clear_lobby()
            if unsupported_language_battle_button(self.mode,path):raise ValueError(LANGUAGE_MESSAGE)
            raise ValueError('Selected mode lobby is not visible. Autoplay stopped.')
        if battle_button_score(self.mode,path)<LOBBY_MIN:
            self._clear_lobby()
            if unsupported_language_battle_button(self.mode,path):raise ValueError(LANGUAGE_MESSAGE)
            raise ValueError('Battle button is not ready. No entry fee or reward button will be pressed.')
        if not lobby_unobstructed(path):
            self._clear_lobby()
            raise ValueError('A game overlay is covering the lobby. Finish its rewards before matchmaking.')
    def battle_in_progress(self):
        """True when a battle is already on screen (two settled frames showing the arena's purple elixir bar and
        no lobby), so a session started now joins it instead of waiting for a lobby. Sends no input."""
        from .attachment_watch import battle_hud
        for attempt in range(2):
            path=self.capture('join-check')
            try:
                self.check_lobby(path)
                self._note_lobby_ok(path,reusable=True)
                return False       # the lobby is showing
            except ValueError:
                if self.stop():raise
            if not battle_hud(path):return False
            if attempt==0:time.sleep(.3)
        return True
    def lobby(self,name='lobby',recover_road=False,recover=None):
        if self.stop():raise ValueError('Stop now requested')
        if recover is not None:recover_road=recover
        cached=self._consume_verified_lobby()
        if cached is not None:
            return cached
        p=self.capture(name)
        try:
            self.check_lobby(p)
        except ValueError:
            # recover (recover_road): a road reward can open the Trophy Road (or the ranked promotion) by itself
            # several seconds after the lobby was verified, e.g. during the turn wait before the next Battle (a field
            # report, 2026-12-04), and the game shows badge, medal, level-up and mastery pop-ups after landing on the
            # lobby too. Any of these, and any other overlay over the game, goes through wait_for_lobby: its settled,
            # verified taps, its bounded recovery ladder for unknown screens (never a tap on a shop or purchase
            # screen) and its two-frame lobby check. The game's own main screen without the selected lobby (another
            # mode or tab, a paid event button) stops as before. Callers that must send no input leave it off.
            if self.stop() or not recover_road:raise
            try:road=road_screen(self.mode,p)
            except Exception:road=False
            if not road:road=self._event_popup(p) is not None     # an event pop-up is closed by the same wait
            if not road:
                try:road=celebration_scene(p) or reward_reveal_scene(p) or self._overlay_frame(p)
                except Exception:road=False
            if not road:raise
            self._wait_phase='pre_battle'
            try:self.wait_for_lobby()
            finally:self._wait_phase=None
            cached=self._consume_verified_lobby()
            if cached is not None:
                return cached
            p=self.capture(name);self.check_lobby(p)
        self._note_lobby_ok(p);return p
    def _sleep_interruptible(self,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            if self.stop():raise ValueError('Stop now requested')
            time.sleep(min(.1,max(0.,end-time.monotonic())))
        if self.stop():raise ValueError('Stop now requested')
    def _still_in_lobby(self,name):
        p=self.capture(name)
        try:
            self.check_lobby(p)
            return True
        except ValueError:
            if self.stop():raise
            return False
    def _human_menu_pause(self,lo,hi):
        glide=getattr(self.mouse,'glide_seconds',0)
        rng=getattr(self.mouse,'rng',None)
        if self.mouse is not None and isinstance(glide,(int,float)) and glide>0 and rng is not None:
            self._sleep_interruptible(rng.uniform(lo,hi))
    def start_battle(self):
        self.lobby('before-battle',recover_road=True)
        self._human_menu_pause(.15,.45)
        self.before_match()
        # Revalidate the unobstructed lobby on a fresh frame after any blocking checks in
        # before_match(), before recording the match attempt or sending the Battle tap.
        self._clear_lobby()
        self.lobby('before-battle-confirm',recover_road=True)
        self.can_continue()
        self._match_tap('540','1500',record_attempt=True)
        if self.mouse is None:
            return
        # On Windows mouse control, an unfocused MuMu window can consume the first Battle click
        # on WM_MOUSEACTIVATE instead of forwarding it to Clash Royale. Verify the lobby actually
        # exited; if two consecutive captures still show the exact unobstructed lobby, send at
        # most one bounded retry tap (without double-counting match attempts).
        self._sleep_interruptible(.35)
        if not self._still_in_lobby('after-battle-check-0'):
            return
        self._sleep_interruptible(.50)
        if not self._still_in_lobby('after-battle-check-1'):
            return
        self.before_match()
        if not self._still_in_lobby('after-battle-confirm'):
            return
        self.can_continue()
        self._match_tap('540','1500')
    def _match_tap(self,x,y,*,record_attempt=False):
        if getattr(self.tap,'__func__',None) is not Navigator.tap:
            if record_attempt:
                self.on_match_attempt()
            self.tap(x,y)
            return
        self._checking_continue=True
        self._record_attempt=bool(record_attempt)
        try:
            self.tap(x,y)
        finally:
            self._checking_continue=False
            self._record_attempt=False
    def queue_tap(self,x,y):
        self.before_match()
        self._match_tap(x,y,record_attempt=True)
    def _result_emote_panel_visible(self,p):
        """True when p is a verified battle result screen with the post-match emote drawer open."""
        from .emote_ui import result_emote_panel_open
        import numpy as np
        try:
            with open_image(p) as im:
                im_rgb=im.convert('RGB')
        except (OSError,ValueError):
            return False
        return bool(_result_screen_banners(im_rgb) and result_emote_panel_open(np.asarray(im_rgb)))
    def _dismiss_result_emote_panel(self,p):
        """Close a verified open quick-chat emote drawer ONLY on a verified battle result screen."""
        from .emote_ui import POST_MATCH_DISMISS_POINT
        if not self._result_emote_panel_visible(p):
            return False
        self.tap(str(POST_MATCH_DISMISS_POINT[0]),str(POST_MATCH_DISMISS_POINT[1]))
        return True
    def start_again(self,on_verified,wait_seconds=6.0):
        if self.mode not in ('ranked','seasonal'):return False
        from .between_matches import controls_match
        # Wait briefly while the end-of-match screen finishes animating in, then require
        # two consecutive fresh frames of BOTH Play Again and OK at normal brightness.
        # An absent or disappearing button falls back before sending any input; uncertain
        # input is never retried or followed by another matchmaking button.
        deadline=time.monotonic()+max(0.,float(wait_seconds))
        matched=0
        attempt=0
        emote_dismissed=0
        last_emote_dismiss=-100.
        while True:
            p=self.capture('before-play-again-'+str(attempt))
            attempt+=1
            if controls_match('play-again',p):
                matched+=1
                if matched>=2:break
                self._sleep_interruptible(.10)
                continue
            if matched>0:return False
            if time.monotonic()>=deadline:return False
            if emote_dismissed<2 and time.monotonic()-last_emote_dismiss>=.6 and self._dismiss_result_emote_panel(p):
                emote_dismissed+=1
                last_emote_dismiss=time.monotonic()
                self._sleep_interruptible(.25)
                continue
            self._sleep_interruptible(.10)
        self._human_menu_pause(.12,.38)
        self.before_match()
        if not controls_match('play-again',self.capture('before-play-again-confirm')):
            return False
        on_verified()
        self.before_match()
        if not controls_match('play-again',self.capture('before-play-again-tap')):
            return False
        self.can_continue()
        self._match_tap('370','1750',record_attempt=True)
        return True
    def tap(self,x,y):
        if self.stop() or not self._foreground_ok():raise ValueError('Stopped or game lost foreground')
        self.guard()
        check_continue=bool(getattr(self,'_checking_continue',False))
        record_attempt=bool(getattr(self,'_record_attempt',False))
        if check_continue:
            self.can_continue()
        self._clear_lobby()
        if self.mouse is not None:
            from .mouse_input import MouseController
            if isinstance(self.mouse,MouseController) and (check_continue or record_attempt):
                def _before_click():
                    if check_continue:
                        self.can_continue()
                    if record_attempt:
                        self.on_match_attempt()
                self.mouse.tap(x,y,before_click=_before_click)
                return
            if record_attempt:
                self.on_match_attempt()
            if check_continue and self.can_continue is not _noop_continue and _mouse_accepts_before_click(self.mouse.tap):
                self.mouse.tap(x,y,before_click=self.can_continue)
                return
            self.mouse.tap(x,y)
            return
        if record_attempt:
            self.on_match_attempt()
        self.device.call('shell','input','tap',x,y)
    def swipe(self,x1,y1,x2,y2,duration_ms=550):
        if self.stop() or not self._foreground_ok():raise ValueError('Stopped or game lost foreground')
        self.guard()
        self._clear_lobby()
        if self.mouse is not None:
            self.mouse.swipe(x1,y1,x2,y2,duration_ms)
            return
        self.device.call('shell','input','swipe',str(x1),str(y1),str(x2),str(y2),str(duration_ms))
    def _result_ok(self,p):
        """Where the result screen's OK button is in frame p, or None."""
        classic_result=(ROOT/'runtime/classic-free-result.png',(470,1665,610,1710),(470,1665,610,1710),('540','1680'))
        challenge_result=(ROOT/'runtime/challenge-minion-001/final-result-screen.png',(470,1665,610,1710),(470,1665,610,1710),('540','1680'))
        ranked_result=(ROOT/'runtime/ranked-minion-001/final-result-screen.png',(575,1685,845,1810),(640,1725,780,1770),('710','1750'))
        ranked_face_result=(ROOT/'runtime/ranked-minion-001/final-result-screen.png',(640,1725,780,1770),(640,1725,780,1770),('710','1750'))
        if self.mode=='classic':
            screens=[classic_result,challenge_result,ranked_result,ranked_face_result]
        elif self.mode in ('classic_challenge','grand_challenge'):
            screens=[challenge_result,classic_result,ranked_result,ranked_face_result]
        else:
            screens=[ranked_result,ranked_face_result,challenge_result,classic_result]
        # Only the OK button's face is compared: the reward banner/arena behind it changes every game.
        # Match tolerantly and verify Clash Royale's bright white-on-blue OK face strictly at the matched offset.
        for reference,box,face_box,where in screens:
            hit=_matched_ok_target(reference,p,box,face_box,where)
            if hit is not None:
                return hit
        # Bounded lower-band fallbacks for shifted single-OK (center) or Play-Again + OK (right)
        # layouts outside the ±24 px fast-path window across all modes.
        fallback_searches=[
            (challenge_result,RESULT_OK_SEARCH_BOX),
            (classic_result,RESULT_OK_SEARCH_BOX),
            (ranked_face_result,RESULT_OK_RIGHT_SEARCH_BOX),
        ]
        if self.mode not in ('classic','classic_challenge','grand_challenge'):
            fallback_searches=[
                (ranked_face_result,RESULT_OK_RIGHT_SEARCH_BOX),
                (challenge_result,RESULT_OK_SEARCH_BOX),
                (classic_result,RESULT_OK_SEARCH_BOX),
            ]
        for (reference,box,face_box,where),sbox in fallback_searches:
            hit=_matched_ok_target(reference,p,box,face_box,where,search_box=sbox)
            if hit is not None:
                return hit
        # A game in another supported language: the OK button's own word, read by OCR (English stays image-only).
        return localized_result_ok(p,self._get_ocr_reader)
    def result_visible(self,wait_seconds=2.5):
        """Is a verified battle result screen showing (OK visible or covered by the post-match emote drawer)?"""
        deadline=time.monotonic()+max(0.,float(wait_seconds))
        attempt=0
        while True:
            if self.stop():
                return False
            p=self.capture('result-check' if attempt==0 else f'result-check-{attempt}')
            attempt+=1
            if self._result_ok(p) is not None or self._result_emote_panel_visible(p):
                self._clear_lobby()
                return True
            remaining=deadline-time.monotonic()
            if remaining<=0:
                return False
            end=time.monotonic()+min(.25,remaining)
            while time.monotonic()<end:
                if self.stop():
                    return False
                time.sleep(min(.1,max(0.,end-time.monotonic())))
    def return_home(self,require_lobby=True):
        deadline=time.monotonic()+25
        already_home=0
        already_post_match=0
        emote_dismissed=0
        last_emote_dismiss=-100.
        while True:
            now=time.monotonic()
            if now>=deadline:
                raise ValueError('Result OK button could not be verified; no menu click sent.')
            if self.stop():raise ValueError('Stop now requested')
            p=self.capture('result-visible')
            target=self._result_ok(p)
            if target is not None:
                self.tap(*target)
                break
            if (emote_dismissed<2
                    and (emote_dismissed==0 or time.monotonic()-last_emote_dismiss>=.6)
                    and self._dismiss_result_emote_panel(p)):
                emote_dismissed+=1
                last_emote_dismiss=time.monotonic()
                already_home=0
                already_post_match=0
                self._sleep_interruptible(.25)
                continue
            if require_lobby:
                # If the user already tapped OK (or returned to the Clash Home screen, or a
                # Trophy Road / Ranked Promotion / Lucky Chest screen appeared), recognize two
                # consecutive settled frames and hand off cleanly instead of timing out on OK.
                try:
                    self.check_lobby(p)
                    already_home+=1
                    already_post_match=0
                    if already_home>=2:
                        self._note_lobby_ok(p,reusable=True)
                        return
                    time.sleep(.12)
                    continue
                except ValueError:
                    if self.stop():raise
                    already_home=0
                if (road_screen(self.mode,p) or lucky_chest_scene(p)=='chest' or self._event_popup(p) is not None
                        or celebration_scene(p)):
                    already_post_match+=1
                    if already_post_match>=2:
                        self.wait_for_lobby()
                        return
                    time.sleep(.12)
                    continue
                already_post_match=0
            time.sleep(.12)
        if not require_lobby:return
        # On Windows mouse / cursor-free control, an unfocused MuMu window or a sliding result
        # animation can swallow the first OK click. If two consecutive captures still show a
        # verified OK button, send at most one bounded retry tap before waiting for the lobby.
        if self.mouse is not None:
            self._sleep_interruptible(.35)
            retry_target=self._result_ok(self.capture('after-result-ok-0'))
            if retry_target is not None:
                self._sleep_interruptible(.45)
                retry_target2=self._result_ok(self.capture('after-result-ok-1'))
                if retry_target2 is not None:
                    self.tap(*retry_target2)
        self.wait_for_lobby()
    def wait_for_lobby(self,also_done=None,opened=False,phase=None,entry_page_ok=None):
        # also_done: an extra settled screen that ends the wait (a challenge's own Join / Collect page at a run's end),
        # seen on two consecutive frames; returns 'other' then. opened: the caller's own tap (a result OK or a Collect)
        # has just opened a chest, so a reward reveal may be tapped through from the first frame.
        # phase: where this wait runs, for telemetry (post_match / pre_battle / session_start / challenge_run_end).
        # entry_page_ok: the challenge's own Join / Restart page with its fee is an expected screen here (the run end),
        # not an unauthorised entry; the ladder still never presses it.
        # A screen none of the recognisers below knows, seen for UNKNOWN_SETTLE_SECONDS, gets one step of the bounded
        # recovery ladder (live_client/overlay_recovery.py) at a time: shop and purchase screens stop at once with
        # nothing pressed; known rewards and dismissable pop-ups get their proved tap; anything else a checked-empty
        # neutral tap or the Android Back key, at most LADDER_ATTEMPTS times; then a clear stop with a saved frame.
        from .overlay_recovery import LADDER_SECONDS,UNKNOWN_SETTLE_SECONDS,OverlayLadder
        # A wait with also_done is a challenge run end's sweep (its own Join page is expected there).
        if phase is None:phase=getattr(self,'_wait_phase',None) or ('challenge_run_end' if also_done is not None else 'post_match')
        if entry_page_ok is None:entry_page_ok=also_done is not None
        ladder=None;ladder_main=False;unknown_since=None
        deadline=time.monotonic()+LOBBY_WAIT_SECONDS
        chest_taps=0;chest_started=0
        tooltip_taps=0
        in_chest=False        # the last tap opened a chest or a reward, and no lobby or road screen came since
        backdrop=None         # the plain sides of the last chest frame tapped, to know its starless reveal
        last_scene=None
        promotion_dismissed=False
        previous_scene=None
        # A full-screen event / news / promo pop-up (see between_matches.event_popup_target): closed only by tapping its
        # recognised red close X, after two settled frames agree on it, with bounded taps and time. The lobby is then
        # confirmed by the usual two settled frames. Anything else on the screen gets no tap.
        popup_started=None;popup_taps=0;popup_name=None;popup_named=False;popup_seen_last=False;popup_spot=None
        celebration_started=None;celebration_taps=0;celebration_seen_last=False;celebration_chests=0
        if opened:in_chest=True
        while True:
            loop_now=time.monotonic()
            if loop_now>=deadline:break
            p=self.capture('home-after')
            celebration_seen_last=False    # set again below only while this frame shows the celebration
            # Set again at the bottom only while frames keep reaching it unrecognised and untapped.
            was_unknown_since=unknown_since;unknown_since=None
            try:
                self.check_lobby(p)
                in_chest=False;backdrop=None;popup_seen_last=False
                now=time.monotonic()
                # A single transitional lobby frame is insufficient. If an unobstructed lobby was
                # already verified >=150 ms ago (with no chest/road/tooltip activity since), this fresh
                # frame completes the two-frame confirmation immediately.
                last_ok=getattr(self,'_last_lobby_ok_at',None)
                if previous_scene=='lobby' or (
                    previous_scene is None and chest_taps==0 and not promotion_dismissed and tooltip_taps==0
                    and celebration_taps==0 and ladder is None
                    and last_ok is not None and 0.15<=now-last_ok<=3.0
                ):
                    self._note_lobby_ok(p,reusable=True)
                    if popup_started is not None:
                        self._popup_event('popup_closed',popup=popup_name,attempts=popup_taps,seconds=round(now-popup_started,1))
                    if ladder is not None:ladder.cleared()
                    return
                self._note_lobby_ok(p)
                previous_scene='lobby'
                time.sleep(.12)
                continue
            except ValueError:
                if self.stop():raise
                self._clear_lobby()
                popup_seen_last=False
            if also_done is not None and also_done(p):
                in_chest=False
                if previous_scene=='also_done':return 'other'
                previous_scene='also_done'
                time.sleep(.12)
                continue
            if self.mode in ('classic_challenge','grand_challenge') and tooltip_taps<2:
                try:
                    from .challenge_control import tooltip_dismiss_point
                    from .screen_kind import challenge_tooltip
                    with open_image(p) as img:
                        rgb_img=img.convert('RGB')
                        dismiss_at=tooltip_dismiss_point(rgb_img) if challenge_tooltip(rgb_img) else None
                except Exception:
                    dismiss_at=None
                if dismiss_at is not None:
                    if previous_scene=='tooltip':
                        self.tap(*dismiss_at)
                        tooltip_taps+=1
                        previous_scene=None
                        time.sleep(.45)
                        continue
                    previous_scene='tooltip'
                    time.sleep(.20)
                    continue
            if road_screen(self.mode,p):
                in_chest=False;backdrop=None
                # Confirm a settled screen twice, then dismiss once. Do not
                # retry an uncertain tap or press the road's Claim/Next controls.
                if previous_scene=='promotion' and not promotion_dismissed:
                    self.tap('540','1845')
                    promotion_dismissed=True
                    previous_scene=None
                    time.sleep(.50)
                    continue
                previous_scene='promotion'
                time.sleep(.20)
                continue
            popup=self._event_popup(p)
            if popup is not None:
                in_chest=False;backdrop=None;popup_seen_last=True
                now=time.monotonic()
                if popup_started is None:
                    popup_started=now
                    self._popup_event('popup_recognised',x=popup[0],y=popup[1])
                    deadline=max(deadline,now+POPUP_TOTAL_SECONDS)
                if (previous_scene=='popup' and popup_spot is not None
                        and abs(popup[0]-popup_spot[0])<=POPUP_SAME_SPOT and abs(popup[1]-popup_spot[1])<=POPUP_SAME_SPOT):
                    if popup_taps>=POPUP_TAP_LIMIT or now-popup_started>=POPUP_TOTAL_SECONDS:break
                    self.tap(str(popup[0]),str(popup[1]))       # the recognised close X, nothing else
                    popup_taps+=1
                    previous_scene=None;popup_spot=None
                    # The title is only for the log: read it after the tap, from the frame still on disk, so it never
                    # delays the close.
                    if not popup_named:popup_named=True;popup_name=self._popup_name(p,popup)    # one try only
                    self._sleep_interruptible(POPUP_RETRY_PAUSE)
                    continue
                previous_scene='popup';popup_spot=popup
                time.sleep(.20)
                continue
            popup_seen_last=False
            if celebration_scene(p):
                # in_chest and backdrop are left as they are: a chest sequence may carry on after the celebration.
                celebration_seen_last=True
                now=time.monotonic()
                # The time window runs per celebration: it starts again when chest taps came since the last one (a
                # badge, then a chest sequence, then the reward screen). The tap limit counts for the whole wait.
                if celebration_started is None or chest_taps!=celebration_chests:
                    celebration_started=now;celebration_chests=chest_taps
                    deadline=max(deadline,now+CELEBRATION_TOTAL_SECONDS)
                if previous_scene=='celebration':
                    if celebration_taps>=CELEBRATION_TAP_LIMIT or now-celebration_started>=CELEBRATION_TOTAL_SECONDS:break
                    # The same backdrop and glow could frame an offer: no tap at all when OCR finds a shop, price or
                    # purchase cue on it (the stop saves the frame).
                    if not self._refuse_spend_screen(p,phase):
                        previous_scene=None;time.sleep(.3);continue   # no words read: no tap on this frame
                    # The read took a moment: the celebration must still be up, by pixels, right before the tap.
                    if not self._celebration_still_up():
                        previous_scene=None;continue
                    self.tap(*CELEBRATION_TAP_POINT)
                    celebration_taps+=1
                    self._celebration_event(phase,celebration_taps)
                    previous_scene=None
                    self._sleep_interruptible(CELEBRATION_TAP_PAUSE)
                    continue
                previous_scene='celebration'
                time.sleep(.20)
                continue
            scene=lucky_chest_scene(p)
            # A reveal without stars (evolution shards): only straight after a chest or reward tap, on the old
            # purple backdrop or on the very backdrop of the chest this controller just tapped.
            # The card reveal on the plain deep-blue backdrop after a challenge Collect (a field report) too.
            if scene is None and in_chest and (reward_backdrop(p) or same_backdrop(p,backdrop) or reward_reveal_scene(p)):scene='reward'
            last_scene=scene
            # Two consecutive captures confirm the first chest page. The reward reveal is
            # actionable only after this controller has opened the earned chest. Once the
            # sequence has started, one recognised frame is enough, so the remaining chests
            # (a challenge can pay several) are tapped through at a quick, steady pace.
            if scene and (scene==previous_scene or in_chest) and (scene=='chest' or in_chest):
                if chest_taps>=CHEST_TAP_LIMIT:break
                now=time.monotonic()
                if not chest_taps:chest_started=now
                # Each tap earns more time; the whole sequence is capped.
                deadline=min(now+CHEST_IDLE_SECONDS,chest_started+CHEST_TOTAL_SECONDS)
                if scene=='chest':
                    seen=chest_backdrop(p)
                    if seen is not None:backdrop=seen
                self.tap('540','960')
                chest_taps+=1;in_chest=True
                previous_scene=None
                time.sleep(CHEST_TAP_PAUSE)
                continue
            previous_scene=scene
            # Nothing above recognised or tapped this frame.
            unknown_since=was_unknown_since if was_unknown_since is not None else loop_now
            if not ladder_main and loop_now-unknown_since>=UNKNOWN_SETTLE_SECONDS:
                if ladder is None:ladder=OverlayLadder(self,phase,entry_allowed=entry_page_ok)
                result=self._ladder_step(ladder,p)     # raises on a shop / purchase screen
                if result=='spent':break               # the stop below (the pop-up, celebration and chest messages first)
                if result=='main_screen':ladder_main=True
                unknown_since=None;previous_scene=None
                # Room for the next step (the ladder's own caps end it).
                deadline=max(deadline,min(time.monotonic()+UNKNOWN_SETTLE_SECONDS+10,ladder.started+LADDER_SECONDS+15))
                continue
            time.sleep(.12)
        if popup_started is not None and popup_seen_last:
            # The last frame still showed the pop-up: say so (and which one) instead of the generic lobby timeout.
            seconds=round(time.monotonic()-popup_started,1)
            self._popup_event('popup_unclosed',popup=popup_name,attempts=popup_taps,seconds=seconds)
            raise PopupUnclosedError(attempts=popup_taps,popup=popup_name,seconds=seconds)
        if celebration_started is not None and celebration_seen_last:
            # The last frame still showed the celebration: say a pop-up is covering the game, never the chest message.
            seconds=round(time.monotonic()-celebration_started,1)
            self._popup_event('popup_unclosed',popup='celebration',attempts=celebration_taps,seconds=seconds)
            raise PopupUnclosedError(attempts=celebration_taps,popup='celebration',seconds=seconds)
        if chest_taps:
            self._note_chest_stop(p,chest_taps,chest_started,last_scene)
            raise ValueError('Finish opening the Lucky Chest in MuMu, then restart autoplay.')
        if ladder is not None and ladder.attempts and not ladder_main:
            ladder.give_up(p)                    # the frame and what was seen are saved; raises the clear stop (when it read any)
        frames=self._lobby_without_free_battle(p)
        if frames:raise ValueError(self._no_free_battle_message(frames))
        raise ValueError('The game did not return to the selected lobby after the match.')
    def _refuse_spend_screen(self,p,phase):
        """Raises the shop / purchase stop (nothing pressed, frame saved) when OCR finds a spend cue on frame p. Returns
        True when the tap may go ahead: no cue in the words read, or no OCR reader on this machine at all (the earlier
        pixel-only behaviour). False when a reader exists but read no words (an empty or failed read): no tap now."""
        from .overlay_recovery import SPEND_MESSAGE,OverlayLadder
        from .screen_kind import ScreenKind,SPEND_DANGER,spend_reason
        ladder=OverlayLadder(self,phase)
        if ladder.ocr() is None:return not ladder.ocr_failed     # a reader that failed to start reads nothing
        tokens=ladder.tokens(p)
        if tokens is None:return False
        try:
            with open_image(p) as img:image=img.convert('RGB')
        except (OSError,ValueError):image=None
        reason=spend_reason(tokens,image)
        if reason:
            ladder.attempts=1
            ladder.stop(p,ScreenKind(SPEND_DANGER,reason,None,reason),tokens,SPEND_MESSAGE,'spend:'+reason)
        from .overlay_recovery import words_enough
        return words_enough(tokens)                 # a partial read (a stray digit) allows no tap
    def _celebration_still_up(self):
        """A fresh capture, pixels only: the celebration is still showing and the game's main screen is not."""
        try:
            from .overlay_recovery import game_main_screen
            fresh=self.capture('celebration-press')
            return bool(celebration_scene(fresh)) and not game_main_screen(fresh)
        except Exception:
            return False
    def _celebration_event(self,phase,taps):
        """Between-match telemetry for a celebration tap (kinds and counts only)."""
        try:
            from .overlay_recovery import OverlayLadder
            from .screen_kind import KNOWN_DISMISS,ScreenKind
            ladder=OverlayLadder(self,phase);ladder.attempts=taps
            ladder.emit(ScreenKind(KNOWN_DISMISS,'celebration',CELEBRATION_TAP_POINT,'celebration'),'tap_center','seen')
        except Exception:
            pass
    def _ladder_step(self,ladder,p):
        """One recovery-ladder step. An unauthorised entry fee on the game's main screen keeps the no-free-Battle
        message (the frame is saved too)."""
        from .overlay_recovery import OverlayStopError
        try:
            return ladder.step(p)
        except OverlayStopError as stop:
            if stop.reason=='spend:entry_fee':
                frames=self._lobby_without_free_battle(p)
                if frames:raise ValueError(self._no_free_battle_message(frames)) from stop
            raise
    def _no_free_battle_message(self,frames):
        # Both settled frames must positively show an unsupported language's Battle word; anything else (an ended event's
        # Restart, an English or supported-language word, an unreadable word) keeps the no-free-Battle message.
        if frames and all(unsupported_language_battle_button(self.mode,f) for f in frames):return LANGUAGE_MESSAGE
        return NO_FREE_BATTLE_MESSAGE
    def _lobby_without_free_battle(self,last_frame):
        """The two settled frames (truthy) when the wait ran out on the game's own Battle screen (unobstructed, menu bars at full brightness)
        whose only main button is not a free Battle button of any known mode: an event run that has ended offers
        a paid Restart or Join instead. Two settled frames must agree. Sends no input; any doubt keeps the
        generic timeout."""
        try:
            frames=[last_frame]
            time.sleep(.3)
            if self.stop():raise ValueError('Stop now requested')
            frames.append(self.capture('home-after-final'))
            return frames if all(lobby_unobstructed(f) and battle_button_score('current',f)<LOBBY_MIN for f in frames) else []
        except (OSError,ValueError,RuntimeError,TypeError):
            if self.stop():raise ValueError('Stop now requested')
            return []
    def _note_chest_stop(self,frame,taps,started,scene):
        # Private diagnostics beside the session's other captures: how far the chest sequence got.
        try:
            folder=Path(self.folder)
            note={'taps':taps,'seconds':round(time.monotonic()-started,1),'last_scene':scene,
                  'limit':'taps' if taps>=CHEST_TAP_LIMIT else
                           'total' if time.monotonic()>=started+CHEST_TOTAL_SECONDS else 'idle'}
            (folder/'lucky-chest-stop.json').write_text(json.dumps(note),encoding='utf-8')
            if frame is not None and Path(frame).is_file():shutil.copyfile(frame,folder/'lucky-chest-stop.png')
        except Exception:
            pass
    def _read_settled_rating(self,kind,read_frame,timeout=10.,settle_pause=.45,single_strong=False,expect_change_from=None,unchanged_wait=UNCHANGED_SETTLE_SECONDS,stale_reference=False):
        # Post-match medal/trophy gain animations fly icons across the badge and roll the digits
        # for ~2-4 s after returning to the lobby. Wait until two consecutive readings separated
        # by settle_pause both succeed and agree before returning the settled rating.
        # read_frame returns the value, or a dict with value and strong: a weak (lower-confidence)
        # reading needs a third agreeing frame and its run must span WEAK_SETTLE_SECONDS, so a
        # paused digit roll cannot pass on three quick frames.
        # When expect_change_from is given (a post-match return after a win or loss), do not accept
        # two quick readings of the pre-match value before the flying animation starts: wait until
        # the counter changes and settles, or remains equal for unchanged_wait seconds (e.g. a
        # trophy gate floor where a loss does not change the count).
        # When stale_reference=True the true pre-match count is unknown (a Play Again chain skipped the
        # lobby), so any value, changed or not, must hold for unchanged_wait seconds before it is accepted.
        # When single_strong=True (initial pre-match lobby with no digit-roll animation and no
        # rating stop limit), one strong reading on a verified lobby frame returns immediately.
        deadline=time.monotonic()+timeout
        previous=None
        agreeing=0
        run_started=0.
        all_strong=True
        last_error=None
        slot=0
        road_cleared=False
        while True:
            if self.stop():raise ValueError('Stop now requested')
            try:
                # The settle span runs from after the run's first screenshot to before this one, so slow
                # capture checks or OCR never count as settle time.
                before=time.monotonic()
                p=self.lobby(f'{kind}-{slot}')
                after=time.monotonic()
                reading=read_frame(p)
                value,strong=(reading['value'],reading.get('strong',True)) if isinstance(reading,dict) else (reading,True)
                must_hold=stale_reference or (expect_change_from is not None and value==expect_change_from)
                if single_strong and strong and not must_hold:
                    return value
                if previous is not None and value==previous:
                    agreeing+=1;all_strong=all_strong and strong
                else:
                    agreeing=1;all_strong=strong;run_started=after
                if must_hold:
                    need_span=unchanged_wait if all_strong else max(WEAK_SETTLE_SECONDS,unchanged_wait)
                    need_frames=2 if all_strong else 3
                    if agreeing>=need_frames and before-run_started>=need_span:
                        return value
                else:
                    if all_strong and agreeing>=2:
                        return value
                    if not all_strong and agreeing>=3 and before-run_started>=WEAK_SETTLE_SECONDS:
                        return value
                previous=value
                last_error=ValueError(f'{kind.title()} readings disagree; no verified reading yet.')
                slot=1-slot
            except ValueError as err:
                if self.stop():raise
                previous=None
                agreeing=0
                last_error=err
                # A road reward can open the road a few seconds after the lobby showed. Close it once
                # (wait_for_lobby's verified OK) and read again with a fresh time limit.
                frame=self.folder/f'{kind}-{slot}.png'
                if not road_cleared and frame.exists() and (road_screen(self.mode,frame) or self._event_popup(frame) is not None):
                    road_cleared=True
                    self.wait_for_lobby()
                    deadline=time.monotonic()+timeout
                    continue
            if time.monotonic()>=deadline:
                raise last_error or ValueError(f'{kind.title()} could not be verified.')
            self._sleep_interruptible(min(settle_pause,max(.05,deadline-time.monotonic())))

    def trophies(self,*,initial=False,single_strong=False,expect_change_from=None,stale_reference=False):
        if self.mode!='seasonal':return None
        pause=.20 if initial else .45
        if getattr(sys,'frozen',False):
            import cv2
            from .trophy_ocr import read_trophies
            reader=self._get_ocr_reader()
            return self._read_settled_rating('trophies',lambda p:read_trophies(cv2.imread(str(p)),reader),timeout=TROPHY_SETTLE_TIMEOUT,settle_pause=pause,single_strong=single_strong,expect_change_from=expect_change_from,stale_reference=stale_reference)
        if not VISION_PYTHON.exists():raise ValueError('Local trophy reader is unavailable.')
        def read_external(p):
            result=subprocess.run([str(VISION_PYTHON),str(ROOT/'live_client/trophy_ocr.py'),str(p)],
                capture_output=True,text=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                env={**os.environ,'CUDA_VISIBLE_DEVICES':'','OMP_NUM_THREADS':'1'})
            if result.returncode:raise ValueError('Trophy reading is uncertain; no estimate used.')
            return json.loads(result.stdout)
        return self._read_settled_rating('trophies',read_external,timeout=TROPHY_SETTLE_TIMEOUT,settle_pause=pause,single_strong=single_strong,expect_change_from=expect_change_from,stale_reference=stale_reference)

    def medals(self,*,initial=False,single_strong=False,expect_change_from=None,stale_reference=False):
        if self.mode!='ranked':return None
        pause=.20 if initial else .45
        if getattr(sys,'frozen',False):
            import cv2
            from .trophy_ocr import read_medals
            reader=self._get_ocr_reader()
            read=lambda p:read_medals(cv2.imread(str(p)),reader)
        else:
            if not VISION_PYTHON.exists():raise ValueError('Local medal reader is unavailable.')
            def read(p):
                result=subprocess.run([str(VISION_PYTHON),str(ROOT/'live_client/trophy_ocr.py'),str(p),'--medals'],
                    capture_output=True,text=True,timeout=15,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                    env={**os.environ,'CUDA_VISIBLE_DEVICES':'','OMP_NUM_THREADS':'1'})
                if result.returncode:raise ValueError('Ranked medals could not be verified. Medal limits require a visible Ultimate Champion medal count.')
                return json.loads(result.stdout)
        try:
            return self._read_settled_rating('medals',read,timeout=MEDAL_SETTLE_TIMEOUT,settle_pause=pause,single_strong=single_strong,expect_change_from=expect_change_from,stale_reference=stale_reference)
        except ValueError as err:
            # A reading that stayed unclear says what to do about it, instead of the reader's own words.
            if str(err).startswith(MEDAL_READ_FAILURES):raise ValueError(MEDAL_UNREADABLE) from err
            raise
