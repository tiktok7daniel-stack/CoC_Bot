"""Narrow post-decode rule for plain Arrows and Snowball at Princess Towers."""
from dataclasses import dataclass


# Crown damage for the frozen 16.635.8 content, indexed by the actual deck level.
CONTENT_SHA = '062a11e0500c03cc041f123413b1ef1846b539a4'
# Game data content this rule holds for: the 16.635.8 base and the December 2026 balance patches made from it
# (Season 90, first and second table sets). Those change no Arrows, Snowball or Princess Tower value, so the
# crown damage above stays right; a content not listed turns the rule off.
COMPATIBLE_CONTENT_SHAS = frozenset((
    CONTENT_SHA,
    '769d2aae4a480b509f35148351eeb8d61d21cae6',   # 16.635.8 + Season 90
    '050ed30b54c5158c658b0d464d0b91d859f610fd',   # 16.635.8 + Season 90, second table set
    'e69ec77e29e5ae32bbec806736a4cd56dc250fb0',   # 16.635.8 + Season 90 + BarbarianKing
))
DAMAGE = {
    'Arrows': (0, 30, 33, 36, 39, 42, 48, 51, 57, 63, 69, 75, 81, 90, 99, 108, 120),
    'Snowball': (0, 18, 20, 21, 24, 26, 28, 31, 34, 37, 41, 45, 49, 54, 60, 65, 72),
}
RADIUS = {'Arrows': 3500, 'Snowball': 2500}
TOWERS = {'left': (3500, 25500, 1000), 'right': (14500, 25500, 1000), 'king': (9000, 29000, 1400)}


def hits_tower(x, y, radius, tower):
    tx, ty, half_width = TOWERS[tower]
    dx = max(abs(x - tx) - half_width, 0)
    dy = max(abs(y - ty) - half_width, 0)
    return dx * dx + dy * dy < radius * radius


@dataclass(frozen=True)
class Cast:
    card: str
    tower: str
    x: int
    y: int
    damage: int


