# -*- coding: utf-8 -*-
"""Baut die Tastenbelegung für Kodi, ohne Kodi-Abhängigkeit."""
import xml.etree.ElementTree as ElementTree

ADDON_ID = 'script.homeassistant.scene'
ACTION = 'RunScript({})'.format(ADDON_ID)

# Kodi sieht zuerst im Abschnitt des aktuellen Fensters nach und nimmt dort
# notfalls den kurzen Druck derselben Taste. Wo eine Taste schon belegt ist,
# muss der lange Druck deshalb ausdrücklich dabeistehen, „global“ reicht nicht.
FILM = ('fullscreenvideo', 'fullscreeninfo', 'visualisation')
EVERYWHERE = ('global', 'fullscreenlivetv', 'fullscreenradio', 'videoosd',
              'musicosd', 'videomenu') + FILM

LONG = 0x01000000

PLAY_PAUSE, MENU, OK = 'play_pause', 'menu', 'ok'
LEARNED, NONE = 'learned', 'none'

# Auswahl: (Tastennamen mit Nummer, Abschnitte). OK bleibt in den Menüs frei,
# dort öffnet ein langer Druck das Kontextmenü.
PRESETS = {
    PLAY_PAUSE: ((('play_pause', 0xF0BD),), EVERYWHERE),
    MENU: ((('menu', 0xF0D8),), EVERYWHERE),
    OK: ((('return', 0xF00D), ('enter', 0xF065)), FILM),
}


def build(choice, code=0):
    """Belegungsdatei für eine Auswahl aus PRESETS oder eine angelernte Taste."""
    if choice == LEARNED:
        # Kodi verwirft Nummern, die den langen Druck schon enthalten
        key = 'key id="{}"'.format(int(code) & ~LONG)
        if int(code) & LONG:
            key += ' mod="longpress"'
        keys, sections = [key], EVERYWHERE
    else:
        names, sections = PRESETS[choice]
        keys = ['{} mod="longpress"'.format(name) for name, _ in names]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<!-- Erstellt von Home Assistant Szenen -->', '<keymap>']
    for section in sections:
        lines += ['  <{}>'.format(section), '    <keyboard>']
        lines += ['      <{}>{}</{}>'.format(key, ACTION, key.split()[0]) for key in keys]
        lines += ['    </keyboard>', '  </{}>'.format(section)]
    lines.append('</keymap>')
    return '\n'.join(lines) + '\n'


def uses_same_key(text, choice, code=0):
    """Belegt eine fremde Belegungsdatei dieselbe Taste?"""
    try:
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError):
        return False
    if choice == LEARNED:
        wanted = {int(code)}
    else:
        wanted = {number | LONG for _, number in PRESETS[choice][0]}
    numbers = {name: number for keys, _ in PRESETS.values() for name, number in keys}
    for key in root.findall('./*/keyboard/*'):
        try:
            number = int(key.get('id', ''), 0) if key.tag == 'key' else numbers[key.tag.lower()]
        except (KeyError, ValueError):
            continue
        if number < LONG and 'longpress' in key.get('mod', '').lower():
            number |= LONG
        elif number >= LONG:
            continue    # von Kodi verworfen
        if number in wanted:
            return True
    return False
