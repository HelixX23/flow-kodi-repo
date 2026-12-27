# -*- coding: utf-8 -*-
"""Lässt Kodi die Tastenbelegungen neu laden.

Solange sich ein Dialog mit einer Animation schließt, wirft Kodi jeden Befehl
dieser Art weg. Die Belegung läge dann bereit, würde aber nicht gelten. Deshalb
wird gewartet und nachgesehen.
"""
import time

import xbmc

CLOSING = 'System.HasVisibleModalDialog + !System.HasActiveModalDialog'
RELOAD = 'Action(reloadkeymaps)'

_state = {'wanted': False, 'asked': False}


def request():
    """Meldet Bedarf an. Den Rest erledigt der Dienst mit tick()."""
    _state['wanted'] = True


def tick():
    closing = xbmc.getCondVisibility(CLOSING)
    if _state['asked']:
        _state['asked'] = False
        if closing:
            _state['wanted'] = True     # kam womöglich zu spät an
    if _state['wanted'] and not closing:
        _state['wanted'], _state['asked'] = False, True
        xbmc.executebuiltin(RELOAD)


def finish(longest=0.7):
    """Für Skripte und das Ende des Dienstes: kurz warten, dann laden."""
    if not (_state['wanted'] or _state['asked']):
        return
    until = time.monotonic() + longest
    while xbmc.getCondVisibility(CLOSING) and time.monotonic() < until:
        time.sleep(0.05)
    _state['wanted'] = _state['asked'] = False
    xbmc.executebuiltin(RELOAD)
