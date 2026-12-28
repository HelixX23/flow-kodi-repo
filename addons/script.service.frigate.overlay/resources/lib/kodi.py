# -*- coding: utf-8 -*-
"""Gemeinsame Helfer rund um die Kodi-Schnittstelle."""
import json
import os

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from .client import FrigateClient, FrigateError, normalize_url
from .keymaps import ADDON_ID
from .layout import BESIDE, TOP_LEFT, TOP_RIGHT
from .rules import Look, Rules, read_overrides
from .tracker import EventFilter


# Frigate-Bezeichnung -> Nummer des übersetzten Textes
LABEL_TEXTS = {
    'person': 30500, 'car': 30501, 'dog': 30502, 'cat': 30503,
    'bird': 30504, 'bicycle': 30505, 'motorcycle': 30506, 'truck': 30507,
    'bus': 30508, 'package': 30509, 'face': 30510, 'license_plate': 30511,
    'bark': 30512, 'speech': 30513, 'scream': 30514, 'yell': 30515,
    'fire_alarm': 30516, 'horse': 30517, 'deer': 30518, 'fox': 30519,
    'raccoon': 30520, 'squirrel': 30521, 'rabbit': 30522, 'waste_bin': 30523,
    'bbq_grill': 30524, 'robot_lawnmower': 30525, 'umbrella': 30526,
    'backpack': 30527, 'suitcase': 30528, 'doorbell': 30529,
}

ERROR_TEXTS = {
    FrigateError.UNREACHABLE: 30430,
    FrigateError.AUTH: 30431,
    FrigateError.TOO_MANY: 30898,
    FrigateError.CERTIFICATE: 30432,
    FrigateError.NEEDS_HTTPS: 30433,
    FrigateError.NEEDS_HTTP: 30434,
    FrigateError.TOO_OLD: 30435,
    FrigateError.BAD_ANSWER: 30436,
    FrigateError.NOT_FOUND: 30436,
    FrigateError.FORBIDDEN: 30437,
}


def addon():
    # Bewusst jedes Mal neu: ein gemerktes Objekt liefert alte Einstellungen.
    return xbmcaddon.Addon(ADDON_ID)


def log(message, level=xbmc.LOGINFO):
    xbmc.log('[{}] {}'.format(ADDON_ID, message), level)


def text(number):
    return addon().getLocalizedString(number)


def media(name):
    return os.path.join(
        xbmcvfs.translatePath(addon().getAddonInfo('path')), 'resources', 'media', name)


def recordings_folder():
    """Ablage für geladene Aufnahmen und Vorschaubilder."""
    return os.path.join(xbmcvfs.translatePath('special://temp/'), 'frigate-overlay')


def notify(heading, message, error=False, seconds=6):
    icon = xbmcgui.NOTIFICATION_ERROR if error else addon().getAddonInfo('icon')
    xbmcgui.Dialog().notification(heading, message, icon, seconds * 1000, False)


def toggle_pause():
    """Hält an oder setzt fort, ohne darauf zu warten.

    xbmc.Player().pause() und stop() halten ganz Python an, bis die Oberfläche
    sie ausgeführt hat. Beendet Kodi gerade das Addon, warten beide aufeinander.
    """
    xbmc.executebuiltin('PlayerControl(Play)')


def open_settings():
    """Öffnet die Einstellungen, ohne dass ein Skript darauf wartet.

    Sonst liefe es so lange wie der Dialog und hielte Kodi beim Beenden auf.
    """
    xbmc.executebuiltin('Addon.OpenSettings({})'.format(ADDON_ID))


def run_script(*arguments):
    xbmc.executebuiltin('RunScript({})'.format(','.join((ADDON_ID,) + arguments)))


def open_folder(query=''):
    """Öffnet die Startseite unter „Video-Add-ons“ oder einen Bereich davon."""
    xbmc.executebuiltin('ActivateWindow(videos,plugin://{}/{},return)'.format(ADDON_ID, query))


def stop_player():
    xbmc.executebuiltin('PlayerControl(Stop)')


def rpc(method, params=None):
    request = {'jsonrpc': '2.0', 'id': 1, 'method': method}
    if params is not None:
        request['params'] = params
    return json.loads(xbmc.executeJSONRPC(json.dumps(request)))


def tell_service(message, data=None):
    """Schickt dem laufenden Dienst einen Befehl."""
    params = {'sender': ADDON_ID, 'message': message}
    if data is not None:
        params['data'] = data
    rpc('JSONRPC.NotifyAll', params)


