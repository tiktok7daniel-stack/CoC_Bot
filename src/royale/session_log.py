"""
A Live model session's record on disk (6.9.87): what the model saw and decided (the worker's events, one JSON line
each) and what became of every proposal at the play gate (PLAYED / DRY / SKIP and why), kept after Stop.

  ~/.CoC_Bot/royale_sessions/<YYYYMMDD-HHMMSS>/session.json   model, deck, device, start / end
                                              events.jsonl   worker events as the app received them
                                              plays.jsonl    {"t", "frame", "result", "text"} per gate answer
                                              results.jsonl  one line per finished battle (6.9.88)
Only the latest KEEP sessions stay. Logging never stops a session: a write that fails is dropped.
"""
import json
import shutil
import time
from pathlib import Path

ROOT = Path.home() / ".CoC_Bot" / "royale_sessions"
KEEP = 20


class SessionLog:
    def __init__(self, model, deck, device, *, root=None, keep=KEEP, clock=time.time):
        self.clock = clock
        self.folder = None
        self.meta = {"model": str(model), "deck": str(deck), "device": str(device), "started": clock()}
        root = Path(root) if root is not None else ROOT
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self.meta["started"]))
            folder = root / stamp
            suffix = 1
            while folder.exists():
                suffix += 1
                folder = root / f"{stamp}-{suffix}"
            folder.mkdir(parents=True)
            self.folder = folder
            self._write_meta()
            for old in sorted(path for path in root.iterdir() if path.is_dir())[:-keep]:
                shutil.rmtree(old, ignore_errors=True)
        except (OSError, ValueError):
            self.folder = None

    def _append(self, name, line):
        if self.folder is None:
            return
        try:
            with open(self.folder / name, "a", encoding="utf-8") as out:
                out.write(line + "\n")
        except (OSError, ValueError):
            pass

    def _write_meta(self):
        (self.folder / "session.json").write_text(json.dumps(self.meta, ensure_ascii=False), encoding="utf-8")

    def event(self, raw):
        """One line of the worker's stdout; lines that are not JSON objects are not kept."""
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            if not isinstance(json.loads(text), dict):
                return
        except ValueError:
            return
        self._append("events.jsonl", text.strip())

    def play(self, event, text):
        """The play gate's answer to one worker event (the text the app shows: PLAYED / DRY / SKIP · ...)."""
        record = {"t": round(self.clock(), 3), "frame": event.get("frame"), "result": str(text).split(" ", 1)[0],
                  "text": str(text)}
        self._append("plays.jsonl", json.dumps(record, ensure_ascii=False))

    def result(self, record):
        """One finished battle: {"battle", "seconds", "result": "win" / "loss" / None, "stats": {...}}."""
        self._append("results.jsonl", json.dumps({"t": round(self.clock(), 3), **record}, ensure_ascii=False))

    def close(self):
        if self.folder is None:
            return
        self.meta["ended"] = self.clock()
        try:
            self._write_meta()
        except OSError:
            pass
