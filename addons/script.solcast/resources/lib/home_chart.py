"""Solcast power curves for the 1680 × 256 home strip, using cached half-hours."""
import math
from functools import lru_cache

from .dashboard import _curve, clock
from .display import ACCENTS, WHITE, measure

# The strip begins at (176, 792) on the skin's Full HD canvas.
LEFT, RIGHT = 654 - 176, 1330 - 176
TOP, BOTTOM = 878 - 792, 983 - 792
CARD = bytes.fromhex("0b2230ff")
MUTED = bytes.fromhex("a9c0caff")
GRID = bytes.fromhex("304c5dff")
BASE = bytes.fromhex("46606fff")


def _hours(active):
    """Allow room around the productive hours, with at most seven time labels."""
    lo, hi = 7, 17
    if active:
        lo = max(0, min(lo, math.floor(min(active) - .5)))
        hi = min(24, max(hi, math.ceil(max(active) + .5)))
    step = 2 if hi-lo <= 12 else (3 if hi-lo <= 15 else 4)
    span = math.ceil((hi-lo)/step)*step
    lo = min(24-span, max(0, (hi+lo-span)//2))
    return lo, lo+span, step


@lru_cache(maxsize=8)
def _gradient(mask):
    """Pre-blend the overlapping areas against the opaque background once."""
    rows = []
    for y in range(TOP, BOTTOM):
        rgb = list(CARD[:3])
        for i, ink in enumerate(ACCENTS):
            if mask & (1 << i):
                alpha = (.15 if i == 0 else .52) * (BOTTOM-y)/(BOTTOM-TOP)
                rgb = [round(a + (b-a)*alpha) for a, b in zip(rgb, ink)]
        rows.append((*rgb, 255))
    return tuple(bytes(channel) for channel in zip(*rows))


def draw_chart(img, data, now):
    """Draw the selected day's estimates. Pass no current time for tomorrow."""
    indices = (0, 1, 2) if len(data) == 3 else (1,) if len(data) == 2 else ()
    peaks = [data[i]["peak"] for i in indices if data[i]["peak"] is not None]
    if not peaks:
        day = "morgen" if now is None else "heute"
        img.text("Keine Prognose für " + day, (LEFT+RIGHT)//2, 148, "DmR25",
                 MUTED, "center", bg=CARD)
        return
    active = [h for i in indices for h, p in data[i]["points"] if p]
    lo, hi, step = _hours(active)
    high = max(peaks)
    unit = .2 if high <= 1 else 1 if high <= 10 else 2 if high <= 20 else 10
    ceiling = max(1, math.ceil(high/unit))*unit

    def xscale(h):
        return LEFT + (h-lo)*(RIGHT-LEFT)/(hi-lo)

    def yscale(value):
        return BOTTOM - value/ceiling*(BOTTOM-TOP)

    for h in range(lo, hi+1, step):
        img.text(clock(h), xscale(h), 223, "IntR22", MUTED, "center", -.4, bg=CARD)
    for value in (0, ceiling/2, ceiling):
        label = format(value, "g").replace(".", ",")
        if value == ceiling:
            label += " kW"
        if measure(label, "IntR22", -.5) > 71:
            label = label.replace(" ", "")
        img.text(label, LEFT-12, yscale(value)+7, "IntR22", MUTED, "right",
                 -.5, maximum=73, bg=CARD)

    curves = {i: _curve(data[i]["points"], xscale, yscale, LEFT, RIGHT) for i in indices}
    for x in range(LEFT, RIGHT+1):
        mask = 0
        for y, i in sorted((round(c[x]), i) for i, c in curves.items() if x in c):
            mask |= 1 << i
            img.shade(x, y, BOTTOM, _gradient(mask))
    for y in (TOP, (TOP+BOTTOM)//2, BOTTOM):
        img.box(LEFT, y, RIGHT-LEFT+1, 1, BASE if y == BOTTOM else GRID)
    for i, coords in curves.items():
        for x, y in coords.items():
            slope = (coords.get(x+1, y)-coords.get(x-1, y))*.5
            width = (3.5 if i else 4.5)*math.hypot(1, slope)
            img.stroke(x, y, width, ACCENTS[i], blend=True)

    # No time marker for tomorrow, at night, or in a gap in both series.
    if now is None:
        return
    px = round(xscale(now.hour + now.minute/60))
    if not any((data[i]["current"] or 0) > 0 and px in c for i, c in curves.items()):
        return
    for y in range(TOP-4, BOTTOM, 11):
        img.box(px, y, 2, 5, WHITE)
    for i, coords in curves.items():
        if px in coords:
            img.dot(px, coords[px], 7, CARD)
            img.dot(px, coords[px], 5, ACCENTS[i])
