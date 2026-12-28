# -*- coding: utf-8 -*-
"""Kamera-Knopf in Kodis Playerleiste.

Kodi bietet Addons dort keinen Platz an. Der Dienst setzt den Knopf deshalb in
das Fenster der Leiste ein, sobald sie zum ersten Mal offen ist. Danach bleibt
er dort, bis die Oberfläche neu geladen wird.

Erreichbar wird er auf zwei Wegen. In Kodis Standard-Oberfläche sind die Nummern
der Nachbarn bekannt, er reiht sich einfach zwischen ihnen ein. Bei allen
anderen springt eine Pfeiltaste zu ihm, über eine Tastenbelegung, die nur bei
offener Leiste gilt.
"""
import os

import xbmc
import xbmcgui
import xbmcvfs

from . import keymaps, keyreload, kodi, layout, screen

WINDOW = 12901
OPEN = 'Window.IsActive(videoosd)'
DOWN, UP, MOUSE = range(3)
KEYMAP = 'special://userdata/keymaps/zz.frigate.overlay.bar.xml'

# In diesen Unterfenstern verschwindet die Leiste selbst
SUBDIALOGS = ('sliderdialog', 'osdaudiosettings', 'osdvideosettings', 'osdsubtitlesettings',
              'osdcmssettings', 'videobookmarks', 'playerprocessinfo', 'pvrosdchannels',
              'pvrchannelguide')

# Knöpfe der Leiste in Kodis Standard-Oberfläche
ESTUARY = 'skin.estuary'
ESTUARY_LEFT = (600, 601, 602, 603, 606, 607, 608)
ESTUARY_RIGHT = (804,) + tuple(range(70040, 70049))
ESTUARY_SEEK = 87


