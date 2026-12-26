# -*- coding: utf-8 -*-
"""Entscheidet, welche Frigate-Ereignisse neu sind und eingeblendet werden.

Bewusst ohne Kodi-Abhängigkeit, damit sich die Logik einzeln testen lässt.
"""
from collections import namedtuple
from datetime import datetime

ALERT = 'alert'
DETECTION = 'detection'

# Ein bereits beendetes Ereignis wird nur gezeigt, wenn es höchstens so alt
# ist. Sonst käme nach einer Netzstörung alles Verpasste auf einmal.
MAX_AGE_ENDED = 30

Segment = namedtuple('Segment', 'id camera severity start end labels names zones objects')


def parse_segment(item):
    data = item.get('data') or {}
    labels = []
    for label in list(data.get('objects') or []) + list(data.get('audio') or []):
        label = str(label).replace('-verified', '')
        if label and label not in labels:
            labels.append(label)
    names = []
    for name in data.get('sub_labels') or []:
        # je nach Version ein Text oder ein Paar aus Text und Trefferquote
        if isinstance(name, (list, tuple)):
            name = name[0] if name else ''
        if name and str(name) not in names:
            names.append(str(name))
    return Segment(
        id=str(item['id']),
        camera=str(item['camera']),
        severity=str(item.get('severity') or DETECTION),
        start=_timestamp(item.get('start_time')),
        end=_timestamp(item.get('end_time')),
        labels=tuple(labels),
        names=tuple(names),
        zones=tuple(str(zone) for zone in data.get('zones') or []),
        objects=tuple(str(item) for item in data.get('detections') or []),
    )


def _timestamp(value):
    if value is None or isinstance(value, (int, float)):
        return value
    try:
        return float(value)
    except ValueError:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()


class EventFilter:
    """Leere Auswahl bedeutet jeweils: alles."""

    def __init__(self, alerts_only=True, cameras=(), labels=(), zones=()):
        self.alerts_only = alerts_only
        self.cameras = frozenset(cameras)
        self.labels = frozenset(labels)
        self.zones = frozenset(zones)

    def matches(self, segment):
        if self.alerts_only and segment.severity != ALERT:
            return False
        if self.cameras and segment.camera not in self.cameras:
            return False
        if self.labels and not self.labels.intersection(segment.labels):
            return False
        if self.zones and not self.zones.intersection(segment.zones):
            return False
        return True


class EventTracker:
    """Merkt sich gesehene Ereignisse.

    Beim ersten Durchlauf wird nur der Bestand aufgenommen, damit beim Start
    von Kodi nicht alte Ereignisse aufpoppen. Uhrzeiten vergleicht der Tracker
    ausschließlich mit der Serverzeit, die Uhr des Kodi-Geräts spielt keine
    Rolle.
    """

    def __init__(self, event_filter):
        self._filter = event_filter
        self._known = set()
        self._running = {}
        self._primed = False

    def set_filter(self, event_filter):
        """Neue Filter gelten ab dem nächsten Ereignis, nicht rückwirkend."""
        self._filter = event_filter
        self._primed = False

    def update(self, items, server_now=None):
        """Verarbeitet eine vollständige Abfrage.

        Rückgabe: (neue Ereignisse, laufende Ereignisse je Kamera).
        """
        fresh, listed = [], set()
        self._running = {}
        for item in items:
            segment = self._parse(item)
            if segment is None:
                continue
            listed.add(segment.id)
            if not self._filter.matches(segment):
                continue
            if segment.end is None:
                # Liste ist nach Beginn absteigend sortiert: das neueste zählt
                self._running.setdefault(segment.camera, segment)
            if self._is_new(segment, server_now):
                fresh.append(segment)
        self._primed = True
        if len(self._known) > 1000:
            self._known = {key for key in self._known if key[0] in listed}
        fresh.reverse()  # älteste zuerst, damit das neueste oben landet
        return fresh, dict(self._running)

    def push(self, item, server_now=None):
        """Verarbeitet eine einzelne Sofortmeldung, Rückgabe wie bei update()."""
        segment = self._parse(item)
        if segment is None or not self._filter.matches(segment):
            return [], dict(self._running)
        current = self._running.get(segment.camera)
        if segment.end is None:
            if current is None or (segment.start or 0) >= (current.start or 0):
                self._running[segment.camera] = segment
        elif current is not None and current.id == segment.id:
            del self._running[segment.camera]
        fresh = [segment] if self._is_new(segment, server_now) else []
        return fresh, dict(self._running)

    @staticmethod
    def _parse(item):
        try:
            return parse_segment(item)
        except (AttributeError, KeyError, TypeError, ValueError):
            return None

    def _is_new(self, segment, server_now):
        # Die Stufe gehört zum Schlüssel: Wird aus einer Erkennung ein Alarm,
        # soll das Bild noch einmal erscheinen.
        key = (segment.id, segment.severity)
        if key in self._known:
            return False
        self._known.add(key)
        return self._primed and not self._is_stale(segment, server_now)

    @staticmethod
    def _is_stale(segment, server_now):
        if segment.end is None or server_now is None:
            return False
        return server_now - segment.end > MAX_AGE_ENDED
