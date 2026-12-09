"""Deck identity from the reviewed FirstLight V4 record."""
import json
import math


EVERLIGHT_DELAY_TICKS = 20

HOG_IDS = frozenset((26000021, 27000000, 26000014, 26000010, 26000038, 26000030, 28000000, 28000011))


def reviewed_deck(record, model_id):
    if record.get("source") != "annotated_offline_replay":
        raise ValueError("A reviewed offline V4 replay record is required.")
    episode = record["episode"]
    raw = record["observations"]
    if not raw or type(raw[0].get("owner")) is not int or raw[0]["owner"] not in (0, 1):
        raise ValueError("The replay needs an explicit actor at the opening.")
    if model_id == "everlight" and record.get("command_execution_delay_ticks") != EVERLIGHT_DELAY_TICKS:
        raise ValueError("Everlight requires a reviewed record with the native 20-tick command delay.")
    actor = raw[0]["owner"]
    for owner in (0, 1):
        deck = episode[f"deck{owner}"]
        forms = episode.get("tags", {}).get(f"deck{owner}_form_availability")
        if len(deck) != 8 or any(type(card) is not int or card <= 0 for card in deck) or len(set(deck)) != 8:
            raise ValueError("The replay needs two exact eight-card decks.")
        if not isinstance(forms, (list, tuple)) or len(forms) != 8 or any(
            type(form) is not int or form not in (0, 1, 2, 3) for form in forms
        ):
            raise ValueError("Both equipped form masks must be explicit in the replay.")
    deck = tuple(episode[f"deck{actor}"])
    forms = tuple(episode["tags"][f"deck{actor}_form_availability"])
    if model_id.startswith("hog-specialist-") and (set(deck) != HOG_IDS or any(forms)):
        raise ValueError("This specialist preview requires base-card Hog 2.6.")
    return actor, deck, forms


def validate_delayed_observation(raw):
    """Reject missing delayed state even when upstream defaults would accept it."""
    pending = raw.get("pending_actions")
    if not isinstance(pending, list):
        raise ValueError("Everlight requires an explicit actor-only pending action list on every observation.")
    if any(item["action"]["owner"] != raw["owner"] for item in pending):
        raise ValueError("A FAIR Everlight observation cannot expose the opponent's pending actions.")
    reasons = raw["action_mask"].get("reasons", {})
    for field in ("effective_elixir", "reserved_elixir"):
        value = reasons.get(field)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError(f"Everlight requires an explicit {field} measurement.")


def load_reviewed_deck(path, model_id):
    return reviewed_deck(json.loads(path.read_text(encoding="utf-8-sig")), model_id)
