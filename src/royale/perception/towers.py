"""Destroyed princess towers, told apart from unread ones by what stays missing on screen."""

SUPPORT = (0, 2, 3, 5)      # indices into the six tower readings: own left/right, enemy left/right
SECONDS = 2.0               # how long the evidence must hold without a break
MAX_STEP = 1.0              # a longer pause between observations breaks it


class FallenTowers:
    def __init__(self):
        self.seen = set()
        self.since = {}
        self.last = None

    def update(self, elapsed, hp, bars, kings, hidden=()):
        """hp: six readings; bars: indices with a visible HP bar; kings: (own, enemy) awake;
        hidden: indices that could not be looked at. -> readings, with 0 for a destroyed tower."""
        if self.last is not None and not 0 < elapsed - self.last <= MAX_STEP:
            self.since.clear()
        self.last = elapsed
        output = list(hp)
        for i in SUPPORT:
            if hp[i] is not None:
                self.seen.add(i)
            # A destroyed princess tower also leaves its side's King Tower awake.
            if hp[i] is not None or i in bars or i in hidden or i not in self.seen or not kings[i // 3]:
                self.since.pop(i, None)
            elif elapsed - self.since.setdefault(i, elapsed) >= SECONDS:
                output[i] = 0
        return output
