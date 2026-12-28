# -*- coding: utf-8 -*-
"""Gemeinsame Helfer rund um die Kodi-Schnittstelle."""
import json

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from .client import Immich, ImmichError, normalize_url

ADDON_ID = 'screensaver.immich.photos'

ERROR_TEXTS = {
    ImmichError.UNREACHABLE: 30430,
    ImmichError.CERTIFICATE: 30431,
    ImmichError.AUTH: 30432,
    ImmichError.LOGIN: 30433,
    ImmichError.PERMISSION: 30434,
    ImmichError.NOT_FOUND: 30435,
    ImmichError.TOO_OLD: 30436,
    ImmichError.BAD_ANSWER: 30437,
}


def addon():
    # Bewusst jedes Mal neu: ein gemerktes Objekt liefert alte Einstellungen.
    return xbmcaddon.Addon(ADDON_ID)


def log(message, level=xbmc.LOGINFO):
    xbmc.log('[{}] {}'.format(ADDON_ID, message), level)


def text(number):
    return addon().getLocalizedString(number)


def name():
    return addon().getAddonInfo('name')


def path():
    return xbmcvfs.translatePath(addon().getAddonInfo('path'))


def notify(message):
    xbmcgui.Dialog().notification(name(), message, addon().getAddonInfo('icon'), 4000, False)


def error_text(error):
    return text(ERROR_TEXTS.get(error.reason, 30437))


def month(number):
    """Monatsname in Kodis Sprache, 1 bis 12."""
    return xbmc.getLocalizedString(20 + number)


def is_german():
    return xbmc.getLanguage(xbmc.ISO_639_1) == 'de'


def today():
    """'Montag, 28. Dezember', nach Kodis Uhr. Die von Python geht auf Android falsch,
    wenn Kodi eine eigene Zeitzone eingestellt hat."""
    return '{}, {}'.format(xbmc.getInfoLabel('System.Date(DDDD)'),
                           xbmc.getInfoLabel('System.Date({})'.format(text(30443))))


def current_screensaver():
    return _rpc('Settings.GetSettingValue', setting='screensaver.mode').get('value')


def become_screensaver():
    _rpc('Settings.SetSettingValue', setting='screensaver.mode', value=ADDON_ID)


def _rpc(method, **parameters):
    answer = json.loads(xbmc.executeJSONRPC(json.dumps(
        {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': parameters})))
    result = answer.get('result')
    return result if isinstance(result, dict) else {}


class Settings:
    """Momentaufnahme der Einstellungen."""

    def __init__(self):
        source = addon()

        def number(key, fallback):
            try:
                return int(float(source.getSetting(key)))
            except ValueError:
                return fallback

        def switch(key):
            return source.getSetting(key).lower() == 'true'

        try:
            self.url = normalize_url(source.getSetting('url'))
            self.url_valid = True
        except ValueError:
            self.url = ''
            self.url_valid = False
        self.key = source.getSetting('api_key').strip()
        self.verify_tls = source.getSetting('verify_tls').lower() != 'false'
        self.album_ids = source.getSetting('album_ids').split()
        self.order = number('order', 0)
        self.seconds = max(5, number('seconds', 20))
        self.fill = switch('fill')
        self.show_clock = switch('show_clock')
        self.show_taken = switch('show_taken')
        self.show_place = switch('show_place')

    @property
    def complete(self):
        return bool(self.url and self.key and self.album_ids)

    def client(self, timeout=10):
        return Immich(self.url, self.key, self.verify_tls, timeout)
