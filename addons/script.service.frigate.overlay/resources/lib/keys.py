# -*- coding: utf-8 -*-
"""Lernt eine Fernbedienungstaste an und trägt sie in Kodi ein."""
import os
import threading

import xbmc
import xbmcgui
import xbmcvfs

from . import kodi

WAIT_SECONDS = 12
KEYMAP = 'special://userdata/keymaps/zz.frigate.overlay.xml'

# In diesen Fenstern haben manche Tasten eine eigene Belegung, die Vorrang vor
# der allgemeinen hätte.
SECTIONS = ('global', 'fullscreenvideo', 'fullscreenlivetv', 'visualisation')

# Ohne diese Tasten wäre Kodi kaum noch bedienbar: Pfeile, OK, Zurück,
# Lautstärke, Stumm, Pause, Stopp und Wiedergabe.
ACTION_BACK = (9, 10, 92)
ACTION_ESSENTIAL = (1, 2, 3, 4, 7, 12, 13, 79, 88, 89, 91, 229)

ALIGN_CENTER = 2 | 4


class _KeyDialog(xbmcgui.WindowDialog):
    def __init__(self):
        super().__init__()
        self.code = 0
        self.essential = False
        width, height = self.getWidth(), self.getHeight()
        box_width, box_height = int(width * 0.5), int(height * 0.22)
        left, top = (width - box_width) // 2, (height - box_height) // 2
        white = kodi.media('white.png')
        self.addControls([
            xbmcgui.ControlImage(left, top, box_width, box_height, white,
                                 colorDiffuse='0xFF1E88E5'),
            xbmcgui.ControlImage(left + 4, top + 4, box_width - 8, box_height - 8, white,
                                 colorDiffuse='0xFF141A20'),
            xbmcgui.ControlLabel(left, top + box_height // 6, box_width, box_height // 3,
                                 kodi.text(30450), 'font13', '0xFFFFFFFF',
                                 alignment=ALIGN_CENTER),
            xbmcgui.ControlLabel(left, top + box_height // 2, box_width, box_height // 3,
                                 kodi.text(30451), 'font12', '0xFFB0BEC5',
                                 alignment=ALIGN_CENTER)])

    def onAction(self, action):  # pylint: disable=invalid-name
        if action.getId() in ACTION_BACK:
            self.close()
            return
        code = action.getButtonCode()
        if not code:
            return  # Mausbewegung oder Berührung
        self.essential = action.getId() in ACTION_ESSENTIAL
        self.code = code
        self.close()


def learn():
    """Rückgabe: ob eine Taste eingetragen wurde."""
    dialog = _KeyDialog()
    timer = threading.Timer(WAIT_SECONDS, dialog.close)
    timer.daemon = True
    timer.start()
    dialog.doModal()
    timer.cancel()
    code, essential = dialog.code, dialog.essential
    del dialog
    name = kodi.addon().getAddonInfo('name')
    if not code:
        kodi.notify(name, kodi.text(30452))
        return False
    if essential:
        xbmcgui.Dialog().ok(name, kodi.text(30453))
        return False
    _write(code)
    xbmcgui.Dialog().ok(name, kodi.text(30454))
    return True


def forget():
    name = kodi.addon().getAddonInfo('name')
    if xbmcvfs.exists(KEYMAP):
        xbmcvfs.delete(KEYMAP)
        xbmc.executebuiltin('Action(reloadkeymaps)')
        kodi.notify(name, kodi.text(30455))
    else:
        kodi.notify(name, kodi.text(30456))


def _write(code):
    # Der Befehl geht direkt an den laufenden Dienst, das ist schneller als
    # erst ein Skript zu starten.
    command = 'NotifyAll({},live)'.format(kodi.ADDON_ID)
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<!-- Erstellt von Frigate Events Overlay -->', '<keymap>']
    for section in SECTIONS:
        lines += ['  <{}>'.format(section), '    <keyboard>',
                  '      <key id="{}">{}</key>'.format(code, command),
                  '    </keyboard>', '  </{}>'.format(section)]
    lines.append('</keymap>')
    path = xbmcvfs.translatePath(KEYMAP)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write('\n'.join(lines) + '\n')
    xbmc.executebuiltin('Action(reloadkeymaps)')