class BarButton:
    def __init__(self):
        self._path = xbmcvfs.translatePath(KEYMAP)
        self._was_open = False
        self._previous = ''
        # Ein Knopf vom vorigen Lauf des Dienstes ist noch da
        self._now = screen.ask(screen.BAR)
        self._signature = None
        self._echo = screen.Echo()
        self._write_keys(None)

    def tick(self, settings):
        """Hält den Knopf bereit. Rückgabe: ob er gerade gedrückt wurde."""
        skin = xbmc.getSkinDir()
        wanted = settings.bar_button and skin not in layout.OWN_BUTTON
        signature = (wanted, skin, settings.bar_size, settings.bar_reach,
                     layout.button_place(skin, settings.bar_places))
        if signature != self._signature and self._now:
            self._remove()
        if not xbmc.getCondVisibility(OPEN):
            self._was_open = False
            self._echo.forget()
            return False
        if not self._was_open or signature != self._signature:
            if wanted and not self._is_there():
                if not self._echo.heard():
                    return False
                self._add(signature)
            self._was_open = True
            self._signature = signature
        return bool(self._now) and self._pressed()

    def release(self):
        """Dienst endet: nur die Tasten freigeben, die Oberfläche nicht anfassen.

        Der Knopf blendet sich über seine Bedingung selbst aus.
        """
        self._write_keys(None)

    # -- Einbau --------------------------------------------------------------------

    def _add(self, signature):
        _, skin, percent, reach, place = signature
        window = xbmcgui.Window(WINDOW)
        x, y, size = layout.button_box(place, percent, window.getWidth(), window.getHeight())
        # Ohne Schriftart: Sie würde ungültig, wenn Kodi die Oberfläche neu lädt,
        # und ein Knopf mit ungültiger Schriftart bringt Kodi zum Absturz
        button = xbmcgui.ControlRadioButton(
            x, y, size, size, label='', font='', focusTexture=kodi.media('round.png'),
            noFocusTexture='', focusOnTexture='', noFocusOnTexture='',
            focusOffTexture='', noFocusOffTexture='')
        # Fängt die Pfeiltasten ab, mit denen man den Knopf wieder verlässt
        way_back = xbmcgui.ControlButton(
            x, y, 1, 1, label='', font='', focusTexture='', noFocusTexture='')
        icon = xbmcgui.ControlImage(x, y, size, size, kodi.media('camera.png'))
        controls = [way_back, button, icon]
        window.addControls(controls)
        hidden = ['Window.IsVisible({})'.format(name) for name in SUBDIALOGS]
        if skin.startswith(ESTUARY):
            hidden.append('Window.IsVisible(1110)')
        condition = '{} + String.IsEmpty(Window(home).Property({})) + ![{}]'.format(
            screen.ENABLED, screen.PLACING, ' | '.join(hidden))
        for control in controls:
            control.setVisibleCondition(condition)
            control.setAnimations([
                ('WindowOpen', 'effect=fade start=0 end=100 time=300'),
                ('WindowClose', 'effect=fade start=100 end=0 time=300')])
        wired = skin == ESTUARY and self._line_up(window, button, reach)
        if not wired:
            button.setNavigation(way_back, way_back, way_back, way_back)
        number = button.getId()
        self._write_keys(None if wired or reach == MOUSE else (number, reach))
        self._now = {'skin': skin, 'button': number, 'back': way_back.getId(),
                     'icon': icon.getId(), 'x': x, 'y': y, 'wired': wired}
        screen.tell(screen.BAR, self._now)

    @staticmethod
    def _line_up(window, button, reach):
        """Reiht den Knopf in Estuary zwischen die vorhandenen ein."""
        try:
            left = [window.getControl(number) for number in ESTUARY_LEFT]
            right = [window.getControl(number) for number in ESTUARY_RIGHT]
            seek = window.getControl(ESTUARY_SEEK)
        except RuntimeError:
            return False
        for neighbour in left + right:
            if reach == DOWN:
                neighbour.controlDown(button)
            elif reach == UP:
                neighbour.controlUp(button)
        left[-1].controlRight(button)
        right[0].controlLeft(button)
        button.setNavigation(seek, button, left[-1], right[0])
        return True

    @staticmethod
    def _undo_line_up(window):
        left = [window.getControl(number) for number in ESTUARY_LEFT]
        right = [window.getControl(number) for number in ESTUARY_RIGHT]
        seek = window.getControl(ESTUARY_SEEK)
        for neighbour in left + right:
            neighbour.controlDown(neighbour)    # wie vorher: ohne Wirkung
            neighbour.controlUp(seek)
        left[-1].controlRight(right[0])
        right[0].controlLeft(left[-1])

    def _is_there(self):
        """Nach einem Wechsel der Oberfläche ist das Fenster neu und leer."""
        if not self._now or self._now.get('skin') != xbmc.getSkinDir():
            return False
        window = xbmcgui.Window(WINDOW)
        try:
            control = window.getControl(self._now['button'])
            return control.getX() == self._now['x'] and control.getY() == self._now['y']
        except (RuntimeError, KeyError):
            return False

    def _remove(self):
        if self._is_there():
            window = xbmcgui.Window(WINDOW)
            try:
                if self._now.get('wired'):
                    self._undo_line_up(window)
                window.removeControls([window.getControl(self._now[name])
                                       for name in ('button', 'back', 'icon')])
            except (RuntimeError, KeyError) as error:
                kodi.log('Kamera-Knopf: {}'.format(error), xbmc.LOGWARNING)
        self._now = {}
        screen.tell(screen.BAR, None)
        self._write_keys(None)

    # -- Bedienung -------------------------------------------------------------------

    def _pressed(self):
        number = self._now['button']
        if xbmc.getCondVisibility('Control.HasFocus({})'.format(number)):
            window = xbmcgui.Window(WINDOW)
            try:
                control = window.getControl(number)
                if control.isSelected():
                    control.setSelected(False)
                    return True
            except RuntimeError:
                self._was_open = False      # Fenster ist neu, beim nächsten Mal einbauen
        elif xbmc.getCondVisibility('Control.HasFocus({})'.format(self._now['back'])):
            if self._previous:
                xbmc.executebuiltin('SetFocus({})'.format(self._previous))
        elif xbmcgui.getCurrentWindowDialogId() == WINDOW:
            current = xbmc.getInfoLabel('System.CurrentControlID')
            # Zwischen beiden Abfragen kann der Fokus schon weitergesprungen sein
            if current not in ('', '0', str(number), str(self._now['back'])):
                self._previous = current
        return False

    def _write_keys(self, wish):
        """wish: (Nummer des Knopfs, Richtung) oder None für keine Belegung."""
        text = keymaps.for_bar(*wish) if wish else ''
        try:
            before = ''
            if os.path.exists(self._path):
                with open(self._path, encoding='utf-8') as handle:
                    before = handle.read()
            if text == before:
                return
            if text:
                os.makedirs(os.path.dirname(self._path), exist_ok=True)
                with open(self._path, 'w', encoding='utf-8') as handle:
                    handle.write(text)
            else:
                os.remove(self._path)
        except OSError as error:
            kodi.log('Tastenbelegung: {}'.format(error), xbmc.LOGWARNING)
        keyreload.request()
