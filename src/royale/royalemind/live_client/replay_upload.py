"""Best-effort, anonymized post-match replay upload for live-observer audits and training.

Compresses non-raw battle events from ``events.jsonl`` (all ``model_input``, ``decision``,
``placement_*``, ``ability_*``, ``enemy_play_shown``, ``projectile_observation``,
``unmodelled_object_sample``, ``error``, and ``stopped`` records — excluding bulky raw memory
``observation`` dumps and stripping any host paths/addresses) into a compact gzip file (typically
40–350 KB) and uploads asynchronously in a daemon thread directly to the Mac access server
(``POST /v1/replays``) so gameplay and Fly.io edge inference are never slowed.
"""
from __future__ import annotations

import gzip
import json
import os
import threading
import time
from collections import Counter
from pathlib import Path

from .high_level import HIGH_LEVEL_META_KEYS, sanitize_high_level_meta

MAX_REPLAY_GZ_BYTES = 2 * 1024 * 1024  # 2 MiB hard wire cap
PAYLOAD_GZ_NAME = 'replay-payload.jsonl.gz'
PAYLOAD_META_NAME = 'replay-payload.meta.json'
_OBSERVATION_PREFIX = '{"kind": "observation"'
_OBSERVATION_PREFIXES = ('{"kind":"observation"', '{"kind": "observation"')
_SCALAR_TYPES = frozenset({int, float, str, bool, type(None)})
STRIP_KEYS = frozenset({
    'controller', 'address', 'world_address', 'player_address', 'manager_address',
    'data_address', 'serial', 'path', 'analysis_path', 'folder',
})
CHATTER_KINDS = frozenset({
    'pending_input_wait', 'lean_select', 'snapshot_read_retry',
    'drag_preview_started', 'drag_preview_moved', 'drag_preview_cancelled',
    'drag_preview_released', 'drag_preview_finished',
    'friendly_emote_intent_consumed', 'friendly_emote_input_consumed',
    'friendly_emote_tap_sent', 'friendly_emote_menu_closed', 'friendly_emote_skipped',
})
ALLOWED_META_KEYS = frozenset({
    'match_id', 'outcome', 'own_crowns', 'opp_crowns', 'deck', 'mode',
    'app_version', 'checkpoint_sha256', 'onnx_sha256', 'rule_version',
    'started_utc', 'ended_utc', 'last_tick', 'inputs', 'confirmed',
    'unconfirmed', 'event_counts',
}) | HIGH_LEVEL_META_KEYS


def _scrub(obj):
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items() if k not in STRIP_KEYS}
    if isinstance(obj, list):
        if _SCALAR_TYPES.issuperset(map(type, obj)):
            return obj
        return [_scrub(v) for v in obj]
    return obj


def build_compact_events_gz(events_path: Path, max_bytes: int = MAX_REPLAY_GZ_BYTES) -> tuple[bytes, dict[str, int]]:
    """Build a PII-free, raw-pointer-free gzipped JSONL stream of a battle's events."""
    events_path = Path(events_path)
    lines: list[tuple[str, str]] = []
    counts: Counter[str] = Counter()
    with events_path.open('r', encoding='utf-8', errors='replace') as fh:
        for raw_line in fh:
            raw_line = raw_line.strip()
            if not raw_line:
                continue
            # Run.event's canonical JSON puts kind first. Other encodings use the parser below.
            if raw_line.startswith(_OBSERVATION_PREFIXES):
                continue
            try:
                ev = json.loads(raw_line)
            except ValueError:
                continue
            if not isinstance(ev, dict):
                continue
            kind = str(ev.get('kind') or '')
            if not kind or kind == 'observation':
                continue
            counts[kind] += 1
            cleaned = _scrub(ev)
            lines.append((kind, json.dumps(cleaned, separators=(',', ':'))))

    def _pack(items: list[tuple[str, str]]) -> bytes:
        body = ('\n'.join(text for _, text in items) + ('\n' if items else '')).encode('utf-8')
        return gzip.compress(body, compresslevel=6)

    gz = _pack(lines)
    if len(gz) > max_bytes:
        trimmed = [(k, t) for k, t in lines if k not in CHATTER_KINDS]
        gz = _pack(trimmed)
    if len(gz) > max_bytes:
        # Keep every high-signal event + evenly subsample model_input if an extreme marathon still exceeds cap.
        high = [(k, t) for k, t in lines if k not in CHATTER_KINDS and k != 'model_input']
        mi = [(k, t) for k, t in lines if k == 'model_input']
        stride = 2
        while len(gz) > max_bytes and stride <= 16:
            sub = high + mi[::stride]
            gz = _pack(sub)
            stride *= 2
    return gz, dict(counts)


def clean_meta(meta: dict) -> dict:
    if not isinstance(meta, dict):
        return {}
    cleaned = {k: v for k, v in meta.items() if k in ALLOWED_META_KEYS and k not in HIGH_LEVEL_META_KEYS}
    if any(k in meta for k in HIGH_LEVEL_META_KEYS):
        cleaned.update(sanitize_high_level_meta(meta))
    return cleaned


def _linked(path: Path) -> bool:
    return path.is_symlink() or (hasattr(path, 'is_junction') and path.is_junction())


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        tmp.write_bytes(data)
        os.replace(tmp, path)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def remove_staged_replay(folder: Path) -> None:
    """Remove any temporary compact upload payload files in ``folder``."""
    folder = Path(folder)
    for name in (PAYLOAD_GZ_NAME, PAYLOAD_META_NAME):
        p = folder / name
        try:
            if not _linked(p) and p.is_file():
                p.unlink()
        except OSError:
            pass


