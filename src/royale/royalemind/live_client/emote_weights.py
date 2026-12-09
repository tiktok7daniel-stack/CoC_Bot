"""Crownlab compatibility implementation for a dependency absent from both archives.

Contract documented by SessionRequest: None or eight integer weights in 0..100.
No gestures are enabled by this module.
"""


def clean_emote_slot_weights(value):
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 8:
        raise ValueError("Emote weights must contain eight integers")
    if any(type(n) is not int or not 0 <= n <= 100 for n in value):
        raise ValueError("Emote weights must be integers from 0 to 100")
    values = list(value)
    # Verified against the original helper in the supplied worker's Python archive.
    return None if values[0] > 0 and all(n == values[0] for n in values) else values


def emote_slots_off(value):
    weights = clean_emote_slot_weights(value)
    return weights is not None and not any(weights)
