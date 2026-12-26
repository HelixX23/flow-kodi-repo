# -*- coding: utf-8 -*-
"""Belegt Tasten nur so lange um, wie eine Kachel sichtbar ist.

Kodi kennt keine bedingte Tastenbelegung. Das Addon legt deshalb für die Dauer
der Einblendung eine Belegungsdatei an und löscht sie danach wieder.
"""
import os

import xbmc
import xbmcvfs

from . import keymaps, kodi

KEYMAP = 'special://userdata/keymaps/zz.frigate.overlay.active.xml'


class TileKeys:
    def __init__(self):
        self._path = xbmcvfs.translatePath(KEYMAP)
        self._mode = None

    def clean_up(self):
        """Entfernt eine Belegung, die nach einem Absturz liegen blieb."""
        if os.path.exists(self._path):
            self._mode = keymaps.TILE
            self.apply(None)

    def apply(self, mode):
        """mode: keymaps.TILE, keymaps.LARGE oder None für normale Tasten."""
        if mode == self._mode:
            return
        try:
            if mode is None:
                os.remove(self._path)
            else:
                os.makedirs(os.path.dirname(self._path), exist_ok=True)
                with open(self._path, 'w', encoding='utf-8') as handle:
                    handle.write(keymaps.for_tile(mode))
        except OSError as error:
            kodi.log('Tastenbelegung: {}'.format(error), xbmc.LOGWARNING)
        self._mode = mode
        # Wartet nicht auf die Oberfläche, darf also auch beim Beenden laufen
        xbmc.executebuiltin('Action(reloadkeymaps)')
