# -*- coding: utf-8 -*-
"""Kamera-Knopf mit den Pfeiltasten auf der echten Playerleiste verschieben.

Läuft als eigenes Skript. Ohne laufendes Video gäbe es keine Playerleiste, dann
spielt das Addon so lange ein kurzes, schwarzes Video ab.
"""
import json
import time

import xbmc
import xbmcgui

from . import bar, kodi, layout, screen

ACTION_MOVES = {1: (-1, 0), 2: (1, 0), 3: (0, -1), 4: (0, 1)}
ACTION_SELECT, ACTION_CLICK, ACTION_MOUSE_MOVE = 7, 100, 107
ACTION_BACK = (9, 10, 92)

STEP = 3            # Bildpunkte je Tastendruck, bei 1080 Zeilen
FASTEST = 24        # bei gehaltener Taste
HOLD_GAP = 0.2
ALIGN_CENTER = 2 | 4


class _Window(xbmcgui.WindowDialog):
    owner = None

    def build(self, spot, percent):
        self._percent = percent
        width, height = self.getWidth(), self.getHeight()
        white = kodi.media('white.png')
        line = (int(width * .15), int(height * .30), int(width * .70), int(height * .085))
        self._round = xbmcgui.ControlImage(0, 0, 10, 10, kodi.media('round.png'))
        self._icon = xbmcgui.ControlImage(0, 0, 10, 10, kodi.media('camera.png'))
        # Ohne fokussiertes Element verschweigt Kodi dem Fenster die Maus
        surface = xbmcgui.ControlButton(
            0, 0, width, height, label='', font='', focusTexture='', noFocusTexture='')
        self.addControls([
            surface, xbmcgui.ControlImage(*line, filename=white, colorDiffuse='0xE6141A20'),
            xbmcgui.ControlLabel(*line, label=kodi.text(30670), font='font13',
                                 textColor='0xFFFFFFFF', alignment=ALIGN_CENTER),
            self._round, self._icon])
        self.setFocus(surface)
        self.move(spot)

    def move(self, spot):
        x, y, size = layout.button_box(spot, self._percent, self.getWidth(), self.getHeight())
        for control in (self._round, self._icon):
            control.setPosition(x, y)
            control.setWidth(size)
            control.setHeight(size)

    def onControl(self, control):  # pylint: disable=invalid-name
        if self.owner is not None:
            self.owner.pressed()

    def onAction(self, action):  # pylint: disable=invalid-name
        if self.owner is not None:
            self.owner.act(action.getId(), action.getAmount1(), action.getAmount2())


class _Placing:
    def __init__(self, settings):
        self._settings = settings
        self._skin = xbmc.getSkinDir()
        self._spot = list(layout.button_place(self._skin, settings.bar_places))
        self._monitor = xbmc.Monitor()
        self._window = None
        self._result = None         # True speichern, False abbrechen
        self._pace, self._last = STEP, (0, 0)
        self._moved = False
        self._mouse = None
        self._pressed_at = 0

    def run(self):
        borrowed = not xbmc.getCondVisibility('Player.HasVideo')
        if borrowed:
            xbmc.Player().play(kodi.media('empty.mp4'), windowed=False)
            if not self._wait('Player.HasVideo', 10):
                return
        screen.tell(screen.PLACING, '1')
        try:
            if self._show_bar() and self._open_window():
                self._loop()
        finally:
            if self._window is not None:
                self._window.owner = None
            if screen.is_free(self._monitor):
                if self._window is not None:
                    self._window.close()
                screen.tell(screen.PLACING, None)
                if borrowed:
                    kodi.stop_player()
        if self._result:
            places = dict(self._settings.bar_places)
            places[self._skin] = [round(value, 4) for value in self._spot]
            kodi.addon().setSetting('bar_places', json.dumps(places))
            kodi.notify(kodi.addon().getAddonInfo('name'), kodi.text(30671), seconds=4)
        if borrowed and not self._monitor.abortRequested():
            kodi.open_settings()

    def _wait(self, condition, seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if xbmc.getCondVisibility(condition):
                return True
            if self._monitor.waitForAbort(0.05):
                return False
        return False

    def _show_bar(self):
        if not xbmc.getCondVisibility('VideoPlayer.IsFullscreen'):
            xbmc.executebuiltin('ActivateWindow(fullscreenvideo)')
            if not self._wait('Window.IsVisible(fullscreenvideo)', 5):
                return False
        xbmc.executebuiltin('ActivateWindow(videoosd)')
        return self._wait('Window.IsVisible(videoosd)', 5)

    def _open_window(self):
        window = _Window()
        window.build(self._spot, self._settings.bar_size)
        window.owner = self
        if not screen.open_window(window, self._monitor):
            return False
        self._window = window
        return True

    def _loop(self):
        while self._result is None and not self._monitor.waitForAbort(0.03):
            if not screen.is_open(self._window):
                self._window = None     # schon weg, nicht mehr anfassen
                return
            if not xbmc.getCondVisibility(screen.ENABLED + ' + Player.HasVideo'):
                return
            if self._pressed_at and time.monotonic() - self._pressed_at > 0.1:
                self._click()
            if self._moved:
                self._moved = False
                self._window.move(self._spot)

    def pressed(self):
        """OK oder Mausklick auf die Fläche.

        Bei offener Playerleiste verschweigt Kodi manchmal den Klick selbst. Auf
        OK folgt immer sofort die Taste, bleibt sie aus, war es die Maus.
        """
        self._pressed_at = time.monotonic()

    def _click(self):
        self._pressed_at = 0
        if self._mouse is not None:
            self._move_to(*self._mouse)

    def act(self, action, x, y):
        if action in ACTION_MOVES:
            right, down = ACTION_MOVES[action]
            now = time.monotonic()
            held = self._last[0] == action and now - self._last[1] < HOLD_GAP
            self._pace = min(FASTEST, self._pace + 1) if held else STEP
            self._last = (action, now)
            self._move_to(self._spot[0] + right * self._pace / 1920.0,
                          self._spot[1] + down * self._pace / 1080.0)
        elif action in (ACTION_CLICK, ACTION_MOUSE_MOVE):
            self._mouse = (x / float(xbmcgui.getScreenWidth()),
                           y / float(xbmcgui.getScreenHeight()))
            if action == ACTION_CLICK:
                self._click()
        elif action == ACTION_SELECT:
            self._pressed_at = 0
            self._result = True
        elif action in ACTION_BACK:
            self._result = False

    def _move_to(self, x, y):
        self._spot = [max(0.02, min(0.98, x)), max(0.03, min(0.97, y))]
        self._moved = True


def place():
    if xbmc.getSkinDir() in layout.OWN_BUTTON:
        xbmcgui.Dialog().ok(kodi.addon().getAddonInfo('name'), kodi.text(30673))
        return
    _Placing(kodi.Settings()).run()


def reset():
    """Voreinstellung für die gerade benutzte Oberfläche."""
    settings, source = kodi.Settings(), kodi.addon()
    places = dict(settings.bar_places)
    places.pop(xbmc.getSkinDir(), None)
    source.setSetting('bar_places', json.dumps(places))
    source.setSetting('bar_size', '100')
    source.setSetting('bar_reach', str(bar.DOWN))
    kodi.notify(source.getAddonInfo('name'), kodi.text(30672), seconds=4)
