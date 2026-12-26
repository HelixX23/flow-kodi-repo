# -*- coding: utf-8 -*-
"""Baut Tastenbelegungen für Kodi, ohne Kodi-Abhängigkeit."""

ADDON_ID = 'script.service.frigate.overlay'

# Vollbild: hier hat OK keine Auswahl zu treffen und ist frei
FILM = ('fullscreenvideo', 'fullscreenlivetv', 'fullscreenradio',
        'fullscreeninfo', 'visualisation')

# Fernbedienungen melden sich je nach Gerät unterschiedlich: Fire TV, Android
# und USB-Empfänger als Tastatur, der Fernseher über HDMI-CEC als „remote“.
OPEN_KEYS = {'keyboard': ('return', 'enter'), 'remote': ('select',)}
CLOSE_KEYS = {'keyboard': ('backspace', 'browser_back'), 'remote': ('back',)}
MENU_KEYS = {'keyboard': ('menu', 'c'), 'remote': ('menu', 'title')}

TILE, LARGE = 'tile', 'large'

# Fest angelernte Tasten: Datei und Befehl. Der Dienst reagiert schneller als
# ein Skript, die Ereignisliste ist aber selbst eines.
LIVE, EVENTS = 'live', 'events'
LEARNED = {LIVE: ('zz.frigate.overlay.xml', 'NotifyAll({},live)'.format(ADDON_ID)),
           EVENTS: ('zz.frigate.overlay.events.xml', 'RunScript({},events)'.format(ADDON_ID))}


def notify(message):
    return 'NotifyAll({},{})'.format(ADDON_ID, message)


def for_tile(mode):
    """Belegung, solange eine Kachel sichtbar ist.

    In den Menüs bleiben OK und Zurück unangetastet, sonst käme man nicht mehr
    durch Kodi. Nur beim großen Bild, das ohnehin alles verdeckt, schließt
    Zurück auch dort.
    """
    opening, closing = notify('tile_open'), notify('tile_close')
    sections = {}
    for section in FILM:
        sections[section] = _merge((OPEN_KEYS, opening), (CLOSE_KEYS, closing))
    if mode == LARGE:
        for section in ('global', 'home'):
            sections[section] = _merge((MENU_KEYS, opening), (CLOSE_KEYS, closing))
    else:
        sections['global'] = _merge((MENU_KEYS, opening))
    return _document(sections)


def for_learned(code, kind):
    """Belegung für eine fest angelernte Taste."""
    key = 'key id="{}"'.format(int(code))
    return _document({section: {'keyboard': [(key, LEARNED[kind][1])]}
                      for section in ('global',) + FILM})


def _merge(*groups):
    devices = {}
    for keys, action in groups:
        for device, names in keys.items():
            devices.setdefault(device, []).extend((name, action) for name in names)
    return devices


def _document(sections):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<!-- Erstellt von Frigate Events Overlay -->', '<keymap>']
    for section, devices in sections.items():
        lines.append('  <{}>'.format(section))
        for device, keys in devices.items():
            lines.append('    <{}>'.format(device))
            for key, action in keys:
                lines.append('      <{}>{}</{}>'.format(key, action, key.split()[0]))
            lines.append('    </{}>'.format(device))
        lines.append('  </{}>'.format(section))
    lines.append('</keymap>')
    return '\n'.join(lines) + '\n'
