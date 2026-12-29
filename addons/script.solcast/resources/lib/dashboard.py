"""Solcast dashboard in Kodi's 1920 x 1080 layout, rendered from cached intervals."""
import math
from datetime import datetime

from .display import Surface, measure, WHITE, GOLD, CYAN, PALE, DARK, ACCENTS

WEEKDAYS = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")
MONTHS = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli",
          "August", "September", "Oktober", "November", "Dezember")
SELECT = bytes.fromhex("30445bff")
MUTED = bytes.fromhex("93a9bfff")
BASE = bytes.fromhex("142335ff")
BAR = bytes.fromhex("25374cff")


def number(value, decimals=1):
    return "–" if value is None else format(value, ".{}f".format(decimals)).replace(".", ",")


def clock(hour):
    h, m = divmod(round(hour * 60), 60)
    return "{:02}:{:02}".format(h, m)


def _headline(img, now, labels, day, roof, week, names):
    data = week[day]
    stamp = "{}, {}. {}".format(WEEKDAYS[now.weekday()], now.day, MONTHS[now.month-1])
    img.text(stamp, 1660, 77, "IntR27", WHITE, "right", -.4)
    img.text(now.strftime("%H:%M"), 1836, 82, "IntB43", WHITE, "right", -.9)
    metrics = data[roof]
    accent = ACCENTS[roof]
    title = ("" if day < 2 else "Am ") + labels[day] + " erwartet"
    # Without a morning series, advertise only the still-covered future.
    rest_only = (day == 0 and metrics["partial"] and metrics["remaining"] is not None)
    if rest_only:
        title = "Heute noch erwartet"
    energy_field = "remaining" if rest_only else "kwh"
    tx = img.text(title, 87, 174, "DmR31", WHITE, spacing=-.35) + 99
    if roof:
        img.text("·  " + names[roof], tx, 174, "DmB31", accent, maximum=930-tx)
    value = number(metrics[energy_field])
    font, unit, spacing = "DmB130", "DmR54", -3
    if measure(value, font, spacing) > 324:
        font, unit, spacing = "DmB99", "DmR40", -2
    if measure(value, font, spacing) > 340:
        font, spacing = "DmB78", -1
    w = img.text(value, 80, 292, font, accent, spacing=spacing)
    img.text("kWh", 101+w, 289, unit, accent, spacing=-1)
    img.box(562, 197, 2, 96, bytes.fromhex("c7deef57"))
    for r in range(1, len(data)):
        y = 257 if len(data) == 2 else 229+(r-1)*56
        ink = WHITE if roof in (0, r) else MUTED
        img.dot(609, y-10, 8, ACCENTS[r])
        img.text(names[r], 636, y, "DmR27", ink, spacing=-.3, maximum=160)
        img.text(number(data[r][energy_field]), 895, y, "DmB30", ink, "right", -.55)
        img.text("kWh", 905, y, "DmR24", PALE)
    high = metrics["peak"]
    peak = ("Spitze ab " + clock(metrics["peak_time"])) if high else "Spitze"
    values = ([(87, "rise", "Bis 12 Uhr", number(metrics["before"]), "kWh"),
               (397, "set", "Ab 12 Uhr", number(metrics["after"]), "kWh")]
              if day else
              [(87, "flash", "Jetzt geschätzt", number(metrics["current"], 2), "kW"),
               (397, "dawn", "Heute noch", number(metrics["remaining"]), "kWh")])
    if rest_only:
        values[1] = (397, "dawn", "Morgen", number(week[1][roof]["kwh"]), "kWh")
    values.append((675, "max", peak, number(high, 2), "kW"))
    for x, icon, caption, value, unit in values:
        img.glyph(x-2, 355, "icons", icon, accent if roof else GOLD)
        img.text(caption, x+55, 365, "IntR24", PALE, spacing=-.3)
        w = img.text(value, x+54, 408, "DmB37", WHITE, spacing=-.7)
        img.text(unit, x+65+w, 407, "DmR27", WHITE, spacing=-.5)


