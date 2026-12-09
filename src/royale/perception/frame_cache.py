"""Shared preprocessing for one frame: the reference-width copy every screen reader makes of the same frame.

6.12.0 profile (CR-Bot worker on the tc1_late LDPlayer recording, 186 battle frames): card forms, card recognition,
the elixir digit and the King HP reader each scaled the WHOLE frame to 368 px wide on every call, 1,500 times for
186 frames (6.3 s of 28 s of analysis). `small` makes that copy once per frame and hands the same array to each.

Correctness: the result is exactly what each caller computed before (same cv2.resize call, same size and
interpolation). A cached copy is reused only for the very same frame object (the cache holds a reference, so its
id cannot be recycled) whose shape and pixel fingerprint are unchanged, and only for the same target size. Callers
only slice the copy; it is returned read-only so a reader that wrote into it would fail loudly instead of corrupting
the next reader's input.
"""
import threading

import cv2
import numpy as np

_lock = threading.Lock()
_last = {"img": None, "fingerprint": None, "copies": {}}
stats = {"made": 0, "reused": 0}


def _fingerprint(img):
    sample = img[:: max(1, img.shape[0] // 61), :: max(1, img.shape[1] // 37)]
    return img.shape, int(sample.sum(dtype=np.int64)), sample.tobytes()[:256]


def small(img, width=368, height=None):
    """`img` scaled to `width` (height following the frame unless given), INTER_AREA, read-only."""
    h, w = img.shape[:2]
    size = (width, height if height is not None else max(1, round(h * width / w)))
    with _lock:
        if _last["img"] is img and _last["fingerprint"] == _fingerprint(img):
            hit = _last["copies"].get(size)
            if hit is not None:
                stats["reused"] += 1
                return hit
        else:
            _last.update(img=img, fingerprint=_fingerprint(img), copies={})
        out = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
        out.setflags(write=False)
        _last["copies"][size] = out
        stats["made"] += 1
        return out


def clear():
    with _lock:
        _last.update(img=None, fingerprint=None, copies={})
