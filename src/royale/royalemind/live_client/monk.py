"""Playable tiles exposed to a currently visible Monk reflection field."""
import numpy as np

# 16.635.8 area_effect_objects.Deflect.Radius and projectile DeflectRadius.
FIELD_RADIUS = 1500
IMPACT_RADII = {
    'Fireball': 700, 'Arrows': 1400, 'Rocket': 1000, 'GoblinBarrel': 800,
    'Snowball': 700, 'GoblinPartyRocket': 1000,
}
# Rolling projectiles sweep a box from the cast point toward the enemy.
# (forward range, horizontal half-width, vertical half-height)
ROLLS = {'Log': (10100, 1950, 600), 'BarbLog': (4500, 1300, 600)}
_TILE_X = np.tile(np.arange(18, dtype=np.int64) * 1000 + 500, 32)
_TILE_Y = np.repeat(np.arange(32, dtype=np.int64) * 1000 + 500, 18)


def unsafe_tiles(card, form, centers):
    """Return a row-major mask in the player's frame, or None if unaffected."""
    roll = ROLLS.get(card)
    if card == 'Snowball' and form == 1:
        roll = (4000, 0, 0)
    if not centers or (roll is None and card not in IMPACT_RADII):
        return None

    blocked = np.zeros(576, dtype=bool)
    for x, y in centers:
        dx = np.abs(_TILE_X - x)
        dy = y - _TILE_Y
        if card in IMPACT_RADII:
            radius_sq = (FIELD_RADIUS + IMPACT_RADII[card])**2
            blocked |= dx**2 + dy**2 < radius_sq
            if card == 'GoblinBarrel' and form == 1:
                decoy_dx = np.abs((18000 - _TILE_X) - x)
                blocked |= decoy_dx**2 + dy**2 < radius_sq
        if roll:
            length, width, height = roll
            gap_x = np.maximum(0, dx - width)
            gap_y = np.maximum(0, np.maximum(-dy, dy - length) - height)
            radius = FIELD_RADIUS + (700 if card == 'Snowball' else 0)
            blocked |= gap_x**2 + gap_y**2 < radius**2
    return blocked


def visual_deflectors(markers, monks):
    """The bundled detector has only Deflect__own. Match the aura to its carrier."""
    fields = []
    for marker in markers:
        owners = {m['owner'] for m in monks
                  if (m['x'] - marker['x'])**2 + (m['y'] - marker['y'])**2 <= FIELD_RADIUS**2}
        if len(owners) == 1:
            fields.append(dict(marker, owner=owners.pop()))
    return fields
