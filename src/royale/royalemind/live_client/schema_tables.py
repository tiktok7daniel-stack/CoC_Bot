"""Dual-schema table selection for 16.635.8 (1466/265) and 16.635.8-s90-bk (1469/268).

The live app must support both schemas seamlessly:
- Base 16.635.8 (vocab_size=1466, buff_count=265, vocabulary_hash=a1edba1f...) uses the
  original bundled tables unchanged, with BarbarianKing fail-soft skipped.
- 16.635.8-s90-bk (vocab_size=1469, buff_count=268, vocabulary_hash=593a829f...,
  buff_hash=e4a36e2f..., content_sha=e69ec77e...) overlays the bundled BarbarianKing
  schema tables automatically when the active model reports that vocabulary_hash.
"""
from __future__ import annotations

from functools import lru_cache
import json

from .data_files import data_path

BASE_SCHEMA = '16.635.8'
S90_BK_SCHEMA = '16.635.8-s90-bk'

VOCAB_HASH_BASE = 'a1edba1fe5a0216d4e13998d3e9e4357dccf8761533b1891f97bf39f67cb244c'
BUFF_HASH_BASE = '290034fb8f6fbd11c71add7dcc24a57ad01c493d3510e667e9d9f304ee3ae198'
CONTENT_SHA_BASE = '062a11e0500c03cc041f123413b1ef1846b539a4'

VOCAB_HASH_S90_BK = '593a829f72bf611f4de91e35e7d94e122f683879125deb47c83e414cb15338f3'
BUFF_HASH_S90_BK = 'e4a36e2f4a0880f93a7e9ab37396d3063c043fc60c37f13a2f5cafed5ec6c9e0'
CONTENT_SHA_S90_BK = 'e69ec77e29e5ae32bbec806736a4cd56dc250fb0'

SUPPORTED_VOCAB_HASHES = frozenset((VOCAB_HASH_BASE, VOCAB_HASH_S90_BK))
EXPECTED_VOCAB_BUFF_HASHES = {
    VOCAB_HASH_BASE: BUFF_HASH_BASE,
    VOCAB_HASH_S90_BK: BUFF_HASH_S90_BK,
}


def normalize_schema(schema: str | None) -> str:
    if schema == S90_BK_SCHEMA:
        return S90_BK_SCHEMA
    return BASE_SCHEMA


def resolve_schema(metadata: dict | None = None, *, vocab_hash: str | None = None,
                   content_sha: str | None = None, schema: str | None = None) -> str:
    """Select the bundled schema id from an explicit schema id, model metadata, or vocabulary_hash.

    ``content_sha`` is accepted for caller compatibility but never selects the s90-bk schema on its own.
    """
    _ = content_sha
    if schema is not None:
        return normalize_schema(schema)
    if isinstance(metadata, dict):
        vocab = metadata.get('vocabulary') or {}
        if vocab_hash is None:
            vocab_hash = vocab.get('hash')
    if vocab_hash == VOCAB_HASH_S90_BK:
        return S90_BK_SCHEMA
    return BASE_SCHEMA


@lru_cache(maxsize=2)
def overlay(schema: str | None) -> dict | None:
    if normalize_schema(schema) != S90_BK_SCHEMA:
        return None
    data = json.loads(data_path('schema-16.635.8-s90-bk.json').read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('vocabulary'), dict):
        raise ValueError('Corrupt s90-bk schema overlay')
    vocab = data['vocabulary']
    if vocab.get('hash') != VOCAB_HASH_S90_BK or vocab.get('buff_hash') != BUFF_HASH_S90_BK:
        raise ValueError('Corrupt s90-bk schema overlay hash')
    return data


@lru_cache(maxsize=1)
def _s90_bk_only_card_ids() -> frozenset[int]:
    base_cards = cards_data(BASE_SCHEMA)
    s90_cards = cards_data(S90_BK_SCHEMA)
    return frozenset(int(k) for k in s90_cards if k not in base_cards)


def infer_snapshot_schema(snapshot: dict | None) -> str:
    """Infer schema for schema-agnostic snapshot readers from deck card IDs."""
    if not isinstance(snapshot, dict):
        return BASE_SCHEMA
    rows = snapshot.get('rows')
    if not isinstance(rows, list):
        return BASE_SCHEMA
    s90_only = _s90_bk_only_card_ids()
    for row in rows:
        if not isinstance(row, dict) or row.get('kind') != 'world':
            continue
        for card in row.get('deck') or ():
            if isinstance(card, dict) and card.get('card_id') in s90_only:
                return S90_BK_SCHEMA
    return BASE_SCHEMA


def reference_metadata(vocab_hash: str | None = None, *, base_reference: dict | None = None) -> dict:
    """Return the reference metadata for ``vocab_hash`` (base 16.635.8 or 16.635.8-s90-bk)."""
    if base_reference is None:
        from .model_source import bundled_metadata
        base_reference = bundled_metadata()
    if vocab_hash == VOCAB_HASH_S90_BK:
        ov = overlay(S90_BK_SCHEMA)
        if ov is not None:
            ref = json.loads(json.dumps(base_reference))
            ref['vocabulary'] = json.loads(json.dumps(ov['vocabulary']))
            return ref
    return base_reference


@lru_cache(maxsize=2)
def cards_data(schema: str | None = None) -> dict:
    base = json.loads(data_path('cards-16.635.8.json').read_text(encoding='utf-8'))['cards']
    ov = overlay(schema)
    if ov is None:
        return base
    merged = dict(base)
    merged.update(ov.get('cards', {}))
    return merged


@lru_cache(maxsize=2)
def placement_data(schema: str | None = None) -> dict:
    base = json.loads(data_path('placement-16.635.8.json').read_text(encoding='utf-8'))
    ov = overlay(schema)
    if ov is None:
        return base
    merged = dict(base)
    merged['content_sha'] = ov['content_sha']
    merged['vocabulary_hash'] = ov['vocabulary']['hash']
    merged['cards'] = {**base['cards'], **ov['placement']['cards']}
    merged['deploy'] = {**base['deploy'], **ov['placement']['deploy']}
    return merged


@lru_cache(maxsize=2)
def enemy_view_data(schema: str | None = None) -> dict | None:
    ov = overlay(schema)
    if ov is None:
        return None
    base = json.loads(data_path('enemy-view-16.635.8.json').read_text(encoding='utf-8'))
    ev_ov = ov['enemy_view']
    merged = dict(base)
    merged['content_sha'] = ov['content_sha']
    merged['vocabulary_hash'] = ov['vocabulary']['hash']
    merged['vocabulary_size'] = ev_ov.get('vocabulary_size', len(ov['vocabulary']['names']))
    merged['cards'] = {**base['cards'], **ev_ov['cards']}
    merged['units'] = {**base['units'], **ev_ov['units']}
    merged['card_ids'] = {**base['card_ids'], **ev_ov['card_ids']}
    return merged


@lru_cache(maxsize=2)
def spell_observers_data(schema: str | None = None) -> dict:
    base = json.loads(data_path('spell-observers-16.635.8.json').read_text(encoding='utf-8'))
    ov = overlay(schema)
    if ov is None:
        return base
    so_ov = ov['spell_observers']
    merged = dict(base)
    merged['projectiles'] = {**base['projectiles'], **so_ov.get('projectiles', {})}
    merged['areas'] = {**base['areas'], **so_ov.get('areas', {})}
    return merged


def extra_characters(schema: str | None = None) -> dict:
    ov = overlay(schema)
    return dict(ov.get('characters', {})) if ov is not None else {}
