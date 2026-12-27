# -*- coding: utf-8 -*-
"""Kameraübersicht: laufend aktualisierte Bilder aller Kameras.

Läuft als eigenes Skript. Das Livebild öffnet der Dienst (live.py). Gibt es
keines, zeigt die Übersicht die Kamera selbst groß, mit schnelleren Bildern.
Auch hier gilt: Alle Zugriffe auf die Oberfläche laufen im Hauptthread.
"""
import os
import shutil
import time
from collections import deque

import xbmc
import xbmcgui

from . import events, kodi, layout, screen
from .client import BIRDSEYE, birdseye_shared, camera_names
from .feed import Feed, scratch_folder

ACTION_ARROWS = {1: 'left', 2: 'right', 3: 'up', 4: 'down'}
ACTION_SELECT = 7
ACTION_BACK = (9, 10, 92)
ACTION_PAGES = {5: -1, 6: 1, 104: -1, 105: 1}   # Bild auf/ab, Mausrad
ACTION_CLICK, ACTION_RIGHT_CLICK, ACTION_MOUSE_MOVE = 100, 101, 107

SECONDS_PER_PICTURE = 1.0       # je Kamera im Raster
PICTURES_PER_SECOND = 8         # alle zusammen, schwache Geräte schaffen nicht mehr
BIG_INTERVAL = 0.25
CONFIG_AGAIN = 10
ANSWER_WITHIN = 14              # Prüfung des Livestreams und Neustart des Players

# Maße für 1920 x 1080
EXTRAS = (90, 952, 400, 66)     # erster Knopf unter dem Raster
EXTRA_GAP = 22
SCREEN = layout.Box(0, 0, 1920, 1080)

COLOR_BACK = '0xFF10161C'
COLOR_TEXT = '0xFFE8EEF2'
COLOR_SOFT = '0xFFB0BEC5'
COLOR_CELL = '0xFF1C262E'
COLOR_FOCUS = '0xFF12A1C8'
COLOR_EMPTY = '0xFF0A0E12'
COLOR_STRIP = '0xFF141A20'
ALIGN_CENTER = 2 | 4
ALIGN_MIDDLE = 4
ALIGN_RIGHT = 1 | 4
KEEP_ASPECT = 2


def show(camera=''):
    """Öffnet die Übersicht. Ist sie schon offen, wird sie geschlossen."""
    if screen.close_other(screen.OVERVIEW, screen.OVERVIEW_CLOSE):
        return
    settings = kodi.Settings()
    if not settings.url:
        xbmcgui.Dialog().ok(kodi.addon().getAddonInfo('name'),
                            kodi.text(30421 if not settings.url_valid else 30420))
        return
    view = Overview(settings, camera)
    view.run()
    if view.wants_events:
        events.EventList(settings, '', view.paused).run()


