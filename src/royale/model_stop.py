"""Cooperative cancellation shared by the read-only model processes."""


class StopSignal:
    def __init__(self, path=None):
        self.path = path
        self.requested = False

    def is_set(self):
        return self.requested or (self.path is not None and self.path.is_file())

    def set(self):
        self.requested = True