def load_staged_replay(folder: Path) -> tuple[bytes, dict] | None:
    """Load an already-compacted retry payload from ``folder`` if valid, else None."""
    folder = Path(folder)
    gz_path = folder / PAYLOAD_GZ_NAME
    meta_path = folder / PAYLOAD_META_NAME
    try:
        if _linked(gz_path) or _linked(meta_path) or not gz_path.is_file() or not meta_path.is_file():
            return None
        gz = gz_path.read_bytes()
        if len(gz) < 18 or gz[:2] != b'\x1f\x8b' or len(gz) > MAX_REPLAY_GZ_BYTES:
            return None
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
        if not isinstance(meta, dict) or not isinstance(meta.get('match_id'), str) or not meta['match_id']:
            return None
        return gz, clean_meta(meta)
    except (OSError, ValueError):
        return None


def _write_staged_replay(folder: Path, gz: bytes, payload_meta: dict) -> bool:
    folder = Path(folder)
    gz_path = folder / PAYLOAD_GZ_NAME
    meta_path = folder / PAYLOAD_META_NAME
    try:
        if _linked(gz_path) or _linked(meta_path):
            return False
        _atomic_write_bytes(gz_path, gz)
        _atomic_write_bytes(meta_path, json.dumps(payload_meta, separators=(',', ':')).encode('utf-8'))
        return True
    except OSError:
        return False


def stage_compact_replay(folder: Path, *, match_id: str, meta: dict) -> tuple[bytes, dict] | None:
    """Ensure a compact gzipped retry payload exists in ``folder`` (typically ~40-350 KB) so bulky local
    recordings (``events.jsonl``, screenshots, ``replay/``) can be deleted immediately even while offline."""
    folder = Path(folder)
    staged = load_staged_replay(folder)
    if staged is not None:
        return staged
    events_path = folder / 'events.jsonl'
    try:
        if _linked(events_path) or not events_path.is_file() or events_path.stat().st_size == 0:
            return None
    except OSError:
        return None
    try:
        gz, counts = build_compact_events_gz(events_path)
    except OSError:
        return None
    if not counts or not gz or len(gz) > MAX_REPLAY_GZ_BYTES:
        return None
    payload_meta = clean_meta(dict(meta or {}, match_id=match_id, event_counts=counts))
    if not _write_staged_replay(folder, gz, payload_meta):
        return None
    return gz, payload_meta


def upload_match_replay(folder: Path, *, match_id: str, meta: dict, client_factory=None, timeout: float = 10.0) -> dict | None:
    """Synchronously compress and upload one finished match replay (never raises)."""
    folder = Path(folder)
    marker = folder / 'replay-upload.json'
    prev_attempts = 0
    if marker.exists():
        try:
            prev = json.loads(marker.read_text(encoding='utf-8'))
            if isinstance(prev, dict):
                if prev.get('ok'):
                    remove_staged_replay(folder)
                    return prev
                if isinstance(prev.get('attempts'), int) and prev['attempts'] > 0:
                    prev_attempts = prev['attempts']
                elif prev.get('ok') is False:
                    prev_attempts = 1
        except Exception:
            pass
    staged = load_staged_replay(folder)
    gz: bytes | None = None
    payload_meta: dict | None = None
    already_staged = staged is not None
    if staged is not None:
        gz, payload_meta = staged
    else:
        events_path = folder / 'events.jsonl'
        try:
            if _linked(events_path) or not events_path.is_file() or events_path.stat().st_size == 0:
                return None
        except OSError:
            return None
    client = None
    try:
        if gz is None or payload_meta is None:
            gz, counts = build_compact_events_gz(folder / 'events.jsonl')
            if not counts or not gz or len(gz) > MAX_REPLAY_GZ_BYTES:
                return None
            payload_meta = clean_meta(dict(meta or {}, match_id=match_id, event_counts=counts))
        if client_factory is None:
            from .access_client import AccessClient
            client = AccessClient()
        else:
            client = client_factory()
        res = client.upload_replay(gz, payload_meta, timeout=timeout)
        record = dict(ok=True, match_id=match_id, bytes_gz=len(gz), duplicate=bool(res.get('duplicate')), at=time.time())
        try:
            marker.write_text(json.dumps(record), encoding='utf-8')
        except OSError:
            pass
        remove_staged_replay(folder)
        return record
    except Exception as exc:
        if gz is not None and payload_meta is not None and not already_staged:
            _write_staged_replay(folder, gz, payload_meta)
        record = dict(ok=False, match_id=match_id, error=str(exc)[:240], at=time.time(), attempts=prev_attempts + 1)
        try:
            marker.write_text(json.dumps(record), encoding='utf-8')
        except OSError:
            pass
        return record
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass


def upload_match_replay_async(folder: Path, *, match_id: str, meta: dict, client_factory=None, on_done=None) -> threading.Thread:
    """Fire-and-forget daemon upload so between-match queuing and /v1/infer never wait."""
    def _run():
        res = upload_match_replay(folder, match_id=match_id, meta=meta, client_factory=client_factory)
        if callable(on_done):
            try:
                on_done(res)
            except Exception:
                pass
    t = threading.Thread(
        target=_run,
        name=f'royalemind-replay-{match_id[-12:]}',
        daemon=True,
    )
    t.start()
    return t
