# -*- coding: utf-8 -*-
"""Nachrichten zwischen Dienst und Skripten und sicheres Öffnen von Fenstern.

Dienst, Kamerasteuerung und Ereignisliste laufen getrennt. Was die anderen
wissen müssen, steht als Eigenschaft am Startfenster.
"""
import json
import time
import uuid

import xbmc
import xbmcgui

from . import kodi

HOME = 10000
OWN_WINDOWS = 13000     # ab hier nummeriert Kodi die Fenster von Addons
PAUSABLE = 'Player.Playing + Player.HasVideo + VideoPlayer.IsFullscreen'
ENABLED = 'System.AddonIsEnabled({})'.format(kodi.ADDON_ID)

PTZ = 'frigate.overlay.ptz'             # Dienst: welches Livebild zu bedienen ist
PTZ_MENU = 'frigate.overlay.ptz.menu'   # Kamerasteuerung: Menü ist offen
TILES = 'frigate.overlay.tiles'         # Overlay: sichtbare Kacheln
HOVER = 'frigate.overlay.hover'         # Kamerasteuerung: Maus über einer Kachel
PLAYER = 'frigate.overlay.player'       # Dienst: was gerade läuft
EVENTS = 'frigate.overlay.events'       # Ereignisliste: ist offen
EVENTS_CLOSE = 'frigate.overlay.events.close'
OVERVIEW = 'frigate.overlay.overview'   # Kameraübersicht: ist offen
OVERVIEW_CLOSE = 'frigate.overlay.overview.close'
BAR = 'frigate.overlay.bar'             # Dienst: Kamera-Knopf in der Playerleiste
PLACING = 'frigate.overlay.bar.placing' # Knopf wird gerade verschoben
ABILITIES = 'frigate.overlay.abilities' # Dienst: was in Frigate eingerichtet ist
ANSWER = 'frigate.overlay.answer'

# Beim Einreihen zerlegt Kodi den Auftrag schon einmal, gut doppelt so langsam
BALLAST = 'frigate.overlay.ballast'
BALLAST_SECONDS = 0.010
JUST_NOW = 0.0025
ATTEMPTS = 20
BALLAST_START, BALLAST_MOST = 20000, 1000000
_ballast = []       # Zeichen je Teil, auf diesem Gerät gemessen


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


def cover():
    """Zustand des Fensters, das gerade den ganzen Bildschirm verdeckt, oder {}.

    paused: ob es oder die andere Ansicht den Film angehalten hat
    """
    views = [view for view in (ask(EVENTS), ask(OVERVIEW)) if view]
    if not views:
        return {}
    return {'visible': any(view.get('visible') for view in views),
            'paused': any(view.get('paused') for view in views)}


def close_other(name, close_name):
    """Ein zweiter Aufruf schließt ein offenes Fenster. Rückgabe: ob es das gab."""
    if not ask(name):
        return False
    tell(close_name, '1')
    monitor = xbmc.Monitor()
    for _ in range(40):
        if monitor.waitForAbort(0.1) or not ask(name):
            return True
    # Niemand reagiert: ein Rest von einem abgebrochenen Skript
    tell(name, None)
    return False


def pause_film():
    """Hält einen Film im Vollbild an, solange ein Fenster ihn ganz verdeckt."""
    if ask(PLAYER).get('live') or not xbmc.getCondVisibility(PAUSABLE):
        return False
    kodi.toggle_pause()
    return True


class Echo:
    """Sagt, ob die Oberfläche seit der Anfrage einmal an der Reihe war.

    Lädt Kodi die Oberfläche neu, ist sie bis zum Ende beschäftigt. Ein Element,
    das in dieser Zeit eingebaut wird, benutzt noch die alten Schriften, und
    Kodi stürzt beim Zeichnen ab. Eine Antwort heißt: Gerade lädt nichts.
    """

    def __init__(self):
        self._sign = ''

    def heard(self):
        """Fragt beim ersten Aufruf und liefert True, sobald die Antwort da ist."""
        if not self._sign:
            self._sign = '{}.{}'.format(ANSWER, uuid.uuid4().hex)
            xbmc.executebuiltin('SetProperty({},1,home)'.format(self._sign))
            return False
        home = xbmcgui.Window(HOME)
        if not home.getProperty(self._sign):
            return False
        home.clearProperty(self._sign)
        self._sign = ''
        return True

    def forget(self):
        self._sign = ''


