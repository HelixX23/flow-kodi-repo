# -*- coding: utf-8 -*-
"""Kamera-Schalter und Profile von Frigate, ohne Kodi.

Geschaltet wird über den WebSocket, das können alle Versionen. Frigate
bestätigt jede Änderung mit dem neuen Zustand. Bleibt das aus, hat es den
Befehl abgelehnt, etwa weil dem Benutzer die Rechte fehlen.
"""
import json
import time
from collections import namedtuple

from .client import pretty

ANSWER_SECONDS = 4
ACTIVITY_SECONDS = 1.5
NO_PROFILE = 'none'

# topic: Name im Befehl, activity: Name in der Zustandsmeldung,
# path: Ort in der Konfiguration
Feature = namedtuple('Feature', 'topic activity path')
FEATURES = (
    Feature('enabled', 'enabled', ()),
    Feature('detect', 'detect', ('detect',)),
    Feature('recordings', 'record', ('record',)),
    Feature('snapshots', 'snapshots', ('snapshots',)),
    Feature('audio', 'audio', ('audio',)),
    Feature('review_alerts', 'alerts', ('review', 'alerts')),
    Feature('review_detections', 'detections', ('review', 'detections')),
    Feature('ptz_autotracker', 'autotracking', ('onvif', 'autotracking')),
)
# Lassen sich nur einschalten, wenn sie in der Konfiguration eingerichtet sind
NEED_CONFIG = ('recordings', 'audio', 'ptz_autotracker')


def cameras(config):
    """{Name: Titel}, auch von Kameras, die gerade abgeschaltet sind."""
    found = []
    for name, camera in (config.get('cameras') or {}).items():
        camera = camera or {}
        if camera.get('enabled') is False and not camera.get('enabled_in_config'):
            continue
        order = (camera.get('ui') or {}).get('order') or 0
        found.append((order, name, camera.get('friendly_name') or pretty(name)))
    return {name: title for _, name, title in sorted(found)}


def states(config, activity=None):
    """{Kamera: {Schalter: an oder aus}}, nur was sich auch schalten lässt."""
    result = {}
    for camera in cameras(config):
        details = config['cameras'][camera] or {}
        reported = ((activity or {}).get(camera) or {}).get('config') or {}
        result[camera] = found = {}
        for feature in FEATURES:
            place = details
            for key in feature.path:
                place = (place or {}).get(key) or {}
            if feature.topic == 'enabled' and 'enabled_in_config' not in place:
                continue    # erst ab Frigate 0.16
            if feature.topic in NEED_CONFIG and not place.get(
                    'enabled_in_config', place.get('enabled')):
                continue
            state = reported.get(feature.activity, place.get('enabled'))
            if isinstance(state, bool):
                found[feature.topic] = state
    return result


def profiles(config):
    """{Name: Titel}, ab Frigate 0.18."""
    found = config.get('profiles')
    if not isinstance(found, dict):
        return {}
    return {name: (details or {}).get('friendly_name') or pretty(name)
            for name, details in found.items()}


def active_profile(answer):
    """Aus der Antwort von /api/profiles. None, wenn sie nichts dazu sagt."""
    if not isinstance(answer, dict):
        return None
    for key in ('active_profile', 'active'):
        if key in answer:
            value = answer[key]
            if isinstance(value, dict):
                value = value.get('name')
            return str(value or NO_PROFILE)
    return None


def may_switch(profile):
    """Ohne Auskunft gilt der Versuch als erlaubt, ältere Versionen haben keine."""
    role = profile.get('role') if isinstance(profile, dict) else None
    return role in (None, '', 'admin')


def read_activity(client, seconds=ACTIVITY_SECONDS):
    """Aktueller Zustand aller Kameras oder None, wenn Frigate ihn nicht meldet."""
    channel = client.open_websocket('/ws')
    try:
        _send(channel, 'onConnect', '')
        found = _wait(channel, 'camera_activity', seconds)
        return found if isinstance(found, dict) else None
    finally:
        channel.close()


def switch(client, camera, topic, active, seconds=ANSWER_SECONDS):
    """Rückgabe: ob Frigate den gewünschten Zustand bestätigt hat."""
    wanted = 'ON' if active else 'OFF'
    return _order(client, '{}/{}'.format(camera, topic), wanted, seconds)


def choose_profile(client, name, seconds=ANSWER_SECONDS):
    return _order(client, 'profile', name, seconds)


def _order(client, topic, wanted, seconds):
    channel = client.open_websocket('/ws')
    try:
        _send(channel, topic + '/set', wanted)
        until = time.monotonic() + seconds
        # Dazwischen kann noch eine Meldung mit dem alten Zustand kommen
        while time.monotonic() < until:
            state = _wait(channel, topic + '/state', until - time.monotonic())
            if state is not None and str(state) == wanted:
                return True
        return False
    finally:
        channel.close()


def _send(channel, topic, payload):
    channel.send_text(json.dumps({'topic': topic, 'payload': payload, 'retain': False}))


def _wait(channel, topic, seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        message = channel.receive(max(0.01, until - time.monotonic()))
        if message is None or topic.encode('utf-8') not in message:
            continue
        try:
            envelope = json.loads(message.decode('utf-8'))
            if envelope.get('topic') != topic:
                continue
            payload = envelope.get('payload')
            if isinstance(payload, str) and payload[:1] == '{':
                payload = json.loads(payload)
            return payload
        except (ValueError, AttributeError):
            continue
    return None
