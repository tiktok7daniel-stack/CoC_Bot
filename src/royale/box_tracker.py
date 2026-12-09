"""
Persistent multi-object tracking for the Live YOLO overlay (ByteTrack-style, pure Python).

Why: the Live pane used to draw the raw YOLO boxes of the one frame that was inferred. The video runs faster than the
detector, so every frame between two inferences had no boxes, and a unit whose confidence hovered around the threshold
blinked. Boxes appeared, vanished and came back.

How:
  update(dets, t)    one inference result for the frame CAPTURED at t (any monotonic clock, seconds).
                     dets = [{"n": name, "m": ours/theirs/None, "c": conf, "b": [x0, y0, x1, y1]}] screen fractions.
                     1. duplicate boxes of one object are merged (same-name IoU > DUP_IOU, any-name IoU > 0.85)
                     2. high-confidence detections are matched to tracks first, then low-confidence ones may only
                        keep an existing track alive (they never start one) - ByteTrack's two-stage association
                     3. matched tracks are corrected with an alpha-beta filter (place, speed, size): smooth, not laggy
                     4. a new track is TENTATIVE until it is seen MIN_HITS times (or once with conf >= CONFIRM_CONF);
                        tentative tracks are never drawn, so one-frame false positives do not flash
                     5. a confirmed track that is missed becomes LOST: its predicted box is drawn, marked "pred",
                        for at most DRAW_AGE seconds after its last real observation; the track itself is kept
                        MAX_AGE seconds (same id if the unit shows again) and removed after that, or at once when
                        its prediction leaves the screen
  boxes_at(t)        the boxes to draw on the frame captured at t: confirmed tracks placed for that exact moment
                     (never a box on a frame before its track was first seen, never a box missed longer than DRAW_AGE);
                     predicted boxes carry "pred": True so they are never mistaken for observations.
"""
import math

TENTATIVE, CONFIRMED, LOST = 0, 1, 2


