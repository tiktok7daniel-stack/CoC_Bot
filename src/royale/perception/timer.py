"""Battle countdown: the released readers, plus a fixed-position read when their locator finds nothing."""
import re

# Digits of the countdown on the 1080x2400 reading frame, below the "Time left:" label.
TIMER_DIGITS = (slice(56, 108), slice(934, 1053))


def visible_timer(frame, released):
    """released(frame) -> (original, expert, overtime): the released readers.
    Their answer, or the fixed timer position when their locator finds nothing (narrow 1:11)."""
    from cr_bot.vision import timer

    original, expert, overtime = released(frame)
    if timer.parse_time_left_s(original) or timer.parse_time_left_s(expert):
        return original, expert, overtime
    crop = frame[TIMER_DIGITS]
    digits = re.sub(r"[^0-9]", "", timer.read_number_from_roi(
        crop, timer.EXPERT_TEMPLATES, semicolon=True, digit_mode="timer") or "")
    # Exactly M SS; the countdown tracker still has to find it consistent with the frames around it.
    if not re.fullmatch(r"[0-3][0-5][0-9]", digits):
        return original, expert, overtime
    text = f"{digits[0]}:{digits[1:]}"
    return text, text, bool(timer._measure_timer_text_red_ratio(crop) >= 0.35)