def _week(img, labels, week, day, roof):
    highest = max(item[roof]["kwh"] or 0 for item in week) or 1
    for i, data in enumerate(week):
        cy = 579 + 55*i
        selected = i == day
        bg = SELECT if selected else None
        if selected:
            img.box(1227, cy-25, 590, 51, SELECT, 13)
            img.box(1227, cy-14, 5, 28, ACCENTS[roof], 2)
        img.text(labels[i], 1246, cy+9, "DmB25" if selected else "DmR25",
                 WHITE, spacing=-.3, bg=bg)
        x, width = 1417, 217
        img.box(x, cy-7, width, 14, BAR, 7)
        total = data[roof]["kwh"]
        if total:
            length = round(width*total/highest)
            if roof or len(data) == 2:
                img.box(x, cy-7, length, 14, ACCENTS[roof or 1], 7)
            else:
                first = round(width*data[1]["kwh"]/highest)
                second = length-first
                img.box(x, cy-7, first, 14, GOLD, 7)
                img.box(x+first, cy-7, second, 14, CYAN, 7)
                if first >= 7 and second >= 7:
                    img.box(x+first-7, cy-7, 6, 14, GOLD)
                    img.box(x+first+1, cy-7, 6, 14, CYAN)
                    img.box(x+first-1, cy-7, 2, 14, BAR)
        img.text(number(total), 1736, cy+9, "DmB26", WHITE, "right", -.3, bg=bg)
        img.text("kWh", 1745, cy+9, "DmR22", PALE, bg=bg)


def _curve(points, xscale, yscale, left=169, right=1123):
    """Monotonic cubic interpolation. Never connect missing half-hour periods."""
    result = {}
    coords = [(xscale(h), yscale(p) if p is not None else None) for h, p in points]
    for i in range(len(coords)-1):
        x1, v1 = coords[i]
        x2, v2 = coords[i+1]
        if v1 is None or v2 is None or points[i+1][0]-points[i][0] > .51:
            continue
        v0 = coords[i-1][1] if i else None
        v3 = coords[i+2][1] if i+2 < len(coords) else None
        d = v2-v1
        a, b = (v1-v0 if v0 is not None else d), (v3-v2 if v3 is not None else d)
        m1 = 2*a*d/(a+d) if a*d > 0 else 0
        m2 = 2*b*d/(b+d) if b*d > 0 else 0
        for x in range(max(left, round(x1)), min(right, round(x2))+1):
            t = max(0, min(1, (x-x1)/(x2-x1)))
            result[x] = v1 + d*t*t*(3-2*t) + t*(1-t)*((1-t)*m1-t*m2)
    for x, y in coords:
        if y is not None and left <= x <= right:
            result.setdefault(round(x), y)
    return result