def label_text(label):
    number = LABEL_TEXTS.get(label)
    if number:
        return text(number)
    readable = label.replace('_', ' ')
    return readable[:1].upper() + readable[1:]


def error_text(error):
    return text(ERROR_TEXTS.get(error.reason, 30436))


# Anzeige im Livebild, ob noch Bilder ankommen
STREAM_ALWAYS, STREAM_WARN, STREAM_OFF = range(3)


class Settings:
    """Momentaufnahme der Einstellungen."""

    def __init__(self):
        source = addon()

        def string(key):
            return source.getSetting(key).strip()

        def flag(key):
            return source.getSetting(key).lower() == 'true'

        def number(key, default):
            try:
                return int(float(source.getSetting(key)))
            except ValueError:
                return default

        def names(key):
            return tuple(part.strip() for part in string(key).split(',') if part.strip())

        self.enabled = flag('enabled')
        try:
            self.url = normalize_url(string('url'))
            self.url_valid = True
        except ValueError:
            self.url = ''
            self.url_valid = False
        self.username = string('username')
        self.password = source.getSetting('password')
        self.verify_tls = flag('verify_tls')

        self.alerts_only = number('severity', 0) == 0
        self.cameras = names('cameras')
        self.labels = names('labels')
        self.zones = names('zones')
        self.push = flag('push')
        self.poll_seconds = max(1, number('poll_seconds', 2))
        self.min_seconds = number('min_seconds', 0)
        self.cooldown = number('cooldown', 0)

        self.follow_event = number('end_mode', 0) == 1
        self.duration = max(3, number('duration', 20))
        self.max_duration = max(self.duration, number('max_duration', 120))

        self.position = number('position', TOP_RIGHT)
        self.width_percent = min(80, max(10, number('width_percent', 30)))
        self.max_tiles = max(1, number('max_tiles', 2))
        self.frames_per_second = max(1, number('frames_per_second', 2))
        self.caption = flag('caption')
        self.boxes = flag('boxes')

        self.only_video = number('when', 0) == 1
        self.wake_screen = flag('wake_screen')
        self.pause_video = flag('pause_video')
        self.sound = flag('sound')

        self.quiet_mode = number('quiet_mode', 0)
        self.quiet_start = string('quiet_start')
        self.quiet_end = string('quiet_end')
        self.overrides = read_overrides(source.getSetting('camera_rules'))

        self.events_alerts_only = number('events_severity', 0) == 0
        self.events_new_only = flag('events_new_only')
        self.events_mark_seen = flag('events_mark_seen')

        self.interactive = flag('interactive')
        self.hint = flag('hint')
        self.ptz = flag('ptz')
        # gespeichert in Millisekunden
        self.move_step = min(2000, max(50, number('ptz_move_step', 300))) / 1000.0
        self.zoom_step = min(2000, max(50, number('ptz_zoom_step', 300))) / 1000.0
        self.bar_button = flag('bar_button')
        self.bar_view = number('bar_view', 0)
        self.bar_camera = string('bar_camera')
        self.bar_size = min(200, max(50, number('bar_size', 100)))
        self.bar_reach = number('bar_reach', 0)
        try:
            places = json.loads(string('bar_places') or '{}')
        except ValueError:
            places = {}
        self.bar_places = places if isinstance(places, dict) else {}
        self.live_as_picture = number('live_mode', 0) == 1
        self.stream_state = number('stream_state', STREAM_ALWAYS)
        corner = number('stream_state_corner', TOP_LEFT)
        # Wo die Kacheln anderer Kameras erscheinen, wäre die Anzeige im Weg
        self.stream_state_corner = BESIDE[corner] if corner == self.position else corner
        self.live_address = string('live_address')
        self.live_username = string('live_username')
        self.live_password = source.getSetting('live_password')

    def connection(self):
        return (self.url, self.username, self.password, self.verify_tls)

    def look(self):
        """Alles, was das Aussehen aller Kacheln bestimmt."""
        return (self.caption, self.interactive, self.hint)

    def rules(self):
        defaults = Look(
            position=self.position, width=self.width_percent, duration=self.duration,
            sound=self.sound, pause=self.pause_video, min_seconds=self.min_seconds,
            ignores_quiet=False)
        return Rules(defaults, self.overrides, self.quiet_mode,
                     self.quiet_start, self.quiet_end)

    def event_filter(self):
        return EventFilter(self.alerts_only, self.cameras, self.labels, self.zones)

    def client(self, timeout=4):
        # Kodi beendet Dienste nach 5 Sekunden mit Gewalt, deshalb kürzer
        return FrigateClient(self.url, self.username, self.password,
                             self.verify_tls, timeout)
