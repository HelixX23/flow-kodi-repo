# -*- coding: utf-8 -*-
"""Menü des Addons und Befehle für RunScript(...)."""
import xbmcgui

from . import control, events, keymaps, keys, kodi, lists, overview, placing, ptz
from .client import FrigateError, camera_names, object_labels, zone_names
from .rules import read_overrides, write_overrides

SELECTIONS = {
    'select_cameras': ('cameras', 30121, camera_names),
    'select_labels': ('labels', 30123,
                      lambda config: {label: kodi.label_text(label)
                                      for label in object_labels(config)}),
    'select_zones': ('zones', 30125, zone_names),
}

POSITION_TEXTS = (30152, 30153, 30154, 30155, 30156)


def main(arguments):
    command = arguments[0].strip().lower() if arguments else 'menu'
    if command == 'show':
        _show(arguments[1:])
    elif command == 'hide':
        kodi.tell_service('hide')
    elif command == 'toggle':
        _toggle()
    elif command == 'live':
        _live(arguments[1:])
    elif command == 'bar':
        kodi.tell_service('bar')
    elif command == 'ptz':
        ptz.run_remote()
    elif command == 'events':
        events.show(arguments[1].strip() if len(arguments) > 1 else '')
    elif command == 'overview':
        overview.show(arguments[1].strip() if len(arguments) > 1 else '')
    elif command == 'recordings':
        camera, begin = (arguments[1:] + ['', ''])[:2]
        lists.show_recordings(camera.strip(), float(begin) if begin else None)
    elif command == 'search':
        lists.show_search(','.join(arguments[1:]).strip())
    elif command == 'exports':
        kodi.open_folder('?exports=1')
    elif command == 'switches':
        control.show_switches()
    elif command == 'status':
        control.show_status()
    elif command == 'bar_place':
        placing.place()
    elif command == 'bar_reset':
        placing.reset()
        kodi.open_settings()
    elif command == 'bar_camera':
        _bar_camera()
        kodi.open_settings()
    elif command == 'cameras':
        _camera_rules()
        kodi.open_settings()
    elif command == 'learn_key':
        keys.learn(keymaps.LIVE)
        kodi.open_settings()
    elif command == 'forget_key':
        keys.forget(keymaps.LIVE)
        kodi.open_settings()
    elif command == 'learn_events_key':
        keys.learn(keymaps.EVENTS)
        kodi.open_settings()
    elif command == 'forget_events_key':
        keys.forget(keymaps.EVENTS)
        kodi.open_settings()
    elif command == 'test':
        _test()
        kodi.open_settings()
    elif command in SELECTIONS:
        _select(*SELECTIONS[command])
        kodi.open_settings()
    else:
        _menu()


def _menu():
    settings = kodi.Settings()
    if not settings.url:
        kodi.open_settings()
        return
    state = kodi.text(30405 if settings.enabled else 30406)
    entries = [
        (kodi.text(30640), overview.show),
        (kodi.text(30600), events.show),
        (kodi.text(30654), kodi.open_folder),
        (kodi.text(30656), control.show_switches),
        (kodi.text(30657), control.show_status),
        (kodi.text(30400), lambda: _show([])),
        (kodi.text(30401), lambda: kodi.tell_service('hide')),
        (kodi.text(30402).format(state), _toggle),
        (kodi.text(30403), _test),
        (kodi.text(30404), kodi.open_settings),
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
    camera, title = _choose_camera(30400)
    if camera:
        kodi.tell_service('show', {'camera': camera, 'title': title})


def _live(arguments):
    camera = arguments[0].strip() if arguments else ''
    if camera:
        kodi.tell_service('live', {'camera': camera})
    else:
        overview.show()


def _bar_camera():
    camera = _choose_camera(30346)[0]
    if camera:
        kodi.addon().setSetting('bar_camera', camera)


def _choose_camera(heading):
    result = _config()
    if not result:
        return None, None
    cameras = camera_names(result[1])
    if not cameras:
        _complain(kodi.text(30424))
        return None, None
    names = list(cameras)
    choice = xbmcgui.Dialog().select(
        kodi.text(heading), [cameras[name] for name in names])
    return (names[choice], cameras[names[choice]]) if choice >= 0 else (None, None)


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


# -- Abweichende Einstellungen je Kamera --------------------------------------

def _seconds(value):
    return kodi.text(30470).format(value)


def _yes_no(value):
    return kodi.text(30471 if value else 30472)


# (Schlüssel, Beschriftung, mögliche Werte, Anzeige eines Werts)
CAMERA_OPTIONS = (
    ('position', 30143, range(5), lambda value: kodi.text(POSITION_TEXTS[value])),
    ('width', 30144, (15, 20, 25, 30, 40, 50, 60, 70, 80), '{} %'.format),
    ('duration', 30141, (5, 10, 15, 20, 30, 45, 60, 90, 120), _seconds),
    ('sound', 30163, (1, 0), _yes_no),
    ('pause', 30162, (1, 0), _yes_no),
    ('min_seconds', 30129, (0, 2, 3, 5, 8, 10, 15), _seconds),
    ('quiet', 30164, (1, 0), _yes_no),
)


def _camera_rules():
    result = _config()
    if not result:
        return
    cameras = camera_names(result[1])
    if not cameras:
        _complain(kodi.text(30424))
        return
    names = list(cameras)
    chosen = 0
    while True:
        overrides = read_overrides(kodi.addon().getSetting('camera_rules'))
        entries = []
        for name in names:
            own = overrides.get(name, {})
            details = ', '.join(
                '{}: {}'.format(kodi.text(label), show(own[key]))
                for key, label, _, show in CAMERA_OPTIONS if key in own)
            entries.append(xbmcgui.ListItem(cameras[name], details or kodi.text(30473)))
        chosen = xbmcgui.Dialog().select(
            kodi.text(30149), entries, preselect=chosen, useDetails=True)
        if chosen < 0:
            return
        _one_camera(names[chosen], cameras[names[chosen]])


def _one_camera(camera, title):
    chosen = 0
    while True:
        overrides = read_overrides(kodi.addon().getSetting('camera_rules'))
        own = overrides.setdefault(camera, {})
        entries = ['{}: {}'.format(
            kodi.text(label), show(own[key]) if key in own else kodi.text(30474))
            for key, label, _, show in CAMERA_OPTIONS]
        entries.append(kodi.text(30475))
        chosen = xbmcgui.Dialog().select(title, entries, preselect=max(0, chosen))
        if chosen < 0:
            return
        if chosen == len(CAMERA_OPTIONS):
            overrides.pop(camera)
        else:
            key, label, values, show = CAMERA_OPTIONS[chosen]
            values = list(values)
            current = values.index(own[key]) + 1 if own.get(key) in values else 0
            choice = xbmcgui.Dialog().select(
                '{} – {}'.format(title, kodi.text(label)),
                [kodi.text(30474)] + [show(value) for value in values],
                preselect=current)
            if choice < 0:
                continue
            if choice == 0:
                own.pop(key, None)
            else:
                own[key] = values[choice - 1]
        kodi.addon().setSetting('camera_rules', write_overrides(overrides))
