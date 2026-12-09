"""Original Royale placement validation and a geometry-only execution preview."""
from time import monotonic

from royale.observation_contract import proposal_target

MAX_PLAY_FRAME_AGE = 0.65


def automation_available(app_settings, account=None, royale_settings=None):
    """Keep normal play limited to Farmer and allow an isolated Training Camp policy trial."""
    selection = app_settings.get("royale_model_selection", {})
    if not isinstance(selection, dict):
        return False
    model = selection.get("model", "original")
    if model == "original":
        return True
    from os import environ

    return (isinstance(model, str) and model.startswith("royale_policy_")
            and bool(account) and account == environ.get("CLASH_FARMER_POLICY_TEST_ACCOUNT")
            and bool(royale_settings and royale_settings.get("training_camp"))
            and not royale_settings.get("watch_only")
            and app_settings.get("royale_emulator") == "mumu"
            and account in (app_settings.get("royale_emulator_links") or {}).get("mumu", {}))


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
