# -*- coding: utf-8 -*-
"""Lässt eine Taste auswählen oder anlernen und trägt sie in Kodi ein."""
import os
import threading

import xbmc
import xbmcgui
import xbmcvfs

from . import keymaps, kodi

WAIT_SECONDS = 12
FOLDER = 'special://userdata/keymaps/'
# Kodi lädt die Dateien nach Namen sortiert, die letzte gewinnt
FILENAME = 'zz.homeassistant.scene.xml'

CHOICES = ((keymaps.PLAY_PAUSE, 30330), (keymaps.MENU, 30331), (keymaps.OK, 30332),
           (keymaps.LEARNED, 30333), (keymaps.NONE, 30334))

# Ohne diese Tasten wäre Kodi kaum noch bedienbar: Pfeile, OK, Zurück, Pause,
# Stopp, Wiedergabe, Lautstärke, Stumm und das Kontextmenü.
ACTION_BACK = (9, 10, 92)
ACTION_ESSENTIAL = (1, 2, 3, 4, 7, 12, 13, 79, 88, 89, 91, 117, 229)

ALIGN_CENTER = 2 | 4


def choose():
    """Zeigt die Auswahl. Rückgabe: ob sich etwas geändert hat."""
    current = kodi.addon().getSetting('key') or keymaps.NONE
    names = [choice for choice, _ in CHOICES]
    picked = xbmcgui.Dialog().select(
        kodi.text(30130), [kodi.text(number) for _, number in CHOICES],
        preselect=names.index(current) if current in names else -1)
    if picked < 0:
        return False
    choice, code = names[picked], 0
    if choice == keymaps.LEARNED:
        code = _learn()
        if not code:
            return False
    taken = _other_file_with(choice, code)
    if taken and not xbmcgui.Dialog().yesno(kodi.name(), kodi.text(30453).format(taken)):
        return False
    return assign(choice, code)


def assign_default():
    """Belegt beim ersten Einrichten Play/Pause, sofern die Taste frei ist."""
    if kodi.addon().getSetting('key') or _other_file_with(keymaps.PLAY_PAUSE, 0):
        return False
    return assign(keymaps.PLAY_PAUSE)


def assign(choice, code=0):
    path = _path(FILENAME)
    try:
        if choice != keymaps.NONE:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'w', encoding='utf-8') as handle:
                handle.write(keymaps.build(choice, code))
        elif os.path.exists(path):
            os.remove(path)
    except OSError as error:
        kodi.log('Tastenbelegung: {}'.format(error), xbmc.LOGWARNING)
        xbmcgui.Dialog().ok(kodi.name(), kodi.text(30454))
        return False
    _reload()
    source = kodi.addon()
    source.setSetting('key', choice)
    source.setSetting('key_name', kodi.text(dict(CHOICES)[choice]).rstrip(' …'))
    return True


def _path(filename):
    return os.path.join(xbmcvfs.translatePath(FOLDER), filename)


def _reload():
    xbmc.executebuiltin('Action(reloadkeymaps)')


def _other_file_with(choice, code):
    """Name einer anderen Belegungsdatei, die dieselbe Taste benutzt, sonst ''."""
    if choice == keymaps.NONE:
        return ''
    try:
        names = sorted(os.listdir(_path('')))
    except OSError:
        return ''
    for name in names:
        if name == FILENAME or not name.lower().endswith('.xml'):
            continue
        try:
            with open(_path(name), 'rb') as handle:
                if keymaps.uses_same_key(handle.read(), choice, code):
                    return name
        except OSError:
            continue
    return ''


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


def _learn():
    """Rückgabe: Nummer der gedrückten Taste oder 0."""
    # Eine schon belegte Taste würde die Szene schalten, statt hier anzukommen
    own, parked = _path(FILENAME), _path(FILENAME + '.off')
    paused = os.path.exists(own)
    if paused:
        os.replace(own, parked)
        _reload()
        xbmc.sleep(300)
    try:
        dialog = _KeyDialog()
        timer = threading.Timer(WAIT_SECONDS, dialog.close)
        timer.daemon = True
        timer.start()
        dialog.doModal()
        timer.cancel()
        code, essential = dialog.code, dialog.essential
        del dialog
    finally:
        if paused:
            os.replace(parked, own)
            _reload()
    if not code:
        kodi.notify(kodi.text(30452))
        return 0
    if essential:
        xbmcgui.Dialog().ok(kodi.name(), kodi.text(30455))
        return 0
    return code
