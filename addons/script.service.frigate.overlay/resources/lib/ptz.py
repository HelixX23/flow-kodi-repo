# -*- coding: utf-8 -*-
"""Bedienung drehbarer Kameras im Livebild.

Im Livebild gibt es nichts zu spulen und nichts auszuwählen. Deshalb darf hier
ein durchsichtiges Fenster alle Tasten entgegennehmen. Nur so erfährt das Addon,
dass eine Pfeiltaste gehalten wird.

Das Fenster läuft als eigenes Skript und nicht im Dienst: Wird der Dienst
beendet, etwa bei einem Update, wartet Kodi auf ihn. Müsste er dann noch ein
Fenster schließen, würden beide aufeinander warten.
"""
import json
import time

import xbmc
import xbmcgui

from . import kodi
from .client import pretty
from .ptzmotor import (DOWN, LEFT, RIGHT, UP, ZOOM_IN, ZOOM_OUT, Abilities,
                       Inquiry, PtzMotor)

HOME = 10000
STATE = 'frigate.overlay.ptz'           # welche Kamera gerade zu bedienen ist
MENU_OPEN = 'frigate.overlay.ptz.menu'
TILES = 'frigate.overlay.tiles'         # sichtbare Kacheln, siehe overlay.py
HOVER = 'frigate.overlay.hover'
ANSWER = 'frigate.overlay.ptz.answer'

HINT_SECONDS = 7
STEPS = (50, 100, 150, 200, 300, 400, 500, 700, 1000, 1500)     # Auswahl im Menü, in ms
ENABLED = 'System.AddonIsEnabled({})'.format(kodi.ADDON_ID)
STILL_NEEDED = ENABLED + ' + VideoPlayer.IsFullscreen'

ACTION_LEFT, ACTION_RIGHT, ACTION_UP, ACTION_DOWN = 1, 2, 3, 4
ACTION_SELECT = 7
ACTION_BACK = (9, 10, 92)
ACTION_ZOOM_IN = (5, 77, 104)       # Kanal/Bild auf, Vorspulen, Mausrad
ACTION_ZOOM_OUT = (6, 78, 105)
ACTION_MENU = (24, 117, 163)        # Steuerleiste, Kontextmenü, Menü
ACTION_CLICK = (100, 101)           # links, rechts
ACTION_MOUSE_MOVE = 107

DIRECTIONS = {ACTION_LEFT: LEFT, ACTION_RIGHT: RIGHT, ACTION_UP: UP, ACTION_DOWN: DOWN}
ZOOMS = dict([(action, ZOOM_IN) for action in ACTION_ZOOM_IN]
             + [(action, ZOOM_OUT) for action in ACTION_ZOOM_OUT])

ALIGN_CENTER = 2 | 4

# jeweils Schwenken, Zoomen
STEP_TEXTS = (30488, 30489)
STEP_SETTINGS = (('ptz_move_step', 30185), ('ptz_zoom_step', 30186))


class PtzControl:
    """Dienstseite: startet das Skript und meldet, wann es nicht mehr nötig ist."""

    def __init__(self):
        self._inquiry = None
        self._running = False
        self._serial = 0
        xbmcgui.Window(HOME).clearProperty(STATE)

    def update(self, client, opening, shown):
        """opening: Kamera, die gerade geöffnet wird oder läuft, oder None.
        shown: (Kamera, Titel), deren Livebild zu sehen ist, oder None.
        """
        if self._running and (shown is None or shown[0] != self._inquiry.camera):
            self._finish()
        if self._inquiry is not None and self._inquiry.camera != opening:
            self._inquiry.stop()
            self._inquiry = None
        if opening is not None and self._inquiry is None:
            # Schon beim Öffnen fragen, dann ist die Antwort mit dem Bild da
            self._inquiry = Inquiry(client, opening, kodi.log)
            self._inquiry.start()
        if (shown is not None and not self._running and shown[0] == opening
                and self._inquiry.abilities and any(self._inquiry.abilities)):
            self._start(shown[1], self._inquiry.abilities)

    def halt(self):
        """Dienst endet: nichts mehr anfassen, das Skript bemerkt es selbst."""
        if self._inquiry is not None:
            self._inquiry.stop()

    def _start(self, title, abilities):
        self._running = True
        self._serial += 1
        kodi.log('Kamerasteuerung für {}: Schwenken {}, Zoom {}, {} Positionen'.format(
            self._inquiry.camera, abilities.move, abilities.zoom, len(abilities.presets)))
        xbmcgui.Window(HOME).setProperty(STATE, json.dumps({
            'serial': self._serial, 'camera': self._inquiry.camera,
            'title': title, 'abilities': abilities}))
        xbmc.executebuiltin('RunScript({},ptz)'.format(kodi.ADDON_ID))

    def _finish(self):
        self._running = False
        home = xbmcgui.Window(HOME)
        home.clearProperty(STATE)
        if home.getProperty(MENU_OPEN):
            xbmc.executebuiltin('Dialog.Close(selectdialog)')


