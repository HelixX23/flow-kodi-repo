# -*- coding: utf-8 -*-
"""Aktiviert die Szenen und meldet das Ergebnis."""
import time

import xbmc
import xbmcgui

from . import kodi
from .client import HomeAssistantError, scene_name
from .scenes import cinema_is_on

CINEMA, NORMAL = 'cinema', 'normal'

HOME_WINDOW = 10000
BUSY = 'script.homeassistant.scene.busy'
BUSY_SECONDS = 15


def by_key(target=None):
    """target: CINEMA, NORMAL oder None für „was gerade dran ist“."""
    window = xbmcgui.Window(HOME_WINDOW)
    # Wer ungeduldig zweimal drückt, soll nicht gleich wieder zurückschalten
    since = window.getProperty(BUSY)
    if since and 0 <= time.time() - float(since) < BUSY_SECONDS:
        return
    window.setProperty(BUSY, str(time.time()))
    try:
        _switch(kodi.Settings(), target)
    finally:
        window.clearProperty(BUSY)


def after_film():
    """Nur, wenn vorher die Kino-Szene lief. Sonst bleibt das Licht, wie es ist."""
    settings = kodi.Settings()
    client = settings.client(timeout=4)     # Kodi beendet Dienste nach 5 Sekunden
    try:
        cinema, now = client.scene(settings.cinema)
        normal, _ = client.scene(settings.normal)
        if cinema_is_on(cinema, normal, now):
            _activate(client, settings, NORMAL, normal)
    except HomeAssistantError as error:
        _report(error)
    finally:
        client.close()


def _switch(settings, target):
    if target == NORMAL and not settings.normal:
        kodi.notify(kodi.text(30422), error=True)
        return
    client = settings.client()
    try:
        states = {}
        if target != NORMAL:
            states[CINEMA], now = client.scene(settings.cinema)
        if target == NORMAL or target is None and settings.key_switches_back:
            states[NORMAL], now = client.scene(settings.normal)
        if target is None:
            back = NORMAL in states and cinema_is_on(states[CINEMA], states[NORMAL], now)
            target = NORMAL if back else CINEMA
        _activate(client, settings, target, states[target])
    except HomeAssistantError as error:
        _report(error)
    finally:
        client.close()


def _activate(client, settings, target, state):
    if target == CINEMA:
        entity_id, transition = settings.cinema, settings.cinema_transition
    else:
        entity_id, transition = settings.normal, settings.normal_transition
    client.activate(entity_id, transition)
    if not settings.confirm:
        return
    message = kodi.text(30410).format(scene_name(state))
    if transition:
        message = '{} ({})'.format(message, kodi.duration_text(transition))
    kodi.notify(message)


def _report(error):
    kodi.log('Szene schalten: {}'.format(error), xbmc.LOGWARNING)
    if error.reason == HomeAssistantError.NOT_FOUND:
        kodi.notify(kodi.text(30423), error=True)
    else:
        kodi.notify(kodi.error_text(error), error=True)
