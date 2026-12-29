"""Convert Solcast PT30M mean power into seven local calendar days.

The keys in each series are exclusive UTC interval ends (Unix seconds).
All energy calculations use elapsed seconds. Local wall time is used only
to find the day and noon boundaries and to label the graph.
"""

from datetime import datetime, time, timedelta
from math import fsum, isfinite


PERIOD = 1800


def _hour(stamp):
    wall = datetime.fromtimestamp(stamp)
    return wall.hour + wall.minute / 60 + wall.second / 3600


def _index(rows):
    # A missing or invalid observation is a gap, never evidence of 0 kW.
    values = {}
    for end, power in rows:
        if (isinstance(power, (int, float)) and isfinite(power) and power >= 0
                and end % PERIOD == 0):
            values[end] = float(power)
    return values


def _energy(slots, start, stop):
    """Return kWh for [start, stop) only when every second is covered."""
    parts = []
    for left, right, power in slots:
        seconds = min(stop, right) - max(start, left)
        if seconds > 0:
            if power is None:
                return None
            parts.append(seconds * power)
    return fsum(parts) / 3600 if parts else None


def _curve(slots):
    # Merge repeated clock labels at the autumn DST transition only in
    # the plot. The energy integrals still use both physical intervals.
    points = {}
    for left, right, power in slots:
        hour = _hour((left + right) / 2)
        points.setdefault(hour, []).append(power)
    return [(hour, None if None in values else fsum(values) / len(values))
            for hour, values in sorted(points.items())]


def _summary(day, start, noon, stop, now, values):
    # The first/last interval can straddle midnight in quarter-hour zones.
    first = start - start % PERIOD
    slots = [(max(start, t), min(stop, t + PERIOD), values.get(t + PERIOD))
             for t in range(first, stop, PERIOD)]
    peak = peak_time = current = None
    for left, right, power in slots:
        if left <= now < right:
            current = power
        if power is not None and (peak is None or power > peak):
            peak = power
            peak_time = _hour(left)
    total = _energy(slots, start, stop)
    return {
        "date": day,
        "points": _curve(slots),
        "kwh": total,
        "current": current,
        "remaining": _energy(slots, now, stop) if start <= now < stop else None,
        "before": _energy(slots, start, noon),
        "after": _energy(slots, noon, stop),
        "peak": peak,
        "peak_time": peak_time,
        "partial": total is None,
    }


def build(series, now):
    """Return [day][combined, site 1, ...] in the supplied site order.

    A combined interval requires data for every roof. A partial day can
    still show the highest known interval and any fully covered sub-period.
    No past or future samples are extrapolated into unobserved periods.
    """
    sites = [_index(rows) for rows in series]
    common = set(sites[0]).intersection(*sites[1:]) if sites else set()
    combined = {end: fsum(site[end] for site in sites) for end in common}
    today = datetime.fromtimestamp(now).date()
    week = []
    for offset in range(7):
        day = today + timedelta(days=offset)
        midnight = datetime.combine(day, time.min)
        start = int(midnight.timestamp())
        noon = int((midnight + timedelta(hours=12)).timestamp())
        stop = int((midnight + timedelta(days=1)).timestamp())
        week.append([_summary(day, start, noon, stop, now, values)
                     for values in [combined] + sites])
    return week