# -- Skriptseite ---------------------------------------------------------------

class _Window(xbmcgui.WindowDialog):
    """Unsichtbar bis auf den Hinweis am unteren Rand."""

    remote = None

    def build(self):
        width, height = self.getWidth(), self.getHeight()
        bar = (round(width * 0.18), round(height * 0.90),
               round(width * 0.64), round(height * 0.054))
        self._bar = xbmcgui.ControlImage(
            *bar, filename=kodi.media('white.png'), colorDiffuse='0xD9141A20')
        self._label = xbmcgui.ControlLabel(
            *bar, label='', font='font13', textColor='0xFFFFFFFF', alignment=ALIGN_CENTER)
        # Ohne fokussiertes Element verschweigt Kodi dem Fenster die Maus
        surface = xbmcgui.ControlButton(
            0, 0, width, height, label='', focusTexture='', noFocusTexture='')
        self.addControls([surface, self._bar, self._label])
        self.setFocus(surface)
        self.show_hint('')

    def show_hint(self, text):
        self._bar.setVisible(bool(text))
        self._label.setVisible(bool(text))
        if text:
            self._label.setLabel(text)

    def onAction(self, action):  # pylint: disable=invalid-name
        if self.remote is not None:
            self.remote.act(action.getId(), action.getAmount1(), action.getAmount2())


