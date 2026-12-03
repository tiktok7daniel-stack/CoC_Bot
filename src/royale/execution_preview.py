"""Original Royale placement validation and a geometry-only execution preview."""
from royale.observation_contract import proposal_target

MAX_PLAY_FRAME_AGE = 0.65


def automation_available(app_settings):
    """Only the existing, explicitly selected Farmer path can issue game input."""
    selection = app_settings.get("royale_model_selection", {})
    return isinstance(selection, dict) and selection.get("model", "original") == "original"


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
