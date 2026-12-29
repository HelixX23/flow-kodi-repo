"""Small transparent 1680 × 256 overlay for the 1080p Kodi home window.

All values come from the dashboard's snapshot. No Kodi or network calls here.
"""
import math
from datetime import datetime

from .dashboard import clock, number
from .display import Surface, measure, WHITE, GOLD, CYAN
from .home_chart import CARD, MUTED, draw_chart

SOFT = bytes.fromhex("d5e2e8ff")
RULE = bytes.fromhex("2f4957ff")
DIVIDER = bytes.fromhex("48606cff")
CLEAR = bytes(4)


def _logo(img):
    """Sun above the two rows of panels in the Solcast icon."""
    for i in range(7):
        a = i * math.pi / 6
        for r in range(14, 19):
            img.dot(44 + r * math.cos(a), 25 - r * math.sin(a), 1.7, GOLD)
    img.dot(44, 25, 10, GOLD)
    img.box(34, 25, 20, 10, CLEAR)
    for y in range(18):
        w = 14 + y // 3
        if y in (0, 1, 8, 9, 16, 17):
            img.box(44-w, 28+y, 2*w, 1, WHITE)
        else:
            for x in (-w, -w//3, w//3-2, w-2):
                img.box(44+x, 28+y, 2, 1, WHITE)


def _heading(img, now, names, info):
    _logo(img)
    img.text("Solcast", 79, 37, "DmB31")
    img.box(214, 11, 2, 30, DIVIDER)
    img.text("Solarprognose", 236, 36, "DmR27", SOFT)
    if len(names) == 1:
        legend = [(680, names[0], GOLD, 395)]
    else:
        legend = [(535, "Gesamt", WHITE, 120), (708, names[0], GOLD, 155),
                  (918, names[1], CYAN, 198)]
    for x, label, ink, limit in legend:
        img.box(x, 24, 30, 5, ink, 2)
        img.text(label, x + 43, 35, "DmR25", SOFT, maximum=limit)
    updated = info.get("updated")
    stamp = datetime.fromtimestamp(updated) if updated else None
    other_day = stamp and stamp.date() != now.date()
    time_label = stamp.strftime("%d.%m. %H:%M" if other_day else "%H:%M") if stamp else "–"
    img.text("Stand " + time_label, 1434, 35, "IntR22",
             GOLD if other_day or info.get("error") else MUTED, "right")
    img.box(1460, 11, 2, 30, DIVIDER)
    img.box(1487, 9, 52, 34, MUTED, 8)
    img.box(1489, 11, 48, 30, CLEAR, 6)
    img.text("OK", 1513, 34, "IntB22", WHITE, "center")
    img.text("Details", 1553, 35, "DmB25")


def _energy(img, total, following, field, day):
    title = "Morgen erwartet" if day else "Heute erwartet"
    if field == "remaining":
        title = "Heute noch erwartet"
    img.text(title, 54, 105, "DmB26", SOFT, bg=CARD)
    value = number(total[field])
    large = measure(value, "DmB78", -1.5) <= 216
    font, y = ("DmB78", 178) if large else ("DmB37", 163)
    w = img.text(value, 50, y, font, WHITE, spacing=-1.5, bg=CARD)
    img.text("kWh", 64+w, y-2, "DmR31", SOFT, bg=CARD)
    img.text("Übermorgen" if day else "Morgen", 54, 216, "DmR25", MUTED, bg=CARD)
    img.text(number(following["kwh"]) + " kWh", 355, 216, "DmB26", WHITE, "right", bg=CARD)


def _metrics(img, data, following, names, field, day):
    total = data[0]
    peak = total["peak"]
    peak_title = "Spitze " + clock(total["peak_time"]) if peak else "Spitze"
    current = ("Jetzt geschätzt", total["current"], "kW", None)
    maximum = (peak_title, peak, "kW", None)
    if len(names) == 2:
        # After the last productive half-hour, show the day's peak instead of 0 kW.
        finished = not total["partial"] and total["remaining"] == 0 and peak
        rows = [maximum if day or finished else current, (names[0], data[1][field], "kWh", GOLD),
                (names[1], data[2][field], "kWh", CYAN)]
    elif day:
        rows = [maximum, ("Bis 12 Uhr", total["before"], "kWh", None),
                ("Ab 12 Uhr", total["after"], "kWh", None)]
    else:
        # No duplicate site total. If the main figure already shows the
        # remaining energy, use the third line for tomorrow's peak instead.
        rows = [current, maximum, ("Heute noch", total["remaining"], "kWh", None)]
        if field == "remaining":
            rows[-1] = ("Spitze morgen", None if following["partial"] else following["peak"], "kW", None)
    for y, (label, value, unit, ink) in zip((102, 152, 202), rows):
        if ink:
            img.dot(1246, y, 7, ink)
        x = 1266 if ink else 1239
        val = number(value, 2 if unit == "kW" else 1)
        w = img.text(val, 1559, y+11, "DmB30", WHITE, "right", bg=CARD)
        img.text(unit, 1570, y+9, "DmR24", SOFT, bg=CARD)
        img.text(label, x, y+9, "DmR25", SOFT, maximum=1540-w-x, bg=CARD)


def render(week, names, stamp, info, day=0):
    """Show today (0) or tomorrow (1), keeping the update stamp relative to now."""
    img = Surface(1680, 256)
    now = datetime.fromtimestamp(stamp)
    data = week[day]
    total, following = data[0], week[day+1][0]
    rest_only = day == 0 and total["partial"] and total["remaining"] is not None
    field = "remaining" if rest_only else "kwh"
    _heading(img, now, names, info)
    img.box(20, 59, 1644, 184, CARD, 20)
    for x in (390, 1204):
        img.box(x, 86, 2, 130, RULE)
    _energy(img, total, following, field, day)
    draw_chart(img, data, now if day == 0 else None)
    _metrics(img, data, following, names, field, day)
    return img.png()