class _Window(xbmcgui.WindowDialog):
    owner = None

    def build(self):
        width, height = self.getWidth(), self.getHeight()
        self._unit = height / 1080.0
        self.heading = self._label((90, 44, 1100, 64), 'font40_title', '0xFFFFFFFF')
        self.page = self._label((1000, 52, 830, 50), 'font12', COLOR_SOFT, ALIGN_RIGHT)
        self.message = self._label((90, 480, 1740, 60), 'font13', COLOR_TEXT, ALIGN_CENTER)
        left = EXTRAS[0] + 2 * (EXTRAS[2] + EXTRA_GAP)
        self.hint = self._label((left, EXTRAS[1], 1830 - left, EXTRAS[3]), 'font12',
                                COLOR_SOFT, ALIGN_RIGHT)
        self.focus = self._image((0, 0, 10, 10), COLOR_FOCUS)
        # Ohne fokussiertes Element verschweigt Kodi dem Fenster die Maus
        self._surface = xbmcgui.ControlButton(
            0, 0, width, height, label='', font='', focusTexture='', noFocusTexture='')
        self.addControls([self._surface, self._image(SCREEN, COLOR_BACK), self.heading,
                          self.page, self.message, self.hint])
        self._big = [self._image(SCREEN, '0xFF000000'),
                     self._image((0, 0, 1920, 1010), '', '', KEEP_ASPECT),
                     self._image((0, 1010, 1920, 70), COLOR_STRIP),
                     self._label((60, 1010, 900, 70)),
                     self._label((960, 1010, 900, 70), 'font12', COLOR_SOFT, ALIGN_RIGHT)]
        self.big_picture, self.big_title, self.big_hint = (
            self._big[1], self._big[3], self._big[4])
        self._grid = []
        self.pictures, self.captions = [], []
        self.setFocus(self._surface)

    def _image(self, box, color, name=None, aspect=0):
        return xbmcgui.ControlImage(
            *self._fit(box), filename=kodi.media('white.png') if name is None else name,
            aspectRatio=aspect, colorDiffuse=color)

    def _label(self, box, font='font13', color=COLOR_TEXT, align=ALIGN_MIDDLE, text=''):
        # Der Text muss hier schon mit. setLabel() vor dem Einbau in das Fenster
        # beschriftet Elemente ohne Nummer, etwa in Kodis Pausenanzeige.
        return xbmcgui.ControlLabel(*self._fit(box), label=text, font=font,
                                    textColor=color, alignment=align)

    def _fit(self, box):
        return [int(round(value * self._unit)) for value in box]

    def lay_out(self, cells, extras):
        """cells: Felder der Kameras, extras: [(Fläche, Beschriftung)]"""
        old = self._grid + ([self.focus] + self._big if self._grid else [])
        if old:
            self.removeControls(old)
        self.pictures, self.captions = [], []
        self._grid = []
        for cell in cells:
            picture = self._image(cell.image, '', '', KEEP_ASPECT)
            caption = self._label(cell.caption)
            inner = layout.Box(cell.image.x, cell.image.y, cell.image.width,
                               cell.image.height + layout.GRID_CAPTION)
            self._grid += [self._image(inner, COLOR_CELL),
                           self._image(cell.image, COLOR_EMPTY), picture, caption]
            self.pictures.append(picture)
            self.captions.append(caption)
        for box, title in extras:
            inner = layout.Box(box.x + 3, box.y + 3, box.width - 6, box.height - 6)
            self._grid += [self._image(inner, COLOR_CELL),
                           self._label(inner, 'font12', COLOR_TEXT, ALIGN_CENTER, title)]
        # Der Rahmen liegt unter den Feldern, das große Bild über allem
        self.addControls([self.focus] + self._grid + self._big)
        self.show_big(False)

    def mark(self, box):
        x, y, width, height = self._fit(box)
        self.focus.setPosition(x, y)
        self.focus.setWidth(width)
        self.focus.setHeight(height)

    def show_big(self, visible):
        for control in self._big:
            control.setVisible(visible)

    def onAction(self, action):  # pylint: disable=invalid-name
        if self.owner is not None:
            self.owner.act(action.getId(), action.getAmount1(), action.getAmount2())


