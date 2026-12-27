# -*- coding: utf-8 -*-
"""Gemeinsame Helfer rund um die Kodi-Schnittstelle."""
import os

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from .client import HomeAssistant, HomeAssistantError, normalize_url
from .keymaps import ADDON_ID

ERROR_TEXTS = {
    HomeAssistantError.UNREACHABLE: 30430,
    HomeAssistantError.AUTH: 30431,
    HomeAssistantError.LOGIN: 30432,
    HomeAssistantError.BLOCKED: 30433,
    HomeAssistantError.CERTIFICATE: 30434,
    HomeAssistantError.BAD_ANSWER: 30435,
    HomeAssistantError.NOT_FOUND: 30435,
}

# Einstellung „Normales Licht“
NORMAL_OFF, NORMAL_BY_KEY, NORMAL_AFTER_FILM = 0, 1, 2


def addon():
    # Bewusst jedes Mal neu: ein gemerktes Objekt liefert alte Einstellungen.
    return xbmcaddon.Addon(ADDON_ID)


def log(message, level=xbmc.LOGINFO):
    xbmc.log('[{}] {}'.format(ADDON_ID, message), level)


def text(number):
    return addon().getLocalizedString(number)


def name():
    return addon().getAddonInfo('name')


def media(filename):
    return os.path.join(xbmcvfs.translatePath(addon().getAddonInfo('path')),
                        'resources', 'media', filename)


def notify(message, error=False):
    icon = xbmcgui.NOTIFICATION_ERROR if error else addon().getAddonInfo('icon')
    xbmcgui.Dialog().notification(name(), message, icon, 6000 if error else 3000, False)


def error_text(error):
    return text(ERROR_TEXTS.get(error.reason, 30435))


def duration_text(seconds):
    if seconds < 60:
        return text(30414).format(seconds)
    return text(30415).format(seconds // 60)


class Settings:
    """Momentaufnahme der Einstellungen."""

    def __init__(self):
        source = addon()

        def number(key):
            try:
                return int(float(source.getSetting(key)))
            except ValueError:
                return 0

        try:
            self.url = normalize_url(source.getSetting('url'))
            self.url_valid = True
        except ValueError:
            self.url = ''
            self.url_valid = False
        self.token = source.getSetting('token').strip()
        self.verify_tls = source.getSetting('verify_tls').lower() != 'false'
        self.cinema = source.getSetting('cinema_scene').strip()
        self.cinema_transition = number('cinema_transition')
        self.normal = source.getSetting('normal_scene').strip()
        self.normal_transition = number('normal_transition')
        mode = number('normal_mode') if self.normal else NORMAL_OFF
        self.key_switches_back = mode in (NORMAL_BY_KEY, NORMAL_AFTER_FILM)
        self.after_film = mode == NORMAL_AFTER_FILM
        self.confirm = source.getSetting('confirm').lower() != 'false'

    def client(self, timeout=6):
        return HomeAssistant(self.url, self.token, self.verify_tls, timeout)
