# -*- coding: utf-8 -*-
"""Einstellungen je Kamera, Ruhezeiten und Mindestdauer.

Ohne Kodi-Abhängigkeit, damit sich die Regeln einzeln testen lassen.
"""
import json
from collections import namedtuple

QUIET_OFF, QUIET_HIDE, QUIET_SILENT, QUIET_PERSONS = range(4)

# Einträge, die eine Kamera abweichend festlegen darf
CAMERA_KEYS = ('position', 'width', 'duration', 'sound', 'pause', 'min_seconds', 'quiet')

Look = namedtuple('Look', 'position width duration sound pause min_seconds ignores_quiet')


def read_overrides(text):
    """Liest die gespeicherten Abweichungen, Unbrauchbares fällt weg."""
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    result = {}
    for camera, values in data.items():
        if isinstance(values, dict):
            kept = {key: value for key, value in values.items()
                    if key in CAMERA_KEYS and isinstance(value, int)}
            if kept:
                result[camera] = kept
    return result


def write_overrides(overrides):
    return json.dumps({camera: values for camera, values in overrides.items() if values},
                      sort_keys=True, separators=(',', ':'))


class Rules:
    def __init__(self, defaults, overrides=None, quiet_mode=QUIET_OFF,
                 quiet_start='22:00', quiet_end='06:00'):
        self._defaults = defaults
        self._overrides = overrides or {}
        self._quiet_mode = quiet_mode
        self._start = minutes(quiet_start)
        self._end = minutes(quiet_end)

    def look(self, camera):
        """Die für diese Kamera gültigen Werte."""
        own = self._overrides.get(camera, {})
        base = self._defaults
        return Look(
            position=own.get('position', base.position),
            width=own.get('width', base.width),
            duration=own.get('duration', base.duration),
            sound=bool(own.get('sound', base.sound)),
            pause=bool(own.get('pause', base.pause)),
            min_seconds=own.get('min_seconds', base.min_seconds),
            ignores_quiet=bool(own.get('quiet', base.ignores_quiet)))

    def is_quiet(self, now):
        """now: Minuten seit Mitternacht."""
        if self._quiet_mode == QUIET_OFF or None in (self._start, self._end):
            return False
        if self._start <= self._end:
            return self._start <= now < self._end
        return now >= self._start or now < self._end

    def decide(self, segment, now):
        """Rückgabe: Look zum Anzeigen oder None, wenn Ruhe herrschen soll."""
        look = self.look(segment.camera)
        if look.ignores_quiet or not self.is_quiet(now):
            return look
        if self._quiet_mode == QUIET_HIDE:
            return None
        if self._quiet_mode == QUIET_PERSONS and not is_person(segment):
            return None
        if self._quiet_mode == QUIET_SILENT:
            return look._replace(sound=False)
        return look


def is_person(segment):
    return bool({'person', 'face'}.intersection(segment.labels))


def minutes(text):
    """'22:00' oder '22:00:00' in Minuten seit Mitternacht."""
    try:
        hours, minute = str(text).split(':')[:2]
        value = int(hours) * 60 + int(minute)
    except ValueError:
        return None
    return value if 0 <= value < 1440 else None


def longest_presence(objects, server_now):
    """Wie lange das ausdauerndste Objekt zu sehen war, in Sekunden."""
    longest = 0.0
    for item in objects:
        start, end = item.get('start_time'), item.get('end_time')
        if isinstance(start, (int, float)):
            until = end if isinstance(end, (int, float)) else server_now
            longest = max(longest, until - start)
    return longest
