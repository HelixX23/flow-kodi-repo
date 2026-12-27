# -*- coding: utf-8 -*-
"""Durchgehende Aufnahmen, in Abschnitte von fünf Minuten geteilt, ohne Kodi.

Je Abschnitt entsteht ein Eintrag wie bei einem Ereignis. So passen Bilder,
Vorschau und Wiedergabe aus archive.py unverändert.
"""
from calendar import timegm
from collections import namedtuple
from urllib.parse import quote

from . import archive
from .tracker import ALERT, DETECTION, Segment

HOUR = 3600
BLOCK = 300
# So viele Stunden mit Aufnahmen kommen auf einmal in die Liste
HOURS_AT_ONCE = 3
# Kürzere Reste am Rand eines Abschnitts lohnen keinen Eintrag
SHORTEST = 5
PICTURE_HEIGHT = 180

Hour = namedtuple('Hour', 'start events')


def hours(client, camera):
    """Stunden mit Aufnahmen, älteste zuerst."""
    found = []
    for day in client.recording_summary(camera):
        for hour in day.get('hours') or ():
            try:
                # Ohne strptime(), das in Kodi nur beim ersten Aufruf funktioniert
                begin = timegm(tuple(int(part) for part in day['day'].split('-'))
                               + (int(hour['hour']), 0, 0))
                count = int(hour.get('events') or 0)
            except (AttributeError, KeyError, TypeError, ValueError):
                continue
            if hour.get('duration', 1):
                found.append(Hour(begin, count))
    return sorted(found)


def load(client, camera, known, begin, now):
    """Abschnitte ab einem Zeitpunkt. Rückgabe: (Einträge, wo es weitergeht oder None)."""
    wanted = [hour.start for hour in known if hour.start + HOUR > begin]
    entries = []
    for number in range(0, len(wanted), HOURS_AT_ONCE):
        part = wanted[number:number + HOURS_AT_ONCE]
        entries = blocks(client, camera, max(begin, part[0]), min(now, part[-1] + HOUR))
        if entries:
            follows = wanted[number + HOURS_AT_ONCE:]
            return entries, follows[0] if follows else None
    return entries, None


def blocks(client, camera, begin, end):
    if end <= begin:
        return []
    spans = {}
    for item in client.recordings(camera, begin, end):
        start, stop = max(begin, item['start_time']), min(end, item['end_time'])
        # Eine Aufnahme kann über die Grenze zweier Abschnitte reichen
        while start < stop:
            number = int(start // BLOCK)
            limit = min(stop, (number + 1) * BLOCK)
            first, last = spans.get(number, (start, limit))
            spans[number] = min(first, start), max(last, limit)
            start = limit
    events = archive.load(client, (camera,), (ALERT, DETECTION),
                          before=end, after=begin, limit=500)[0]
    return [_entry(camera, *spans[number], events=events) for number in sorted(spans)
            if spans[number][1] - spans[number][0] >= SHORTEST]


def _entry(camera, start, end, events):
    inside = [entry.segment for entry in events if entry.segment.start < end
              and (entry.segment.end is None or entry.segment.end > start)]
    severity = ''
    if inside:
        severity = ALERT if any(item.severity == ALERT for item in inside) else DETECTION

    def together(field):
        return tuple(dict.fromkeys(
            value for item in reversed(inside) for value in getattr(item, field)))
    segment = Segment(
        id='{}-{}'.format(camera, int(start // BLOCK)), camera=camera, severity=severity,
        start=start, end=end, labels=together('labels'), names=together('names'),
        zones=together('zones'), objects=())
    return archive.Entry(segment, '/api/{}/recordings/{:.3f}/snapshot.jpg?height={}'.format(
        quote(camera, safe=''), start + 1, PICTURE_HEIGHT))


def parts(entries, longest):
    """Teile für die Wiedergabe vom ersten Eintrag bis zur nächsten Lücke."""
    result, previous = [], None
    for entry in entries:
        start, end = entry.segment.start, entry.segment.end
        if previous is not None and start - previous > SHORTEST:
            break
        previous = end
        while end - start > longest * 1.25:
            result.append((start, start + longest))
            start += longest
        result.append((start, end))
    return result