class TowerSpells:
    def __init__(self, encoder):
        self.encoder = encoder
        self.sent = {}

    def scalar(self, raw, field, i=0):
        return int(raw[self.encoder.h[field][i]])

    def cast(self, raw, decision):
        if decision.get('kind') != 'PLAY':
            return None
        slot = decision['slot']
        card_id = self.scalar(raw, 'hand_card', slot)
        card = self.encoder.vocabulary[card_id] if 0 <= card_id < len(self.encoder.vocabulary) else None
        if card not in DAMAGE or self.scalar(raw, 'hand_form', slot) != 0:
            return None
        x, y = decision['col'] * 1000 + 500, decision['row'] * 1000 + 500
        towers = [t for t in TOWERS if hits_tower(x, y, RADIUS[card], t)]
        if len(towers) != 1 or towers[0] == 'king':
            return None
        tower = towers[0]
        if self.scalar(raw, 'enemy_' + tower + '_max_hp') <= 0:
            return None
        deck = raw[self.encoder.h['deck']]
        slots = (deck == card_id).nonzero()[0]
        if len(slots) != 1:
            return None
        level = self.scalar(raw, 'deck_level', slots[0])
        if 1 <= level < len(DAMAGE[card]):
            return Cast(card, tower, x, y, DAMAGE[card][level])

    def note_sent(self, raw, decision, tick):
        cast = self.cast(raw, decision)
        if cast and 0 < self.scalar(raw, 'enemy_' + cast.tower + '_hp') <= cast.damage:
            self.sent[cast.tower] = (tick, cast)

    def finish_changed(self, raw, decision, fresh):
        """Reevaluate if the tower ceased to be a lethal target while inference ran."""
        cast = self.cast(raw, decision)
        if cast is None or not 0 < self.scalar(raw, 'enemy_' + cast.tower + '_hp') <= cast.damage:
            return False
        baseline = self.encoder.towers.get((1, cast.tower))
        if baseline is None:
            return False
        hp = next((unit['hp'] for unit in fresh['entities'] if unit['object_id'] == baseline[2]), 0)
        return not 0 < hp <= cast.damage

    def covers_unit(self, rows, cast):
        e = self.encoder.e
        for u in rows:
            if u[e['side']] != 1 or u[e['kind']] != 1 or max(u[e['hp']], u[e['shield']]) <= 0:
                continue
            x, y = int(u[e['x']]) - cast.x, int(u[e['y']]) - cast.y
            dx, dy = int(u[e['dx']]), int(u[e['dy']])
            radius = RADIUS[cast.card]
            if int(u[e['flags']]) & 32:  # Buildings occupy a footprint.
                table = self.encoder.tables.get(self.encoder.vocabulary[u[e['row']]], {})
                half = int(table.get('columns', {}).get('CollisionRadius') or 1000)
                x, y = max(abs(x) - half, 0), max(abs(y) - half, 0)
                dx = dy = 0
            # Preserve a current target or one crossing the area during spell travel.
            speed2 = dx * dx + dy * dy
            closest = min(8, max(0, -(x * dx + y * dy) / speed2)) if speed2 else 0
            if (x + closest * dx) ** 2 + (y + closest * dy) ** 2 <= radius ** 2:
                return True
        return False

    def already_finishing(self, raw, rows, tower, hp):
        sent = self.sent.get(tower)
        if not sent or not 0 <= self.scalar(raw, 'tick') - sent[0] <= 100:
            return False
        if hp == 0:
            return True
        previous = sent[1]
        e = self.encoder.e
        projectile = self.encoder.ids[previous.card + 'Spell']
        return hp > 0 and hp <= previous.damage and any(
            u[e['kind']] == 3 and u[e['side']] == 0 and u[e['row']] == projectile
            and u[e['aim_x']] == previous.x and u[e['aim_y']] == previous.y for u in rows)

    def adjust(self, raw, mask, decision):
        cast = self.cast(raw, decision)
        if cast is None or self.scalar(raw, 'entity_overflow'):
            return decision
        schema = self.encoder.schema
        count = self.scalar(raw, 'entity_count')
        rows = raw[schema['header_ints']:].reshape(-1, schema['entity_ints'])[:count]
        hp = self.scalar(raw, 'enemy_' + cast.tower + '_hp')
        if self.covers_unit(rows, cast):
            return decision
        if self.already_finishing(raw, rows, cast.tower, hp) and mask[0]:
            replacement = dict(kind='WAIT', flat_action=0)
            reason = 'prior_lethal_tower_spell'
        elif cast.card == 'Arrows' and 0 < hp <= cast.damage:
            hand = raw[self.encoder.h['hand_card']]
            snow = (hand == self.encoder.ids['Snowball']).nonzero()[0]
            if len(snow) != 1:
                return decision
            slot = int(snow[0])
            action = 1 + slot * 576 + decision['row'] * 18 + decision['col']
            replacement = dict(kind='PLAY', flat_action=action, slot=slot, row=decision['row'],
                               col=decision['col'], card_vocab_id=int(hand[slot]), form=0)
            cheaper = self.cast(raw, replacement)
            if (not mask[action] or cheaper is None or cheaper.tower != cast.tower or cheaper.damage < hp
                    or self.scalar(raw, 'hand_cost', slot) >= self.scalar(raw, 'hand_cost', decision['slot'])):
                return decision
            reason = 'cheaper_lethal_tower_spell'
        else:
            return decision
        result = {k: v for k, v in decision.items() if k not in
                  ('kind', 'slot', 'row', 'col', 'flat_action', 'card_vocab_id', 'form', 'log_probability')}
        return dict(result, **replacement, policy_action=decision['flat_action'], spell_rule=reason,
                    policy_log_probability=decision.get('log_probability'))
