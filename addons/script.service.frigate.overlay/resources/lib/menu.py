# -*- coding: utf-8 -*-
"""Menü des Addons und Befehle für RunScript(...)."""
import xbmcgui

from . import kodi
from .client import FrigateError, camera_names, object_labels, zone_names

SELECTIONS = {
    'select_cameras': ('cameras', 30121, camera_names),
    'select_labels': ('labels', 30123,
                      lambda config: {label: kodi.label_text(label)
                                      for label in object_labels(config)}),
    'select_zones': ('zones', 30125, zone_names),
}


def main(arguments):
    command = arguments[0].strip().lower() if arguments else 'menu'
    if command == 'show':
        _show(arguments[1:])
    elif command == 'hide':
        kodi.tell_service('hide')
    elif command == 'toggle':
        _toggle()
    elif command == 'test':
        _test()
        kodi.addon().openSettings()
    elif command in SELECTIONS:
        _select(*SELECTIONS[command])
        kodi.addon().openSettings()
    else:
        _menu()


def _menu():
    settings = kodi.Settings()
    if not settings.url:
        kodi.addon().openSettings()
        return
    state = kodi.text(30405 if settings.enabled else 30406)
    entries = [
        (kodi.text(30400), lambda: _show([])),
        (kodi.text(30401), lambda: kodi.tell_service('hide')),
        (kodi.text(30402).format(state), _toggle),
        (kodi.text(30403), _test),
        (kodi.text(30404), lambda: kodi.addon().openSettings()),
    ]
    choice = xbmcgui.Dialog().select(
        kodi.addon().getAddonInfo('name'), [title for title, _ in entries])
    if choice >= 0:
        entries[choice][1]()


def _config():
    """Holt die Frigate-Konfiguration oder zeigt, woran es scheitert."""
    settings = kodi.Settings()
    if not settings.url:
        _complain(kodi.text(30421 if not settings.url_valid else 30420))
        return None
    progress = xbmcgui.DialogProgress()
    progress.create(kodi.addon().getAddonInfo('name'), kodi.text(30423))
    try:
        client = settings.client(timeout=8)
        version = client.version()
        config = client.config()
        client.reviews(limit=1)
        return version, config
    except FrigateError as error:
        kodi.log('Verbindungstest: {}'.format(error))
        progress.close()
        _complain(kodi.error_text(error))
        return None
    finally:
        progress.close()


def _complain(message):
    xbmcgui.Dialog().ok(kodi.addon().getAddonInfo('name'), message)


def _show(arguments):
    if arguments:
        data = {'camera': arguments[0].strip()}
        if len(arguments) > 1:
            data['duration'] = arguments[1].strip()
        kodi.tell_service('show', data)
        return
    result = _config()
    if not result:
        return
    cameras = camera_names(result[1])
    if not cameras:
        _complain(kodi.text(30424))
        return
    names = list(cameras)
    choice = xbmcgui.Dialog().select(kodi.text(30400), [cameras[name] for name in names])
    if choice >= 0:
        kodi.tell_service('show', {'camera': names[choice], 'title': cameras[names[choice]]})


def _toggle():
    source = kodi.addon()
    enabled = source.getSetting('enabled').lower() != 'true'
    source.setSetting('enabled', 'true' if enabled else 'false')
    kodi.notify(source.getAddonInfo('name'), kodi.text(30425 if enabled else 30426))


def _test():
    result = _config()
    if not result:
        return
    version, config = result
    cameras = camera_names(config)
    xbmcgui.Dialog().ok(
        kodi.addon().getAddonInfo('name'),
        kodi.text(30427).format(version, len(cameras), ', '.join(cameras.values())))


def _select(setting, heading, options_from):
    result = _config()
    if not result:
        return
    options = options_from(result[1])
    if not options:
        _complain(kodi.text(30428))
        return
    keys = list(options)
    source = kodi.addon()
    current = [part.strip() for part in source.getSetting(setting).split(',')]
    picked = xbmcgui.Dialog().multiselect(
        kodi.text(heading), [options[key] for key in keys],
        preselect=[index for index, key in enumerate(keys) if key in current])
    if picked is None:
        return
    # Alles oder nichts angehakt bedeutet dasselbe: keine Einschränkung. So
    # sind später hinzugefügte Kameras automatisch dabei.
    chosen = [] if len(picked) == len(keys) else [keys[index] for index in picked]
    source.setSetting(setting, ','.join(chosen))
