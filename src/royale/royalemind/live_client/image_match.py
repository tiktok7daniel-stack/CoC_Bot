"""Small image helpers for matching game screens against reference templates."""
import numpy as np
import os
import threading
from collections import OrderedDict

from PIL import Image


def roi(image, box, size=None):
    part = image.crop(box).convert("RGB")
    if size:
        part = part.resize(size, Image.Resampling.BILINEAR)
    return np.asarray(part).astype(np.float32)


def correlation(a, b):
    a, b = a.ravel(), b.ravel()
    a, b = a-a.mean(), b-b.mean()
    return float(np.dot(a,b) / max(1e-9, float(np.linalg.norm(a)*np.linalg.norm(b))))


# Between matches, navigation looks at the same files many times: each check re-opened its screenshot and its
# reference images, and decoding those 1080x1920 PNGs was most of a lobby check's time. Each file version
# (path, mtime, size) is decoded once instead; an overwritten screenshot is a new version.
_IMAGE_LOCK = threading.Lock()
_IMAGE_CACHE = OrderedDict()     # (absolute path, mtime_ns, size) -> decoded image
IMAGE_CACHE_ENTRIES = 10           # one mode: ~6 reference images + the latest screenshots (~65 MB)


def _image_key(path):
    path = os.path.abspath(os.fspath(path))
    st = os.stat(path)
    return path, st.st_mtime_ns, st.st_size


def _keep_image(key, image):
    with _IMAGE_LOCK:
        for old in [k for k in _IMAGE_CACHE if k[0] == key[0] and k != key]:
            del _IMAGE_CACHE[old]                    # an older version of an overwritten screenshot
        _IMAGE_CACHE[key] = image
        _IMAGE_CACHE.move_to_end(key)
        while len(_IMAGE_CACHE) > IMAGE_CACHE_ENTRIES:
            _IMAGE_CACHE.popitem(last=False)


def open_image(path):
    """Image.open(path) for the screen checks, decoded at most once per file version.

    Returns a loaded private copy: callers convert, crop or close it exactly as an opened file. That copy is a full
    frame each call (~6 MB for 1080x1920 RGB, a few ms): far cheaper than a decode, but it adds up if many more
    callers read the same file in a tight loop.

    A file is seen as rewritten only when its mtime or size changes. Navigator.capture registers or drops its own
    writes (remember_image / forget_image); any other code that rewrites a file these checks read must call
    forget_image(path) after writing it, or a rewrite with the same size inside one file-time tick reads stale."""
    key = _image_key(path)
    with _IMAGE_LOCK:
        image = _IMAGE_CACHE.get(key)
        if image is not None:
            _IMAGE_CACHE.move_to_end(key)
    if image is None:
        with Image.open(key[0]) as opened:
            image = opened.copy()                    # copy() loads the pixels
        _keep_image(key, image)
    return image.copy()


def remember_image(path, rgb):
    """A capture just wrote these RGB pixels to path as a (lossless) PNG: open_image(path) uses them, no decode."""
    _keep_image(_image_key(path), Image.fromarray(rgb).copy())


def forget_image(path):
    """Drop any decoded version of path: a capture just rewrote it (same size within one file-time tick would
    otherwise look unchanged)."""
    path = os.path.abspath(os.fspath(path))
    with _IMAGE_LOCK:
        for old in [k for k in _IMAGE_CACHE if k[0] == path]:
            del _IMAGE_CACHE[old]