def iou(a, b):
    iw = min(a[2], b[2]) - max(a[0], b[0])
    ih = min(a[3], b[3]) - max(a[1], b[1])
    if iw <= 0 or ih <= 0:
        return 0.0
    inter = iw * ih
    return inter / max(1e-9, (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


class BoxTrack:
    __slots__ = ("id", "names", "mine", "cx", "cy", "w", "h", "vx", "vy", "t", "first_t", "conf", "hits", "state",
                 "miss_t", "born", "side")

    def __init__(self, det, t):
        x0, y0, x1, y1 = det["b"]
        self.id = 0                                   # display id, given when the track is confirmed
        self.names = {det["n"]: det["c"]}
        self.mine, self.side = det.get("m"), 0.0
        self.vote(det)
        self.cx, self.cy, self.w, self.h = (x0 + x1) / 2, (y0 + y1) / 2, x1 - x0, y1 - y0
        self.vx = self.vy = 0.0
        self.t = self.first_t = self.born = t       # t = time of the last real observation
        self.conf = det["c"]
        self.hits = 1
        self.state = TENTATIVE
        self.miss_t = None                            # capture time of the first inference that missed it since t

    @property
    def name(self):
        return max(self.names, key=self.names.get)

    def vote(self, det):
        """Whose it is, look by look. The badge over a unit says it ("m"); a unit with none, look after look, is ours: the
        game leaves an unhurt unit of ours without one and gives every one of theirs one ("bare": the badges were read)."""
        if det.get("m") is None:
            self.side = min(4.0, self.side + (0.1 if det.get("bare") else 0.0))
        else:
            self.side = max(-4.0, min(4.0, self.side + (1.0 if det["m"] else -1.0)))
        if abs(self.side) >= 1.0 or (self.mine is None and abs(self.side) >= 0.8):
            self.mine = self.side > 0

    def predict(self, t, horizon):
        k = max(-horizon, min(horizon, t - self.t))
        return self.cx + self.vx * k, self.cy + self.vy * k

    def box(self, t, horizon):
        cx, cy = self.predict(t, horizon)
        return [cx - self.w / 2, cy - self.h / 2, cx + self.w / 2, cy + self.h / 2]


class BoxTracker:
    HIGH = 0.45            # a detection this sure may start or keep a track (first association stage)
    LOW = 0.22             # a weaker one may only keep an existing track alive (second stage)
    CONFIRM_CONF = 0.75    # one detection this sure confirms a new track at once
    MIN_HITS = 3           # otherwise it needs this many observations ...
    TENTATIVE_AGE = 0.45   # ... within this many seconds, or it is dropped
    MAX_AGE = 0.6          # a confirmed unit missed this long is forgotten (configurable track lifetime; its id
                           # survives a short occlusion inside this window)
    DRAW_AGE = 0.3         # ... but its predicted box is drawn only this long after the last real observation
                           # (about 3 missed inferences): smooth over misses without ghost boxes after a death
    HORIZON = 0.3          # never extrapolate a place further than this (damped coasting)
    ALPHA, BETA = 0.6, 0.2   # alpha-beta filter: correction of place / speed by a new observation
    SIZE_ALPHA = 0.3       # how much a new box changes the smoothed width/height
    MAX_SPEED = 0.6        # screen fractions per second (a hog rider is ~0.2)
    DUP_IOU = 0.6
    SURE = 2.0             # this many badges the same: the team is sure

    def __init__(self, **config):
        for key, value in config.items():
            if not hasattr(self, key.upper()):
                raise ValueError(f"unknown tracker setting: {key}")
            setattr(self, key.upper(), value)
        self.tracks = []
        self._next_id = 1
        self.last_t = None
        self.updates = 0

    # ---------------------------------------------------------------------------------------------- association
    def _dedupe(self, dets):
        out = []
        for d in sorted(dets, key=lambda d: -d["c"]):
            if all(iou(d["b"], o["b"]) <= (self.DUP_IOU if o["n"] == d["n"] else 0.85) for o in out):
                out.append(d)
        return out

    def _cost(self, tr, det, t, weak):
        pb = tr.box(t, self.HORIZON)
        db = det["b"]
        other_side = det.get("m") is not None and tr.mine is not None and det["m"] != tr.mine
        if other_side and abs(tr.side) >= self.SURE:
            return None                                       # a box whose team is sure never changes it
        overlap = iou(pb, db)
        pcx, pcy = (pb[0] + pb[2]) / 2, (pb[1] + pb[3]) / 2
        dist = math.hypot(pcx - (db[0] + db[2]) / 2, pcy - (db[1] + db[3]) / 2)
        scale = max(0.02, math.hypot(tr.w, tr.h))
        gate = scale * (1.0 + 4.0 * min(self.MAX_AGE, max(0.0, t - tr.t)))  # wider after a miss (fast units)
        if overlap < 0.05 and dist > gate:
            return None
        other_name = det["n"] not in tr.names
        if other_name and (weak or overlap < 0.3):
            return None                                       # a name flip is accepted only on a clear overlap
        return (1.0 - overlap) + dist / scale * 0.5 + (0.3 if other_name else 0.0) + (0.6 if other_side else 0.0)

    def _assign(self, tracks, dets, t, weak=False):
        pairs = []
        for i, tr in enumerate(tracks):
            for j, d in enumerate(dets):
                c = self._cost(tr, d, t, weak)
                if c is not None:
                    pairs.append((c, i, j))
        pairs.sort()
        used_t, used_d, matches = set(), set(), []
        for _c, i, j in pairs:                                # greedy on the cost: optimal enough for <= 60 units
            if i in used_t or j in used_d:
                continue
            used_t.add(i); used_d.add(j)
            matches.append((tracks[i], dets[j]))
        return (matches, [tr for i, tr in enumerate(tracks) if i not in used_t],
                [d for j, d in enumerate(dets) if j not in used_d])

    def _correct(self, tr, det, t):
        x0, y0, x1, y1 = det["b"]
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        dt = t - tr.t
        if dt <= 0:
            return
        px, py = tr.cx + tr.vx * min(dt, self.HORIZON), tr.cy + tr.vy * min(dt, self.HORIZON)
        rx, ry = mx - px, my - py
        tr.cx, tr.cy = px + self.ALPHA * rx, py + self.ALPHA * ry
        if dt < 0.8:
            lim = self.MAX_SPEED
            tr.vx = max(-lim, min(lim, tr.vx + self.BETA * rx / dt))
            tr.vy = max(-lim, min(lim, tr.vy + self.BETA * ry / dt))
        else:
            tr.vx = tr.vy = 0.0
        a = self.SIZE_ALPHA
        tr.w, tr.h = (1 - a) * tr.w + a * (x1 - x0), (1 - a) * tr.h + a * (y1 - y0)
        tr.names[det["n"]] = tr.names.get(det["n"], 0.0) + det["c"]
        tr.vote(det)
        tr.conf = max(det["c"], tr.conf * 0.85)
        tr.hits += 1
        tr.t = t
        tr.miss_t = None
        if tr.state != CONFIRMED and (tr.hits >= self.MIN_HITS or det["c"] >= self.CONFIRM_CONF):
            self._confirm(tr)

    def _confirm(self, tr):
        tr.state = CONFIRMED
        if not tr.id:
            tr.id, self._next_id = self._next_id, self._next_id + 1

    # ----------------------------------------------------------------------------------------------------- api
    def update(self, dets, t):
        """One inference result for the frame captured at t. Out-of-order (older) results are ignored."""
        if self.last_t is not None and t <= self.last_t:
            return
        self.last_t = t
        self.updates += 1
        dets = self._dedupe([d for d in dets or () if d.get("c", 0.0) >= self.LOW
                             and d["b"][2] > d["b"][0] and d["b"][3] > d["b"][1]])
        high = [d for d in dets if d["c"] >= self.HIGH]
        low = [d for d in dets if d["c"] < self.HIGH]
        # confirmed and lost tracks get the first pick, tentative ones what is left
        order = sorted(self.tracks, key=lambda tr: (tr.state == TENTATIVE, -tr.hits))
        matches, rest, high_left = self._assign(order, high, t)
        weak_matches, _, _ = self._assign([tr for tr in rest if tr.state != TENTATIVE], low, t, weak=True)
        matched = {id(tr) for tr, _ in matches + weak_matches}
        rest = [tr for tr in order if id(tr) not in matched]
        for tr, det in matches + weak_matches:
            self._correct(tr, det, t)
            if tr.state == LOST:
                tr.state = CONFIRMED
        for tr in rest:
            if tr.miss_t is None:
                tr.miss_t = t
            if tr.state == CONFIRMED:
                tr.state = LOST
        for det in high_left:
            tr = BoxTrack(det, t)
            if det["c"] >= self.CONFIRM_CONF:
                self._confirm(tr)
            self.tracks.append(tr)
        self.tracks = [tr for tr in self.tracks if self._alive(tr, t)]

    def _alive(self, tr, t):
        if tr.state == TENTATIVE:
            return t - tr.first_t <= self.TENTATIVE_AGE
        if t - tr.t > self.MAX_AGE:
            return False
        x0, y0, x1, y1 = tr.box(t, self.HORIZON)
        return x1 > 0 and y1 > 0 and x0 < 1 and y0 < 1             # walked out of the picture

    def boxes_at(self, t):
        """What to draw on the frame captured at t: [{"id", "n", "m", "c", "b", "pred"}]."""
        out = []
        for tr in self.tracks:
            if tr.state == TENTATIVE or not tr.id:
                continue
            if t < tr.born - 0.02 or t - tr.t > self.DRAW_AGE:      # not yet seen on that frame / missed too long
                continue
            b = tr.box(t, self.HORIZON)
            b = [max(0.0, b[0]), max(0.0, b[1]), min(1.0, b[2]), min(1.0, b[3])]
            if b[0] >= b[2] or b[1] >= b[3]:
                continue
            pred = tr.miss_t is not None and t >= tr.miss_t - 0.02
            out.append({"id": tr.id, "n": tr.name, "m": tr.mine, "c": round(tr.conf, 3), "b": b, "pred": pred})
        return out

    def reset(self):
        self.tracks.clear()
        self.last_t = None
