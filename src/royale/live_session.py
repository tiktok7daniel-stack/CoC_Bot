"""Device-bound capture, observation and action diagnostics shared by Setup and Play.

Monotonic times are local to this process. Persisted records carry wall time too.
Memory observations never silently replace a screen-model's input contract.
"""
from collections import deque
from copy import deepcopy
import math
import threading
import time
import uuid

from royale import fine_clock


class LiveSession:
    MAX_AGE = .65

    def __init__(self, clock=fine_clock.now):
        self.clock = clock
        self.lock = threading.RLock()
        self.generation = 0
        self.session_id = None
        self.device = None
        self.model = None
        self.mode = None
        self.deck = []
        self.frame = None
        self.reason = "No capture received"
        self.active = False
        self.record_only = True
        self.memory = {"status": "idle", "reason": "No reader attached"}
        self.decision = None
        self.actions = deque(maxlen=128)

    def begin(self, device, model, mode, deck, record_only=True):
        with self.lock:
            self.generation += 1
            self.session_id = uuid.uuid4().hex
            self.device = str(device)
            self.model, self.mode, self.deck = model, mode, list(deck)
            self.active, self.record_only = True, record_only
            self.frame, self.decision = None, None
            self.reason = "Waiting for a frame from the selected device"
            self.memory = {"status": "idle", "reason": "No reader attached"}
            self.actions.clear()
            return self.generation

    def stop(self, reason="Stopped"):
        with self.lock:
            self.active = False
            self.generation += 1
            self.reason = reason
            self.frame = None
            self.memory = {"status": "stopped", "reason": reason}

    def reject(self, reason):
        with self.lock:
            self.reason, self.frame = str(reason), None

    def capture(self, frame_id, received, rgb, device, source, bounds=None):
        with self.lock:
            why = ""
            age = self.clock() - received
            if not self.active:
                why = "Session is stopped"
            elif str(device) != self.device:
                why = "Frame belongs to a different device"
            elif not math.isfinite(age) or not 0 <= age <= self.MAX_AGE:
                why = "Frame is stale or has an invalid timestamp"
            elif getattr(rgb, "ndim", 0) != 3 or rgb.shape[2] != 3:
                why = "Invalid RGB frame"
            elif rgb.shape[0] <= rgb.shape[1]:
                why = "Capture is not a portrait game frame"
            elif float(rgb[::8, ::8].max()) <= 3:
                why = "Capture is black"
            if why:
                self.reject(why)
                return False
            h, w = rgb.shape[:2]
            box = list(bounds) if bounds is not None else [0, 0, w, h]
            if len(box) != 4 or not (0 <= box[0] < box[2] <= w and 0 <= box[1] < box[3] <= h):
                self.reject("Invalid play area bounds")
                return False
            self.frame = dict(id=frame_id, received=received, timestamp=time.time(), device=self.device,
                              source=source, bounds=box, width=w, height=h, generation=self.generation,
                              session_id=self.session_id)
            self.reason = ""
            return True

    def input_reason(self, generation=None):
        with self.lock:
            if not self.active:
                return self.reason or "Session is stopped"
            if generation is not None and generation != self.generation:
                return "Device or session changed"
            if self.record_only:
                return "Just record: input disabled"
            if self.frame is None:
                return self.reason or "No valid frame"
            if not 0 <= self.clock() - self.frame['received'] <= self.MAX_AGE:
                return "Capture lost or stale"
            return ""

    def annotate(self, event):
        with self.lock:
            event.setdefault("action_id", uuid.uuid4().hex)
            event["model"] = self.model
            event["device"] = self.device
            event["generation"] = self.generation
            event["session_id"] = self.session_id
            event["timestamp"] = time.time()
            event["command"] = ("ABILITY" if (event.get("decision") or {}).get("ability") else
                                "PLAY" if event.get("outcome") == "proposal" else "WAIT")
            self.decision = {k: event.get(k) for k in
                             ("action_id", "model", "device", "frame", "command", "timestamp")}
            return event

    def action(self, move):
        with self.lock:
            self.actions.append(deepcopy(move))

    def snapshot(self):
        with self.lock:
            frame = deepcopy(self.frame)
            if frame:
                frame["age_ms"] = round((self.clock() - frame["received"]) * 1000, 1)
            return dict(session_id=self.session_id, generation=self.generation, active=self.active, device=self.device, model=self.model,
                        mode=self.mode, deck=list(self.deck), record_only=self.record_only,
                        frame=frame, reason=self.input_reason() if self.active else self.reason,
                        memory=deepcopy(self.memory), decision=deepcopy(self.decision), actions=list(self.actions))


SESSION = LiveSession()