class Overview:
    def __init__(self, settings, camera):
        self._settings = settings
        self._monitor = xbmc.Monitor()
        self._client = settings.client()
        self._folder = scratch_folder()
        self._serial = 0
        self._window = None
        self._job = None
        self._loaded_at = 0
        self._cameras = []          # [(Name, Titel)]
        self._extras = []           # [(Titel, Aufgabe)]
        self._page = 0
        self._index = 0             # Feld auf der Seite, danach die Knöpfe
        self._start_with = camera
        self._cells, self._extra_boxes = [], []
        self._feeds = {}            # Kamera -> Feed
        self._stopped = []
        self._bridge = None         # kleines Bild, bis das erste große da ist
        self._shown = {}            # Kamera -> gezeigte Datei
        self._texts = {}            # Kamera -> gezeigte Beschriftung
        self._big_shown = ''
        self._drawn_page = None
        self._big = None            # (Name, Titel), wenn eine Kamera groß ist
        self._pending = None        # (Name, Titel, bis wann, Zähler) beim Dienst bestellt
        self._wishes = deque(maxlen=50)
        self._live = None
        self._replaced = False      # ein anderes Fenster übernimmt den Film
        self._list_open = False
        self.paused = False
        self.wants_events = False

    # -- Ablauf ------------------------------------------------------------------

    def run(self):
        self._live = screen.ask(screen.PLAYER).get('live')
        others = screen.ask(screen.EVENTS)
        self._list_open = bool(others)
        self.paused = bool(others.get('paused')) or screen.pause_film()
        screen.tell(screen.OVERVIEW_CLOSE, None)
        screen.tell(screen.OVERVIEW, {'visible': True, 'paused': self.paused})
        try:
            window = _Window()
            window.build()
            window.heading.setLabel(kodi.text(30640))
            window.message.setLabel(kodi.text(30649))
            window.owner = self
            self._load()
            if screen.open_window(window, self._monitor):
                self._window = window
                self._browse()
        finally:
            self._stop_feeds()
            if self._window is not None:
                self._window.owner = None
            if screen.is_free(self._monitor):
                if self._window is not None:
                    self._window.close()
                screen.tell(screen.OVERVIEW, None)
                screen.tell(screen.OVERVIEW_CLOSE, None)
                if not (self._replaced or self.wants_events):
                    kodi.tell_service('events_closed')
                    if self.paused and xbmc.getCondVisibility('Player.Paused'):
                        kodi.toggle_pause()
            for feed in self._stopped:
                feed.join(1)
            shutil.rmtree(self._folder, ignore_errors=True)

    def _browse(self):
        checked = 0
        while not self._monitor.waitForAbort(0.04):
            if not screen.is_open(self._window):
                self._window = None     # schon weg, nicht mehr anfassen
                return
            now = time.monotonic()
            if now - checked > 0.2:
                checked = now
                if self._should_leave():
                    return
                self._collect(now)
                self._await_live(now)
            while self._wishes:
                kind, value = self._wishes.popleft()
                if kind == 'mark':
                    self._mark(value)
                elif kind not in ('open', 'close'):
                    self._move(kind, value)
                elif self._big is not None:
                    self._leave_big()
                elif kind == 'open':
                    self._open()
                    if self.wants_events:
                        return
                else:
                    if self._pending is not None:
                        kodi.tell_service('leave_live', {'camera': self._pending[0]})
                    return
            self._show_pictures()

    def _should_leave(self):
        """Ein Livebild und die Ereignisliste gehen vor.

        Startet der Dienst neu, etwa nach einem Update, löscht er OVERVIEW.
        """
        current = screen.ask(screen.PLAYER).get('live')
        list_open = bool(screen.ask(screen.EVENTS))
        self._replaced = (self._replaced or bool(current and current != self._live)
                          or list_open and not self._list_open)
        self._list_open = list_open
        return (self._replaced
                or xbmcgui.Window(screen.HOME).getProperty(screen.OVERVIEW_CLOSE) != ''
                or not screen.ask(screen.OVERVIEW)
                or not xbmc.getCondVisibility(screen.ENABLED))

    def act(self, action, x, y):
        if action in ACTION_BACK or action == ACTION_RIGHT_CLICK:
            self._wishes.append(('close', None))
        elif action == ACTION_SELECT:
            self._wishes.append(('open', None))
        elif action in ACTION_ARROWS:
            self._wishes.append(('step', ACTION_ARROWS[action]))
        elif action in ACTION_PAGES:
            self._wishes.append(('page', ACTION_PAGES[action]))
        elif action in (ACTION_MOUSE_MOVE, ACTION_CLICK):
            # Die Maus kommt in echten Bildpunkten an
            spot = self._spot(x * 1920.0 / xbmcgui.getScreenWidth(),
                              y * 1080.0 / xbmcgui.getScreenHeight())
            if self._big is not None:
                if action == ACTION_CLICK:
                    self._wishes.append(('close', None))
            elif spot is not None:
                self._wishes.append(('mark', spot))
                if action == ACTION_CLICK:
                    self._wishes.append(('open', None))

    def _spot(self, x, y):
        boxes = [cell.frame for cell in self._cells] + self._extra_boxes
        for number, box in enumerate(boxes):
            if box.x <= x < box.x + box.width and box.y <= y < box.y + box.height:
                return number
        return None

    # -- Kameraliste -------------------------------------------------------------

    def _load(self):
        self._job = events.Job('overview', self._client.config)

    def _collect(self, now):
        job = self._job
        if job is None:
            if not self._cameras and now - self._loaded_at > CONFIG_AGAIN:
                self._load()
            return
        if job.is_alive():
            return
        self._job, self._loaded_at = None, now
        if job.error is not None:
            kodi.log('Kameraübersicht: {}'.format(job.error))
            self._window.message.setLabel(kodi.error_text(job.error))
            return
        names = camera_names(job.result)
        self._cameras = list(names.items())
        self._extras = [(kodi.text(30642), 'events')]
        if birdseye_shared(job.result):
            self._extras.append((kodi.text(30643), BIRDSEYE))
        self._window.message.setLabel('' if self._cameras else kodi.text(30424))
        self._window.hint.setLabel(kodi.text(30641))
        for number, (name, _) in enumerate(self._cameras):
            if name == self._start_with:
                self._page, self._index = divmod(number, layout.PER_PAGE)
        self._show_page()

    # -- Raster ------------------------------------------------------------------

    def _visible(self):
        first = self._page * layout.PER_PAGE
        return self._cameras[first:first + layout.PER_PAGE]

    def _pages(self):
        return max(1, -(-len(self._cameras) // layout.PER_PAGE))

    def _show_page(self):
        cameras = self._visible()
        self._cells = layout.grid(len(cameras)) if cameras else []
        x, y, width, height = EXTRAS
        self._extra_boxes = [layout.Box(x + number * (width + EXTRA_GAP), y, width, height)
                             for number in range(len(self._extras))]
        self._window.lay_out(self._cells, [
            (box, title) for box, (title, _) in zip(self._extra_boxes, self._extras)])
        self._window.page.setLabel(
            kodi.text(30647).format(self._page + 1, self._pages()) if self._pages() > 1 else '')
        self._shown, self._texts = {}, {}
        self._drawn_page = self._page
        self._start_feeds()
        self._mark(min(self._index, len(self._cells) + len(self._extras) - 1))

    def _mark(self, index):
        self._index = index
        boxes = [cell.frame for cell in self._cells] + self._extra_boxes
        if 0 <= index < len(boxes):
            self._window.mark(boxes[index])

    def _move(self, kind, value):
        if self._big is not None:
            step = {'left': -1, 'right': 1}.get(value, value if kind == 'page' else 0)
            names = [name for name, _ in self._cameras]
            if step and self._big[0] in names:
                number = (names.index(self._big[0]) + step) % len(names)
                self._page, self._index = divmod(number, layout.PER_PAGE)
                self._enter_big(*self._cameras[number])
            return
        count, last = len(self._cells), self._pages() - 1
        if kind == 'page':
            self._turn(value, self._index)
        elif value == 'right' and self._index == count - 1 and self._page < last:
            self._turn(1, 0)
        elif value == 'left' and self._index == 0 and self._page > 0:
            self._turn(-1, layout.PER_PAGE - 1)
        elif self._cells or self._extras:
            self._mark(layout.grid_step(self._index, value, count,
                                        layout.grid_shape(count)[0], len(self._extras)))

    def _turn(self, step, index):
        page = max(0, min(self._pages() - 1, self._page + step))
        if page != self._page:
            self._page, self._index = page, index
            self._show_page()

    # -- Bilder ------------------------------------------------------------------

    def _start_feeds(self):
        if self._big is not None and self._bridge is None:
            self._bridge = self._feeds.pop(self._big[0], None)
        self._stop_feeds(keep_bridge=True)
        if self._big is not None:
            wanted, interval, height = [self._big], BIG_INTERVAL, 1080
        else:
            wanted = self._visible()
            interval = max(SECONDS_PER_PICTURE, len(wanted) / float(PICTURES_PER_SECOND))
            height = 0
            if self._cells:
                height = layout.request_height(
                    1920, self._cells[0].image.width * 100 / 1920.0, 16 / 9.0)
        for name, _ in wanted:
            self._serial += 1
            self._feeds[name] = Feed(
                self._client, name, os.path.join(self._folder, str(self._serial)),
                height, interval, self._settings.boxes)
            self._feeds[name].start()

    def _stop_feeds(self, keep_bridge=False):
        feeds = list(self._feeds.values())
        if self._bridge is not None and not (keep_bridge and self._big):
            feeds.append(self._bridge)
            self._bridge = None
        for feed in feeds:
            feed.stop()
            self._stopped.append(feed)
        self._stopped = [feed for feed in self._stopped if feed.is_alive()]
        self._feeds = {}

    def _show_pictures(self):
        if self._big is not None:
            name, title = self._big
            feed = self._feeds[name]
            if feed.path and feed.path != self._big_shown:
                self._big_shown = feed.path
                self._window.big_picture.setImage(feed.path, False)
                if self._bridge is not None:
                    self._bridge.stop()
                    self._stopped.append(self._bridge)
                    self._bridge = None
            text = _caption(title, feed)
            if text != self._texts.get(None):
                self._texts[None] = text
                self._window.big_title.setLabel(text)
            return
        for (name, title), picture, caption in zip(
                self._visible(), self._window.pictures, self._window.captions):
            feed = self._feeds.get(name)
            if feed is None:
                continue
            if feed.path and feed.path != self._shown.get(name):
                self._shown[name] = feed.path
                picture.setImage(feed.path, False)
            text = _caption(title, feed)
            if text != self._texts.get(name):
                self._texts[name] = text
                caption.setLabel(text)

    # -- Öffnen ------------------------------------------------------------------

    def _open(self):
        if self._index >= len(self._cells):
            if self._index - len(self._cells) >= len(self._extras):
                return
            title, task = self._extras[self._index - len(self._cells)]
            if task == 'events':
                self.wants_events = True
                return
            name = task
        else:
            name, title = self._visible()[self._index]
        if self._settings.live_as_picture:
            self._enter_big(name, title)
            return
        refused = screen.ask(screen.PLAYER).get('refused', 0)
        self._pending = (name, title, time.monotonic() + ANSWER_WITHIN, refused)
        kodi.tell_service('open', {'camera': name})

    def _await_live(self, now):
        """Der Dienst startet das Livebild oder meldet, dass es keines gibt."""
        if self._pending is None:
            return
        name, title, until, refused = self._pending
        if screen.ask(screen.PLAYER).get('refused', 0) != refused or now > until:
            self._pending = None
            self._enter_big(name, title)

    def _enter_big(self, name, title):
        self._big = (name, title)
        self._pending = None
        self._big_shown = ''
        self._texts.pop(None, None)
        window = self._window
        window.big_picture.setImage(
            self._shown.get(name) or '' if name in self._feeds else '', False)
        window.big_hint.setLabel(kodi.text(30644))
        window.show_big(True)
        self._start_feeds()

    def _leave_big(self):
        self._big = None
        if self._page != self._drawn_page:
            self._show_page()
            return
        self._start_feeds()
        self._mark(self._index)
        self._window.show_big(False)


def _caption(title, feed):
    if feed.failures < 2:
        return title
    return '{}  [COLOR {}]{}[/COLOR]'.format(title, COLOR_SOFT[2:], kodi.text(30645))
