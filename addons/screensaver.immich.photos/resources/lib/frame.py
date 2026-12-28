# -*- coding: utf-8 -*-
"""Der Bilderrahmen selbst: ein Fenster, das Kodi als Bildschirmschoner startet.

Kodi beendet den Bildschirmschoner bei jedem Tastendruck und meldet das über
den Monitor. Dann muss das Fenster sofort verschwinden.
Alle Zugriffe auf die Oberfläche laufen im Hauptthread.
"""
import time

import xbmc
import xbmcgui

from . import captions, kodi
from .loader import Loader

# Nummern aus resources/skins/Default/1080i/screensaver-immich.xml
BACKDROP, PHOTO, PHOTO_FILLING, MESSAGE = 100, 101, 102, 103

HOME = 10000
LAST_SHOWN = 'screensaver.immich.photos.last'
CLEAR_AFTER = 0.8           # so lange bleibt das alte Foto unter dem neuen stehen
SWAP_SIDES_AFTER = 5 * 60   # Uhr und Text wechseln die Seite, damit nichts einbrennt
MESSAGE_FOR = 120


def main():
    settings = kodi.Settings()
    window = Window('screensaver-immich.xml', kodi.path(), 'Default', '1080i')
    try:
        window.run(settings)
    finally:
        del window


class _Monitor(xbmc.Monitor):
    def __init__(self):
        super().__init__()
        self.ended = False

    def onScreensaverDeactivated(self):  # pylint: disable=invalid-name
        self.ended = True


class Window(xbmcgui.WindowXMLDialog):
    def run(self, settings):
        self._settings = settings
        self._monitor = _Monitor()
        self._ended = False
        self._clear = None          # (Zeitpunkt, Nummer des Elements)
        self.show()
        self._set('side', 'left')
        self._set('clock', '1' if settings.show_clock else '')
        loader = None
        try:
            if settings.complete:
                home = xbmcgui.Window(HOME)
                loader = Loader(settings, home.getProperty(LAST_SHOWN))
                loader.start()
                self._loop(loader, home)
            else:
                self._set('clock', '')
                self._message(30439)
                self._wait_until_ended(MESSAGE_FOR)
                self._message(None)
                self._wait_until_ended()
        finally:
            self.close()
            if loader is not None:
                loader.stop()
                loader.join(12)
                loader.clean_up()

    def onAction(self, action):  # pylint: disable=invalid-name
        # Kommt nur an, wenn Kodi den Bildschirmschoner nicht selbst beendet
        if action.getId() in (7, 9, 10, 13, 92, 100):
            self._ended = True

    def _over(self):
        return self._ended or self._monitor.ended

    def _wait_until_ended(self, seconds=float('inf')):
        until = time.monotonic() + seconds
        while time.monotonic() < until and not self._over():
            if self._monitor.waitForAbort(0.2):
                self._ended = True

    def _loop(self, loader, home):
        next_change = 0
        swap_at = time.monotonic() + SWAP_SIDES_AFTER
        clock_due = 0
        problem_since = None
        while not self._over():
            now = time.monotonic()
            if self._clear and now >= self._clear[0]:
                self._picture(self._clear[1], '')
                self._clear = None
            if self._settings.show_clock and now >= clock_due:
                clock_due = now + 20
                self._set('today', kodi.today())
            if now >= swap_at:
                swap_at = now + SWAP_SIDES_AFTER
                self._set('side', 'right' if self.getProperty('side') == 'left' else 'left')
            if now >= next_change:
                slide = loader.take()
                if slide is not None:
                    self._message(None)
                    problem_since = None
                    self._show(slide)
                    home.setProperty(LAST_SHOWN, slide.photo.id)
                    next_change = now + self._settings.seconds
                elif next_change == 0 and loader.problem:
                    # Noch nie ein Foto gezeigt: erklären, woran es liegt
                    problem_since = problem_since or now
                    self._message(loader.problem if now - problem_since < MESSAGE_FOR else None)
            if self._monitor.waitForAbort(0.2):
                break

    def _show(self, slide):
        filling = self._settings.fill and slide.landscape
        new, old = (PHOTO_FILLING, PHOTO) if filling else (PHOTO, PHOTO_FILLING)
        if self._clear:
            self._picture(self._clear[1], '')
        self._picture(BACKDROP, slide.backdrop)
        self._picture(new, slide.file)
        self._clear = (time.monotonic() + CLEAR_AFTER, old)
        lines = []
        if self._settings.show_place:
            lines.append(captions.place_text(slide.photo, kodi.is_german()))
        if self._settings.show_taken:
            lines.append(captions.date_text(slide.photo.taken, kodi.text(30440), kodi.month))
        lines = [line for line in lines if line]
        self._set('caption', '[CR]'.join(lines))

    def _picture(self, number, path):
        # Ohne Kodis Bilderspeicher: Er würde von jedem Foto eine Kopie behalten
        self.getControl(number).setImage(path, False)

    def _message(self, number):
        self._set('message', kodi.text(number) if number else '')

    def _set(self, key, value):
        if self.getProperty(key) != value:
            self.setProperty(key, value)
