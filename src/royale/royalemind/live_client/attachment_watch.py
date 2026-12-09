"""Read-only attachment watchdog. Screen hints trigger warnings, never inputs."""
from PIL import Image
import numpy as np

ATTEMPT_SECONDS=6
# One attach attempt is a search (up to 12 s helper budget, 13.5 s with adb start-up) plus the world/state search and the
# first state reads. A fixed 6 s gave a busy PC's search 5.75 s and killed it every game (ticket support-abhinav01226-177):
# the attempt must be able to hold the searches. It is an upper bound only: fast searches end in about a second.
ATTACH_ATTEMPT_SECONDS=30
POST_DISCOVERY_READ_SECONDS=4   # state reads after a slow discovery get at least this long, whatever is left of the attempt
ARENA_GRACE_SECONDS=8
SLOW_ARENA_GRACE_SECONDS=40     # once a search has run out of time, the arena grace allows a patient retry (still bounded)
QUEUE_WARNING_SECONDS=20


def battle_hud_rgb(rgb):
    arr=np.asarray(rgb)
    if arr.ndim!=3 or arr.shape[0]!=1920 or arr.shape[1]!=1080 or arr.shape[2]<3:return False
    strip=arr[1840:1915,180:1050,:3].astype(np.int16)
    purple=(strip[:,:,0]>strip[:,:,1]*1.3)&(strip[:,:,2]>strip[:,:,1]*1.3)&(strip[:,:,0]>80)&(strip[:,:,2]>80)
    return bool(purple.mean()>=.10)


def battle_hud(path):
    with Image.open(path) as image:
        if image.size!=(1080,1920):return False
        return battle_hud_rgb(np.asarray(image.convert('RGB')))


class AttachmentWatch:
    def __init__(self,started,grace_seconds=ARENA_GRACE_SECONDS):
        self.started=started;self.arena_at=None;self.warned=False;self.grace_seconds=grace_seconds

    def failed_read(self,now,arena_seen,seen_at=None):
        # seen_at: when the arena was first noticed (during the attempt that just failed), not when the attempt ended.
        if arena_seen and self.arena_at is None:self.arena_at=now if seen_at is None else min(now,seen_at)
        expired=self.arena_at is not None and now-self.arena_at>=self.grace_seconds
        warn=not self.warned and (self.arena_at is not None or now-self.started>=QUEUE_WARNING_SECONDS)
        if warn:self.warned=True
        return warn,expired