def _graph(img, data, day, roof, names, now, empty):
    series = [roof] if roof else ([0, 1, 2] if len(data) == 3 else [1])
    legend = [625, 794, 974] if len(series) > 1 else [915]
    for r, x in zip(series, legend):
        img.box(x, 507, 30, 5, ACCENTS[r], 2)
        img.text(names[r], x+43, 518, "DmR24", WHITE, maximum=135 if len(series)>1 else 185)
    active = [h for r in series for h, p in data[r]["points"] if p]
    top = max((data[r]["peak"] or 0) for r in series)
    if not any(data[r]["peak"] is not None for r in series):
        img.text(empty or "Keine Werte für diesen Tag", 630, 719, "DmB31", WHITE, "center", maximum=968)
        img.text("Mit OK öffnest du das Menü.", 630, 775, "IntR24", PALE, "center")
        return
    lo = min(6, max(0, 2*math.floor((min(active)-.25)/2))) if active else 6
    hi = max(20, min(24, 2*math.ceil((max(active)+.25)/2))) if active else 20
    step = next((v for v in (.1, .2, .5, 1, 2, 2.5, 5, 10, 20, 25, 50, 100, 200, 500)
                 if top <= v*6), max(1, math.ceil(top/5)))
    levels = max(3, math.ceil(top/step))
    ceiling = levels*step
    xscale = lambda t: 169 + (t-lo)*954/(hi-lo)
    yscale = lambda v: 876 - 282*v/ceiling
    for i in range(levels+1):
        y = yscale(i*step)
        img.box(169, y, 955, 1 if i else 2, bytes.fromhex("364758ff"))
        label = number(i*step, 1 if i*step % 1 else 0)
        img.text(label, 146, y+7, "IntR22", PALE, "right")
    for h in range(lo, hi+1, 2 if hi-lo <= 20 else 4):
        img.text(clock(h), xscale(h), 921, "IntR22", PALE, "center", -.4)
    curves = {}
    for r in series:
        coords = curves[r] = _curve(data[r]["points"], xscale, yscale)
        ink = ACCENTS[r]
        alpha = (35 if not r else 78)
        v = max(1, 876-yscale(data[r]["peak"] or 0))
        gradient = [bytes([k])*283 for k in ink[:3]]
        gradient.append(bytes(min(alpha, round((283-j)*alpha/v)) for j in range(283)))
        for x, y in coords.items():
            img.shade(x, round(y), 876, gradient)
    # Restore the grid subtly inside the tinted areas.
    for i in range(1, levels):
        img.box(169, yscale(i*step), 955, 1, bytes.fromhex("425364ff"))
    for r, coords in curves.items():
        for x, y in coords.items():
            slope = (coords.get(x+1, y)-coords.get(x-1, y))*.5
            img.stroke(x, y, (4.9 if r else 5.2)*math.sqrt(1+slope*slope), ACCENTS[r])
    mark = data[roof]["peak_time"] if day else now.hour+now.minute/60
    if mark is not None and lo <= mark <= hi and (not day or data[roof]["peak"]):
        px = round(xscale(mark))
        for y in range(586, 876, 11):
            img.box(px-1, y, 2, 5, bytes.fromhex("edf5ffab"))
        for r, coords in curves.items():
            if px in coords:
                img.dot(px, coords[px], 9, DARK)
                img.dot(px, coords[px], 6, ACCENTS[r])
        img.box(px-45, 546, 90, 35, WHITE, 10)
        img.text(clock(mark), px, 571, "IntB22", DARK, "center", -.4, bg=WHITE)


def render(week, names, day, roof, stamp, info, message=""):
    """Build the transparent live layer. Names contains just the configured site labels."""
    img = Surface()
    now = datetime.fromtimestamp(stamp)
    labels = ["Heute", "Morgen"] + [WEEKDAYS[d[0]["date"].weekday()] for d in week[2:]]
    names = ["Gesamt"] + list(names)
    _headline(img, now, labels, day, roof, week, names)
    _week(img, labels, week, day, roof)
    _graph(img, week[day], day, roof, names, now, message)
    updated = info.get("updated")
    if updated:
        dt = datetime.fromtimestamp(updated)
        status = "Prognose vom " + dt.strftime("%d.%m. %H:%M")
        if stamp - updated > 86400:
            status = "Ältere " + status
    else:
        status = "Noch keine Prognose"
    issue = message or info.get("error")
    if issue:
        status = issue
    elif week[day][roof]["partial"]:
        status = "Lücken im Tagesverlauf · OK für Details"
    elif not info.get("automatic", True):
        status = "Manuell · " + status
    img.text(status, 1460, 1021, "IntR22", GOLD if issue else PALE, "right", -.25, maximum=595)
    img.box(1488, 999, 2, 27, bytes.fromhex("38495bff"))
    quota = "API heute (UTC)   {} / {}".format(info["used"], info["limit"])
    img.text(quota, 1834, 1021, "IntR22", PALE, "right", -.3)
    return img.png()
