# -*- coding: utf-8 -*-
"""Lernt eine Fernbedienungstaste an und trägt sie in Kodi ein."""
import os
import threading

import xbmcgui
import xbmcvfs

from . import keymaps, keyreload, kodi

WAIT_SECONDS = 12
KEYMAPS = 'special://userdata/keymaps/'
TEXTS = {keymaps.LIVE: 30454, keymaps.EVENTS: 30457}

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


def learn(kind):
    """kind: keymaps.LIVE oder keymaps.EVENTS. Rückgabe: ob eine Taste eingetragen wurde."""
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
    _write(code, kind)
    xbmcgui.Dialog().ok(name, kodi.text(TEXTS[kind]))
    return True


def forget(kind):
    name = kodi.addon().getAddonInfo('name')
    keymap = KEYMAPS + keymaps.LEARNED[kind][0]
    if xbmcvfs.exists(keymap):
        xbmcvfs.delete(keymap)
        keyreload.request()
        keyreload.finish()
        kodi.notify(name, kodi.text(30455))
    else:
        kodi.notify(name, kodi.text(30456))


def repair():
    """Lange Tastendrücke, die bis Version 1.5.0 angelernt wurden, taten nichts."""
    for kind, (name, _) in keymaps.LEARNED.items():
        path = xbmcvfs.translatePath(KEYMAPS + name)
        try:
            with open(path, encoding='utf-8') as handle:
                code = keymaps.broken_code(handle.read())
            if code is not None:
                _write(code, kind)
        except (OSError, UnicodeError):
            pass    # keine Taste angelernt


def _write(code, kind):
    path = xbmcvfs.translatePath(KEYMAPS + keymaps.LEARNED[kind][0])
    for other, (name, _) in keymaps.LEARNED.items():
        # Eine Taste kann nur eines: Die neue Belegung ersetzt die bisherige
        taken = xbmcvfs.translatePath(KEYMAPS + name)
        if other != kind and os.path.exists(taken):
            with open(taken, encoding='utf-8') as handle:
                same = '<{}>'.format(keymaps.learned_key(code)) in handle.read()
            if same:
                os.remove(taken)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(keymaps.for_learned(code, kind))
    keyreload.request()
    keyreload.finish()