def is_free(monitor):
    """Wartet auf den Augenblick für show() oder close(). False, wenn Kodi endet.

    Beide halten ganz Python an, bis die Oberfläche sie ausgeführt hat. Beginnt
    Kodi genau dann, das Addon abzuschalten, warten Oberfläche und Python für
    immer aufeinander. Sicher ist es nur, solange die Oberfläche gerade ihre
    Warteschlange leert, denn dann ist der Aufruf sofort an der Reihe.

    Zwei absichtlich umfangreiche, aber wirkungslose Aufträge verschaffen dafür
    ein paar Millisekunden: Der erste, bis alle eingereiht sind, der zweite, bis
    der Aufruf nach dem Zeichen dazwischen selbst in der Warteschlange steht.
    Der Aufruf muss deshalb unmittelbar folgen.
    """
    home = xbmcgui.Window(HOME)
    for _ in range(ATTEMPTS):
        # Eigener Name je Anfrage, denn mehrere Skripte fragen zur selben Zeit
        sign = '{}.{}'.format(ANSWER, uuid.uuid4().hex)
        _queue_ballast(3)
        xbmc.executebuiltin('SetProperty({},1,home)'.format(sign))
        _queue_ballast(1)
        xbmc.executebuiltin('ClearProperty({},home)'.format(BALLAST))
        asked = previous = None
        while True:
            if monitor.abortRequested():
                return False
            previous, asked = asked, time.perf_counter()
            if home.getProperty(sign):
                break
            time.sleep(0.0005)
        xbmc.executebuiltin('ClearProperty({},home)'.format(sign))
        # Kam das Zeichen gerade eben, bleibt genug Zeit. Sonst noch einmal.
        if previous is not None and time.perf_counter() - previous < JUST_NOW:
            break
    return True


def _queue_ballast(parts):
    """Auftrag, an dem die Oberfläche je Teil etwa fünf Millisekunden liest."""
    if not _ballast:
        _ballast.append(BALLAST_START)
        _queue_ballast(1)       # misst, wie schnell dieses Gerät ist
    command = 'SetProperty({},{},home)'.format(BALLAST, 'x' * (_ballast[0] * parts))
    begun = time.perf_counter()
    xbmc.executebuiltin(command)
    needed = (time.perf_counter() - begun) / parts
    wanted = _ballast[0] * BALLAST_SECONDS / max(needed, 0.00001)
    _ballast[0] = int(min(BALLAST_MOST, max(BALLAST_START, (_ballast[0] + wanted) / 2)))


def open_window(window, monitor):
    """Zeigt ein fertig gebautes Fenster. False, wenn es nicht mehr sein soll."""
    if not (xbmc.getCondVisibility(ENABLED) and is_free(monitor)):
        return False
    window.show()
    # Kodi verrät einem Fenster seine Nummer nicht, aber es liegt jetzt obenauf
    number = xbmcgui.getCurrentWindowDialogId()
    window.number = number if number >= OWN_WINDOWS else 0
    return True


def is_open(window):
    """Vor jeder Änderung an einem eigenen Fenster zu fragen.

    Lädt Kodi die Oberfläche neu oder schließt jemand alle Dialoge, gibt es die
    Elemente nicht mehr, und jeder weitere Zugriff ließe Kodi abstürzen.
    """
    return not window.number or xbmc.getCondVisibility(
        'Window.IsActive({})'.format(window.number))


def while_enabled(work):
    """Führt work() aus. Texte und Einstellungen gibt es nur, solange das Addon
    eingeschaltet ist, danach ist ein Abbruch kein Fehler."""
    try:
        work()
    except RuntimeError as error:
        # Bei einem Update kann es schon wieder eingeschaltet sein
        if xbmc.getCondVisibility(ENABLED) and 'addon id' not in str(error):
            raise
        kodi.log('Abgebrochen, das Addon wurde abgeschaltet')
