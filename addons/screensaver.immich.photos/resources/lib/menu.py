# -*- coding: utf-8 -*-
"""Menü des Addons, Knöpfe in den Einstellungen und Befehle für RunScript(...)."""
import time

import xbmc
import xbmcgui

from . import kodi
from .client import ImmichError


def main(arguments):
    command = arguments[0].strip().lower() if arguments else ''
    if command == 'start':
        _start()
    elif command in ('login', 'test', 'choose', 'use'):
        {'login': _login, 'test': _test, 'choose': _choose, 'use': _use}[command]()
        kodi.addon().openSettings()
    elif not kodi.Settings().complete:
        kodi.addon().openSettings()
    else:
        _menu()


def _menu():
    entries = [(30410, _start), (30411, _choose), (30412, _test),
               (30413, lambda: kodi.addon().openSettings())]
    picked = xbmcgui.Dialog().select(kodi.name(), [kodi.text(label) for label, _ in entries])
    if picked >= 0:
        entries[picked][1]()


def _say(message):
    xbmcgui.Dialog().ok(kodi.name(), message)


def _start():
    if not kodi.Settings().complete:
        _say(kodi.text(30439))
        kodi.addon().openSettings()
        return
    if kodi.current_screensaver() != kodi.ADDON_ID:
        if not xbmcgui.Dialog().yesno(kodi.name(), kodi.text(30420)):
            return
        kodi.become_screensaver()
    # Erst wenn Dialoge und Einstellungen zu sind, sonst liegen sie darüber
    xbmc.executebuiltin('Dialog.Close(all,true)')
    xbmc.sleep(500)
    xbmc.executebuiltin('ActivateScreensaver')


def _use():
    kodi.become_screensaver()
    _say(kodi.text(30421))


def _ask_immich(question, needs_key=True):
    """Führt question(client) mit Wartefenster aus. None heißt: hat nicht geklappt."""
    settings = kodi.Settings()
    if not settings.url:
        _say(kodi.text(30422 if settings.url_valid else 30423))
        return None
    if needs_key and not settings.key:
        _say(kodi.text(30424))
        return None
    progress = xbmcgui.DialogProgress()
    progress.create(kodi.name(), kodi.text(30425))
    try:
        return question(settings.client())
    except ImmichError as error:
        kodi.log('Immich: {}'.format(error))
        progress.close()
        _say(kodi.error_text(error))
        return None
    finally:
        progress.close()


def _login():
    if not kodi.Settings().url:
        _ask_immich(None, needs_key=False)      # erklärt, was fehlt
        return
    dialog = xbmcgui.Dialog()
    email = dialog.input(kodi.text(30441)).strip()
    if not email:
        return
    password = dialog.input(kodi.text(30442), option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not password:
        return
    title = time.strftime('Kodi (%Y-%m-%d %H:%M)')
    secret = _ask_immich(lambda client: client.create_key(email, password, title),
                         needs_key=False)
    if secret:
        kodi.addon().setSetting('api_key', secret)
        kodi.notify(kodi.text(30426))
        if not kodi.Settings().album_ids:
            _choose()


def _choose():
    albums = _ask_immich(lambda client: client.albums())
    if albums is None:
        return
    if not albums:
        _say(kodi.text(30427))
        return
    current = kodi.Settings().album_ids
    picked = xbmcgui.Dialog().multiselect(
        kodi.text(30411), ['{} ({})'.format(album.name, album.count) for album in albums],
        preselect=[index for index, album in enumerate(albums) if album.id in current])
    if picked is None:
        return
    source = kodi.addon()
    source.setSetting('album_ids', ' '.join(albums[index].id for index in picked))
    source.setSetting('album_names', ', '.join(albums[index].name for index in picked))
    if picked and kodi.current_screensaver() != kodi.ADDON_ID:
        if xbmcgui.Dialog().yesno(kodi.name(), kodi.text(30428)):
            kodi.become_screensaver()


def _test():
    settings = kodi.Settings()

    def question(client):
        version = '.'.join(str(part) for part in client.version())
        count = len(client.albums())
        photos = {photo.id for album_id in settings.album_ids
                  for photo in client.photos(album_id)}
        if photos:
            client.picture(photos.pop())
            return version, count, len(photos) + 1
        return version, count, 0

    result = _ask_immich(question)
    if result:
        _say(kodi.text(30429).format(*result))
