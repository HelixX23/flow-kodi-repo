# -*- coding: utf-8 -*-
"""Befehle für RunScript(...) und die Knöpfe in den Einstellungen."""
import time

import xbmcgui

from . import keys, kodi, switch
from .client import HomeAssistantError


def main(arguments):
    command = arguments[0].strip().lower() if arguments else ''
    buttons = {'login': _login, 'test': _test, 'choose_cinema': _choose_cinema,
               'choose_normal': _choose_normal, 'choose_key': keys.choose}
    if command in buttons:
        buttons[command]()
        kodi.addon().openSettings()
        return
    settings = kodi.Settings()
    if not (settings.url and settings.token and settings.cinema):
        _complain(kodi.text(30420))
        kodi.addon().openSettings()
    elif command in (switch.CINEMA, switch.NORMAL):
        switch.by_key(command)
    else:
        switch.by_key()


def _complain(message):
    xbmcgui.Dialog().ok(kodi.name(), message)


def _ask_home_assistant(question, needs_token=True):
    """Führt question(client) mit Wartefenster aus. None heißt: hat nicht geklappt."""
    settings = kodi.Settings()
    if not settings.url:
        _complain(kodi.text(30421 if settings.url_valid else 30424))
        return None
    if needs_token and not settings.token:
        _complain(kodi.text(30425))
        return None
    progress = xbmcgui.DialogProgress()
    progress.create(kodi.name(), kodi.text(30426))
    client = settings.client(timeout=8)
    try:
        return question(client)
    except HomeAssistantError as error:
        kodi.log('Home Assistant: {}'.format(error))
        progress.close()
        _complain(kodi.error_text(error))
        return None
    finally:
        client.close()
        progress.close()


def _login():
    if not kodi.Settings().url:
        _ask_home_assistant(None, needs_token=False)    # erklärt, was fehlt
        return
    dialog = xbmcgui.Dialog()
    username = dialog.input(kodi.text(30440)).strip()
    if not username:
        return
    password = dialog.input(kodi.text(30441), option=xbmcgui.ALPHANUM_HIDE_INPUT)
    if not password:
        return
    # Home Assistant verlangt für jeden Token einen eigenen Namen
    title = time.strftime('Kodi (%Y-%m-%d %H:%M:%S)')
    token = _ask_home_assistant(
        lambda client: client.create_token(username, password, title, _ask_code),
        needs_token=False)
    if token:
        kodi.addon().setSetting('token', token)
        _complain(kodi.text(30427))


def _ask_code():
    return xbmcgui.Dialog().input(kodi.text(30442), type=xbmcgui.INPUT_NUMERIC).strip()


def _test():
    result = _ask_home_assistant(lambda client: (client.version(), len(client.scenes())))
    if result:
        _complain(kodi.text(30428).format(*result))


def _choose_cinema():
    if _choose('cinema', 30120) and keys.assign_default():
        _complain(kodi.text(30429))


def _choose_normal():
    _choose('normal', 30123)


def _choose(kind, heading):
    scenes = _ask_home_assistant(lambda client: client.scenes())
    if scenes is None:
        return False
    if not scenes:
        _complain(kodi.text(30436))
        return False
    source = kodi.addon()
    current = source.getSetting(kind + '_scene')
    ids = [entity_id for entity_id, _ in scenes]
    picked = xbmcgui.Dialog().select(
        kodi.text(heading), [title for _, title in scenes],
        preselect=ids.index(current) if current in ids else -1)
    if picked < 0:
        return False
    source.setSetting(kind + '_scene', ids[picked])
    source.setSetting(kind + '_name', scenes[picked][1])
    return True