class _Remote:
    """Übersetzt Tasten und Maus in Bewegungen der Kamera."""

    def __init__(self, state, settings):
        self._home = xbmcgui.Window(HOME)
        self._serial = state['serial']
        self._camera = state['camera']
        self._title = state['title']
        self._abilities = Abilities(*state['abilities'])
        self._hints = settings.hint
        self._steps = [settings.move_step, settings.zoom_step]
        self._motor = PtzMotor(settings.client(), self._camera, kodi.log, *self._steps)
        self._zoom_with_arrows = self._abilities.zoom and not self._abilities.move
        self._hint_until = 0
        self._menu_wanted = False
        self._hovering = False
        self._window = _Window()

    def run(self):
        monitor = xbmc.Monitor()
        self._motor.start()
        self._window.build()
        self._window.remote = self
        self._window.show()
        if self._hints:
            self._explain()
        next_check = 0
        try:
            while not monitor.waitForAbort(0.04):
                now = time.monotonic()
                if now >= next_check:
                    next_check = now + 0.2
                    if not self._needed():
                        break
                if self._hint_until and now > self._hint_until:
                    self._hint_until = 0
                    self._window.show_hint('')
                if self._menu_wanted:
                    self._menu_wanted = False
                    self._menu()
        finally:
            self._motor.stop()
            self._window.remote = None
            if self._screen_is_free(monitor):
                self._hover(False)
                self._window.close()
            self._motor.join(2)

    def _screen_is_free(self, monitor):
        """Wartet, bis Kodis Oberfläche antwortet. False, wenn Kodi endet.

        close() hält ganz Python an, bis die Oberfläche es ausgeführt hat.
        Während Kodi den Dienst beendet, wartet die Oberfläche aber selbst auf
        Python. Ein Befehl, auf den niemand wartet, zeigt, wann sie frei ist.
        """
        if not xbmc.getCondVisibility(ENABLED) and monitor.waitForAbort(1.5):
            return False
        sign = str(time.monotonic())
        xbmc.executebuiltin('SetProperty({},{},home)'.format(ANSWER, sign))
        while self._home.getProperty(ANSWER) != sign:
            if monitor.waitForAbort(0.03):
                return False
        return not monitor.abortRequested()

    def _needed(self):
        state = _state()
        return (state is not None and state['serial'] == self._serial
                and xbmc.getCondVisibility(STILL_NEEDED))

    def _say(self, text):
        self._window.show_hint(text)
        self._hint_until = time.monotonic() + HINT_SECONDS

    def _explain(self):
        parts = []
        if self._zoom_with_arrows:
            parts.append(kodi.text(30483))
        else:
            if self._abilities.move:
                parts.append(kodi.text(30480))
            if self._abilities.zoom:
                parts.append(kodi.text(30481))
        parts.append(kodi.text(30482))
        self._say('   ·   '.join(parts))

    # -- Eingaben ----------------------------------------------------------------

    def act(self, action, x, y):
        command = self._movement(action)
        if command:
            self._motor.press(command)
            if self._motor.broken:
                self._say(kodi.text(30487))
        elif action in ACTION_BACK:
            if self._tiles().get('keys'):
                kodi.tell_service('tile_close')
            else:
                self._leave()
        elif action == ACTION_SELECT:
            if self._tiles().get('keys'):
                kodi.tell_service('tile_open')
            else:
                self._menu_wanted = True
        elif action in ACTION_MENU:
            xbmc.executebuiltin('ActivateWindow(videoosd)')
        elif action == ACTION_MOUSE_MOVE:
            self._hover(self._tile_at(x, y) is not None)
        elif action in ACTION_CLICK:
            hit = self._tile_at(x, y)
            if hit:
                kodi.tell_service('tile_click', hit)
            else:
                self._menu_wanted = True

    def _movement(self, action):
        if action in ZOOMS:
            return ZOOMS[action] if self._abilities.zoom else None
        if self._zoom_with_arrows and action in (ACTION_UP, ACTION_DOWN):
            return ZOOM_IN if action == ACTION_UP else ZOOM_OUT
        return DIRECTIONS.get(action) if self._abilities.move else None

    def _leave(self):
        kodi.tell_service('leave_live', {'camera': self._camera})

    # -- Kacheln anderer Kameras liegen unter diesem Fenster ---------------------

    def _tiles(self):
        return _read(self._home, TILES) or {}

    def _tile_at(self, x, y):
        """Kachel unter der Maus. Die Maus kommt in echten Bildpunkten an."""
        x /= float(xbmcgui.getScreenWidth())
        y /= float(xbmcgui.getScreenHeight())
        for camera, tile, cross in self._tiles().get('areas', ()):
            for wish, (left, top, width, height) in (('close', cross), ('open', tile)):
                if left <= x <= left + width and top <= y <= top + height:
                    return {'wish': wish, 'camera': camera}
        return None

    def _hover(self, active):
        """Blendet das Kreuz der Kacheln ein, solange die Maus darüber ist."""
        if active != self._hovering:
            self._hovering = active
            if active:
                self._home.setProperty(HOVER, '1')
            else:
                self._home.clearProperty(HOVER)

    # -- Menü --------------------------------------------------------------------

    def _menu(self):
        entries = [(pretty(name), lambda name=name: self._motor.go_to(name))
                   for name in self._abilities.presets]
        if self._abilities.zoom and self._abilities.move:
            entries.append((kodi.text(30485 if self._zoom_with_arrows else 30484),
                            self._switch_arrows))
        kinds = [index for index, able in enumerate(self._abilities[:2]) if able]
        entries += [(kodi.text(STEP_TEXTS[index]).format(round(self._steps[index] * 1000)),
                     lambda index=index: self._choose_step(index)) for index in kinds]
        entries.append((kodi.text(30486), self._leave))
        choice = self._ask(self._title, [title for title, _ in entries])
        if choice >= 0:
            entries[choice][1]()

    def _ask(self, heading, titles, preselect=-1):
        self._home.setProperty(MENU_OPEN, '1')
        try:
            return xbmcgui.Dialog().select(heading, titles, preselect=preselect)
        finally:
            self._home.clearProperty(MENU_OPEN)

    def _choose_step(self, index):
        """Schrittweite gleich hier ändern, dann lässt sie sich sofort ausprobieren."""
        current = round(self._steps[index] * 1000)
        values = sorted(set(STEPS) | {current})
        choice = self._ask(kodi.text(STEP_SETTINGS[index][1]),
                           ['{} ms'.format(value) for value in values],
                           values.index(current))
        if choice >= 0 and values[choice] != current:
            self._steps[index] = values[choice] / 1000.0
            self._motor.set_steps(*self._steps)
            kodi.addon().setSetting(STEP_SETTINGS[index][0], str(values[choice]))

    def _switch_arrows(self):
        self._zoom_with_arrows = not self._zoom_with_arrows
        self._explain()


def _read(window, name):
    try:
        return json.loads(window.getProperty(name))
    except ValueError:
        return None


def _state():
    return _read(xbmcgui.Window(HOME), STATE)


def run_remote():
    state = _state()
    if state is not None:       # sonst ist das Livebild schon wieder vorbei
        _Remote(state, kodi.Settings()).run()
