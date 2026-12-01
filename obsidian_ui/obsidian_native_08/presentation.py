"""Independent presentation snapshots. Collection model updates only when contents change."""
from copy import deepcopy
from state import PAGES, SORTS, VARIANTS


def find_pages(query):
    """Return existing destination names in stable order, with prefix matches first."""
    q = query.strip().casefold()
    return [p for p in PAGES if p.casefold().startswith(q)] + [
        p for p in PAGES if q in p.casefold() and not p.casefold().startswith(q)
    ]


class Presentation:
    def __init__(self, state):
        self.state = state
        self._catalogue = None
        self._key = None
        self._snapshot = None
        self.rarities = ['All'] + sorted({c['rarity'] for c in state.cards})
        self.variants = list(VARIANTS)
        self.sorts = list(SORTS)
        self.variant_counts = {
            'base': sum(1 for c in state.cards if c.get('variant', 'base') == 'base'),
            'evo': sum(1 for c in state.cards if c.get('variant') == 'evo'),
            'hero': sum(1 for c in state.cards if c.get('variant') == 'hero'),
        }

    def refresh(self):
        s = self.state
        key = (s.settings['workspace'], s.query, s.rarity, s.variant, s.sort_by, s.saved_only, tuple(s.settings['saved']))
        cards_changed = False
        if key != self._key:
            self._key = key
            cards = s.filter_cards()
            if cards != self._catalogue:
                self._catalogue = cards
                cards_changed = True
        snapshot = {
            'workspace': s.settings['workspace'],
            'page': s.settings['page'],
            'reduced': s.settings['reduced_motion'],
            'large': s.settings['large_text'],
            'detail': s.detail(),
            'notice': s.notice,
            'query': s.query,
            'rarity': s.rarity,
            'variant': s.variant,
            'sortBy': s.sort_by,
            'savedOnly': s.saved_only,
            'events': deepcopy(s.events),
            'research': s.research,
            'count': len(s.cards),
            'variantCounts': self.variant_counts,
            'rarities': self.rarities,
            'variants': self.variants,
            'sorts': self.sorts,
        }
        state_changed = snapshot != self._snapshot
        self._snapshot = snapshot
        return state_changed, cards_changed

    @property
    def snapshot(self):
        return self._snapshot

    @property
    def cards(self):
        return self._catalogue
