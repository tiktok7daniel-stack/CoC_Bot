"""Original Royale placement validation and a geometry-only execution preview."""
from time import monotonic

from royale.observation_contract import proposal_target

MAX_PLAY_FRAME_AGE = 0.65


def automation_available(app_settings):
    """The legacy runner is validated only for the existing emulator Farmer path."""
    selection = app_settings.get("royale_model_selection", {})
    return (app_settings.get("royale_live_source") not in {"usb", "wifi"}
            and isinstance(selection, dict) and selection.get("model", "original") == "original")


def phone_display_point(target, frame_size, display_size):
    """Project a portrait source point to the Android display when both share the same bounds."""
    from royale.mumu_capture import portrait_point, portrait_size

    if not portrait_size(*frame_size) or not portrait_size(*display_size):
        return None
    fw, fh = frame_size
    dw, dh = display_size
    if abs(fw - fh * dw / dh) > 2:
        return None
    point = proposal_target(target, "screen_fraction")
    return portrait_point(dw, dh, point) if point is not None else None


class PhoneBattleInput:
    """Routes a vetted play to an explicitly supplied test input transport.

    The Live session owns no input transport. A separately validated runtime can
    supply a target-bound transport without changing the engine or frame producer.
    """
    def __init__(self, target, dispatch, latest_geometry):
        self.target = target
        self.dispatch = dispatch
        self.latest_geometry = latest_geometry

    def play(self, card, placement):
        target, frame_size, display_size, captured = self.latest_geometry()
        if not target or target != self.target or not 0 <= monotonic() - captured <= MAX_PLAY_FRAME_AGE:
            raise ConnectionError("The Android input frame is stale or disconnected")
        points = tuple(phone_display_point(point, frame_size, display_size) for point in (card, placement))
        if None in points:
            raise ValueError("The Android display and frame coordinates do not match")
        self.dispatch(target, *points)


def play_rejection(brain, move, hand, ready, elixir, frame_age):
    """Check the final move after the engine and card rules have adjusted it."""
    from royale.brain import card

    if frame_age > MAX_PLAY_FRAME_AGE:
        return "stale frame"
    slot = move["slot"]
    if not 0 <= slot < len(hand) or slot not in ready or hand[slot] != move["card"]:
        return "hand slot changed or unavailable"
    if not card(move["card"]).get("cost", 11) <= elixir:
        return "insufficient elixir"
    if not brain.legal(*move["tile"], move["card"]):
        return "illegal tile"
    return None


def farmer_preview(move, brain, hand, ready, elixir, frame_age):
    """Plan positions for a current calibrated Farmer frame without sending input."""
    from royale.eyes import card_xy, tile_xy

    target = proposal_target(move.get("tile"), "farmer_tile")
    if target is None:
        return {"status": "invalid_geometry"}
    rejected = play_rejection(brain, move, hand, ready, elixir, frame_age)
    if rejected:
        return {"status": "rejected", "reason": rejected}
    return {"status": "control_disabled", "space": "farmer_screen",
            "card_at": card_xy(move["slot"]), "target_at": tile_xy(*target)}
