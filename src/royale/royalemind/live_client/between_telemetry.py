"""Between-match telemetry: counts of the screens met between matches, and every session's final stop.

A stop between matches (after a match's events were uploaded) never reached the server before, so between-match stop
and recovery rates could not be counted. Now:
  * each between-match step is logged locally (between-matches.jsonl, kind 'between_match_screen');
  * a compact count of the steps since the last match rides in the next match's own events ('between_match_summary'),
    which are uploaded with that match as before (an extra event kind; no replay field changes);
  * when the session ends, a small 'session-end' folder holds a two-line events file ('between_match_summary' for the
    steps not yet sent, and 'session_end' with the final stop reason) that the desktop app uploads once.
Only kinds, actions, outcomes, phases and counts are sent: never OCR words, names, paths or screenshots."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path

SESSION_END_DIR = 'session-end'
MAX_STOPS = 8            # stop records kept per summary
MAX_RUN_ENDS = 8         # challenge run-end records kept per summary
TEXT_FIELDS = ('screen_kind', 'sub_kind', 'action_taken', 'outcome', 'phase', 'platform', 'mode', 'app_version')


def _clean(value, limit=80):
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    return str(value)[:limit]


class BetweenTally:
    """Counts of between-match steps since the last take()."""
    def __init__(self):
        self._reset()

    def _reset(self):
        self.steps = 0
        self.kinds = Counter(); self.actions = Counter(); self.outcomes = Counter(); self.phases = Counter()
        self.ladders_cleared = 0; self.stops = []; self.run_ends = []
        self.app_version = None; self.platform = None

    def add(self, fields):
        try:
            if not isinstance(fields, dict):
                return
            self.app_version = _clean(fields.get('app_version')) or self.app_version
            self.platform = _clean(fields.get('platform')) or self.platform
            if fields.get('phase') == 'challenge_run_end' and fields.get('screen_kind') == 'challenge_run_end':
                if len(self.run_ends) < MAX_RUN_ENDS:
                    self.run_ends.append({k: _clean(fields.get(k)) for k in (
                        'sub_kind', 'outcome', 'stop_reason', 'elapsed_s', 'attempt', 'sweeps', 'carried_claims')
                        if fields.get(k) is not None})
                return
            self.steps += 1
            self.kinds[str(fields.get('screen_kind'))] += 1
            self.actions[str(fields.get('action_taken'))] += 1
            self.outcomes[str(fields.get('outcome'))] += 1
            self.phases[str(fields.get('phase'))] += 1
            if fields.get('outcome') == 'cleared':
                self.ladders_cleared += 1
            if fields.get('outcome') == 'stopped' and len(self.stops) < MAX_STOPS:
                self.stops.append({k: _clean(fields.get(k)) for k in (
                    'screen_kind', 'sub_kind', 'phase', 'attempt', 'elapsed_s', 'stop_reason') if fields.get(k) is not None})
        except Exception:
            pass

    def empty(self):
        return not self.steps and not self.run_ends

    def take(self):
        """The counts since the last take (a dict for an event), or None when nothing happened; then starts again."""
        if self.empty():
            return None
        summary = dict(steps=self.steps, by_kind=dict(self.kinds), by_action=dict(self.actions),
                       by_outcome=dict(self.outcomes), by_phase=dict(self.phases), cleared=self.ladders_cleared,
                       stops=list(self.stops), run_ends=list(self.run_ends), app_version=self.app_version,
                       platform=self.platform)
        self._reset()
        return summary


def write_session_end(session, tally, between=True):
    """The session's final stop (and any steps not yet sent), as a small events file the desktop app uploads once.
    Never raises."""
    try:
        from .overlay_recovery import _app_version, safe_reason
        folder = Path(session.folder) / SESSION_END_DIR
        folder.mkdir(parents=True, exist_ok=True)
        state = getattr(session, 'state', {}) or {}
        stats = getattr(session, 'stats', {}) or {}
        request = getattr(session, 'request', None)
        now = datetime.now(timezone.utc).isoformat()
        lines = []
        summary = tally.take() if tally is not None else None
        if summary:
            lines.append(dict(kind='between_match_summary', at=now, **summary))
        lines.append(dict(kind='session_end', at=now, stop_reason=safe_reason(state.get('reason')),
                          phase=_clean(state.get('phase')), between_match=bool(between),
                          games=stats.get('games') if isinstance(stats.get('games'), int) else None,
                          mode=_clean(getattr(request, 'mode', None)), app_version=_app_version(),
                          platform='pc-client' if getattr(request, 'target_mode', None) == 'pc' else 'mumu'))
        (folder / 'events.jsonl').write_text(''.join(json.dumps(line) + '\n' for line in lines), encoding='utf-8')
    except Exception:
        pass
