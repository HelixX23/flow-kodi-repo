"""Choose the local calendar day for the home strip, without fetching weather."""
import re
from datetime import datetime


def _sunset_minutes(label):
    """Kodi weather providers use regional clocks such as 16:25 or 04:25PM."""
    match = re.fullmatch(r"(\d{1,2})[:.](\d{2})(?:[:.][0-5]\d)?\s*(am|pm|uhr)?",
                         (label or "").strip(), re.IGNORECASE)
    if not match:
        return None
    hour, minute = int(match[1]), int(match[2])
    suffix = (match[3] or "").lower()
    if suffix in ("am", "pm"):
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if suffix == "pm" else 0)
    if hour > 23 or minute > 59 or (hour == 0 and minute == 0):
        return None
    return hour * 60 + minute


def _stale(updated, now):
    # Forecast.Updated is optional. Reject a clearly different date, accepting
    # both regional orders when they are ambiguous. A clock alone is fine.
    if not updated:
        return False
    if "T" in updated:
        try:
            stamp = datetime.fromisoformat(updated.strip().replace("Z", "+00:00"))
            return stamp.astimezone().date() != now.date()
        except (ValueError, OverflowError, OSError):
            pass
    date = re.search(r"\b(\d{4}|\d{1,2})[-./](\d{1,2})[-./](\d{4}|\d{1,2})\b",
                     updated)
    if not date:
        return False
    a, b, c = map(int, date.groups())
    if len(date[1]) == 4:
        return (a, b, c) != (now.year, now.month, now.day)
    if len(date[3]) == 4:
        return c != now.year or (a, b) not in ((now.day, now.month), (now.month, now.day))
    return False


def panel_day(now, today, sunset, updated=""):
    """Return 1 from local sunset until midnight, 0 at all other times."""
    minutes = _sunset_minutes(sunset)
    if minutes is not None and not _stale(updated, now):
        return int(now.hour * 60 + now.minute >= minutes)

    # With no usable sunset, only infer the end of generation if we have seen
    # production and the entire remaining forecast is known. A dark interval
    # or missing half-hours alone must not trigger the switch.
    if today["peak"] and today["remaining"] is not None:
        return int(now.hour >= 12 and today["remaining"] == 0)
    # Same evening fallback as Zuhause when there is no useful solar curve.
    return int(now.hour >= 20 and not today["remaining"])
