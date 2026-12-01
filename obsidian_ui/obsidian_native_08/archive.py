"""Load immutable, hash-pinned historical evidence for the offline UI.
A matching hash proves byte identity, not model accuracy or independent validation.
"""
import hashlib
import json
from pathlib import Path

PINS = {
    'research': ('comparisons.json', '3a4ee83783798c5869ba3a3e215fdc251ce0fab3bd848331ad2b21f2af02fb16'),
    'restore': ('restore.json', 'a991f3298ac0e619b2df303417d6b3da7466bf19e42e7e5864554f3d5585a5fd'),
}


def verified_document(root, key):
    name, expected = PINS[key]
    raw = (root / 'evidence' / name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f'{name}: SHA-256 mismatch')
    return json.loads(raw)


def research_summary(root):
    comparisons = verified_document(root, 'research')
    restore = verified_document(root, 'restore')
    combined = comparisons['descriptive_combination']
    counts = restore['counts']
    labels = {'m027': 'Full Board vs masked Board (ablation)',
              'm028': 'Board vs Policy (5 deck groups)',
              'm029': 'Board vs Policy (15 deck groups)'}
    panels = []
    for key, label in labels.items():
        panel = comparisons['panels'][key]
        panels.append({'name': key.upper(), 'scope': label,
                       'games': panel['games'], 'wins': panel['wins'],
                       'losses': panel['losses'], 'draws': panel['draws'],
                       'score': 100 * panel['score'],
                       'interval': [100 * x for x in panel['ci95_recorded_conditional']]})
    return {'available': True, 'games': combined['games'],
            'groups': combined['unique_unordered_decks'],
            'restore': f"{counts['PASS']}/{sum(counts.values())}",
            'restoreStatus': restore['status'],
            'restoreDetail': f"{counts['PASS']} passed · {counts['FAIL']} failed · {counts['BLOCKED']} blocked",
            'restoreScope': restore['scope'],
            'panels': panels,
            'combinedDetail': (f"Board: {combined['wins']}/{combined['games']} wins "
                               f"({combined['game_weighted_score']:.1%}); equal deck weighting "
                               f"{combined['equal_deck_weight_score']:.1%}. Descriptive only."),
            'decision': comparisons['decision'],
            'limitations': comparisons['limitations']}


def verified_research(root):
    """Return a fresh verified snapshot and its evidence hashes, or fail closed."""
    try:
        return research_summary(Path(root)), {k: digest for k, (_, digest) in PINS.items()}
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {'available': False, 'games': '—', 'groups': '—',
                'restore': '—', 'restoreStatus': 'UNAVAILABLE',
                'restoreDetail': 'Historical evidence unavailable',
                'restoreScope': '', 'panels': [], 'combinedDetail': '',
                'decision': '', 'limitations': [],
                'error': f'Archived results could not be verified: {error}'}, {}


def load_catalog(root):
    root = Path(root)
    data = json.loads((root / 'catalog.json').read_text(encoding='utf-8'))
    data['research'], hashes = verified_research(root)
    for key in PINS:
        data['sources'].pop(key, None)
    data['sources'].update(hashes)
    return data
