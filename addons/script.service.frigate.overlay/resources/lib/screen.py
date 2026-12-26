# -*- coding: utf-8 -*-
"""Nachrichten zwischen Dienst und Skripten und sicheres Öffnen von Fenstern.

Dienst, Kamerasteuerung und Ereignisliste laufen getrennt. Was die anderen
wissen müssen, steht als Eigenschaft am Startfenster.
"""
import json
import uuid

import xbmc
import xbmcgui

from . import kodi

HOME = 10000
ENABLED = 'System.AddonIsEnabled({})'.format(kodi.ADDON_ID)

PTZ = 'frigate.overlay.ptz'             # Dienst: welches Livebild zu bedienen ist
PTZ_MENU = 'frigate.overlay.ptz.menu'   # Kamerasteuerung: Menü ist offen
TILES = 'frigate.overlay.tiles'         # Overlay: sichtbare Kacheln
HOVER = 'frigate.overlay.hover'         # Kamerasteuerung: Maus über einer Kachel
PLAYER = 'frigate.overlay.player'       # Dienst: was gerade läuft
EVENTS = 'frigate.overlay.events'       # Ereignisliste: ist offen
EVENTS_CLOSE = 'frigate.overlay.events.close'
ANSWER = 'frigate.overlay.answer'


def tell(name, value):
    """Leerer Wert löscht die Eigenschaft."""
    home = xbmcgui.Window(HOME)
    if value:
        home.setProperty(name, value if isinstance(value, str) else json.dumps(value))
    else:
        home.clearProperty(name)


def ask(name):
    """Inhalt der Eigenschaft oder {}."""
    try:
        value = json.loads(xbmcgui.Window(HOME).getProperty(name))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def is_free(monitor):
    """Wartet, bis Kodis Oberfläche antwortet. False, wenn Kodi endet.

    show() und close() eines Fensters halten ganz Python an, bis die Oberfläche
    sie ausgeführt hat. Während Kodi den Dienst beendet, wartet die Oberfläche
    aber selbst auf Python. Ein Befehl, auf den niemand wartet, zeigt, wann sie
    wieder frei ist.
    """
    if not xbmc.getCondVisibility(ENABLED) and monitor.waitForAbort(1.5):
        return False
    home = xbmcgui.Window(HOME)
    # Eigener Name je Anfrage, denn mehrere Skripte fragen zur selben Zeit
    sign = '{}.{}'.format(ANSWER, uuid.uuid4().hex)
    xbmc.executebuiltin('SetProperty({},1,home)'.format(sign))
    while not home.getProperty(sign):
        if monitor.waitForAbort(0.03):
            return False
    home.clearProperty(sign)
    return not monitor.abortRequested()


def run(window):
    """Führt window.run() aus. Texte und Einstellungen gibt es nur, solange das
    Addon eingeschaltet ist, danach ist ein Abbruch kein Fehler."""
    try:
        window.run()
    except RuntimeError as error:
        # Bei einem Update kann es schon wieder eingeschaltet sein
        if xbmc.getCondVisibility(ENABLED) and 'addon id' not in str(error):
            raise
        kodi.log('Fenster geschlossen, das Addon wurde abgeschaltet')
