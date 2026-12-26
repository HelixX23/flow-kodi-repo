# -*- coding: utf-8 -*-
"""Zeichnet die Kamerakacheln über das laufende Kodi-Fenster.

Warum kein eigenes Dialogfenster: Dialoge aus Python sind in Kodi immer modal
und schlucken alle Tasten der Fernbedienung. Deshalb hängt das Overlay seine
Bilder direkt in das gerade sichtbare Fenster und zieht bei jedem
Fensterwechsel mit um. Film, Menü und Lautstärke bleiben bedienbar.

Alle Zugriffe auf die Oberfläche laufen in einem einzigen Thread. Die Bilder
holt je Kachel ein eigener Thread, damit eine hängende Kamera nichts aufhält.

Beim Beenden fasst der Dienst die Oberfläche nicht mehr an: Während Kodi ein
Addon deaktiviert oder aktualisiert, kann sie gesperrt sein, und beide Seiten
würden aufeinander warten. Stattdessen blenden sich die Elemente über eine
Bedingung selbst aus, und der nächste Start räumt Übriggebliebenes weg.
"""
import os
import shutil
import tempfile
import threading
import time

import xbmc
import xbmcgui
import xbmcvfs

from . import kodi, layout
from .client import FrigateError
from .rules import Look
from .tracker import ALERT

TICK = 0.1
KEEP_FILES = 6
NO_IMAGE_AFTER = 5.0
LARGE_SECONDS = 180
LARGE_FRAMES = 5

HOME = 10000
LEFTOVERS = 'frigate.overlay.controls'
WHILE_ENABLED = 'System.AddonIsEnabled({})'.format(kodi.ADDON_ID)

ALIGN_LEFT_MIDDLE = 4 | 8       # senkrecht mittig, zu lange Texte kürzen
ALIGN_RIGHT_MIDDLE = 1 | 4
ASPECT_STRETCH = 0

COLOR_ALERT = '0xFFE53935'
COLOR_DETECTION = '0xFFFFA000'
COLOR_MANUAL = '0xFF1E88E5'
COLOR_BAR = '0xF2141A20'
COLOR_TEXT = '0xFFFFFFFF'
COLOR_CLOCK = '0xFFB0BEC5'


class _Feed(threading.Thread):
    """Holt fortlaufend das aktuelle Bild einer Kamera."""

    def __init__(self, client, camera, folder, height, interval, boxes):
        super().__init__(name='frigate-feed-' + camera, daemon=True)
        self._client = client
        self._camera = camera
        self._folder = folder
        self._interval = interval
        self._boxes = boxes
        self._stopping = threading.Event()
        self._files = []
        self.height = height
        self.path = ''
        self.aspect = 16 / 9.0

    def run(self):
        os.makedirs(self._folder, exist_ok=True)
        number, last, failures = 0, b'', 0
        while not self._stopping.is_set():
            begun = time.monotonic()
            try:
                data = self._client.latest_jpeg(self._camera, self.height, self._boxes)
                failures = 0
                if data != last:
                    last = data
                    number += 1
                    self._publish(number, data)
            except (FrigateError, OSError) as error:
                failures += 1
                if failures == 1:
                    kodi.log('Kein Bild von {}: {}'.format(self._camera, error),
                             xbmc.LOGWARNING)
            pause = self._interval - (time.monotonic() - begun)
            if failures:
                pause = min(3.0, 0.5 * failures)
            self._stopping.wait(max(0.02, pause))
        self._client.close()
        shutil.rmtree(self._folder, ignore_errors=True)

    def _publish(self, number, data):
        # Jedes Bild bekommt einen neuen Namen, denn Kodi lädt einen bereits
        # bekannten Dateinamen nicht erneut.
        path = os.path.join(self._folder, '{:06d}.jpg'.format(number))
        with open(path, 'wb') as handle:
            handle.write(data)
        size = layout.jpeg_size(data)
        if size:
            self.aspect = size[0] / float(size[1])
        self.path = path
        self._files.append(path)
        while len(self._files) > KEEP_FILES:
            try:
                os.remove(self._files.pop(0))
            except OSError:
                pass

    def stop(self):
        self._stopping.set()


class _Tile:
    def __init__(self, camera, caption, severity, feed, look, maximum, follow):
        now = time.monotonic()
        self.camera = camera
        self.caption = caption
        self.severity = severity
        self.feed = feed
        self.clock = time.strftime('%H:%M')
        self.opened = now
        self.position = look.position
        self.width = look.width
        self.minimum = look.duration
        self.maximum = max(look.duration, maximum)
        self.follow = follow
        self.running = follow
        self.large = False
        self.shown = ''
        self.warned = False

    def renew(self, caption, severity, look, maximum):
        self.position = look.position
        self.width = look.width
        self.minimum = look.duration
        self.maximum = max(look.duration, maximum)
        self.caption = caption
        self.severity = severity
        self.clock = time.strftime('%H:%M')
        self.opened = time.monotonic()

    def expired(self, now):
        age = now - self.opened
        if age < self.minimum:
            return False
        if self.follow and self.running:
            return age >= self.maximum
        return True

    def look(self):
        return (self.camera, self.caption, self.severity, self.clock,
                self.position, self.width, round(self.feed.aspect, 2))


class Overlay:
    def __init__(self, client, settings, abort_requested):
        self._client = client
        self._settings = settings
        self._abort_requested = abort_requested
        self._lock = threading.RLock()
        self._wake = threading.Event()
        self._stopping = False
        self._tiles = []
        self._closed_at = {}
        self._serial = 0
        # Vom Livebild gesetzt: das eigene Livebild nie anhalten
        self.live_running = False
        # Zustand der Oberfläche, nur vom Zeichen-Thread angefasst
        self._window = None
        self._controls = []     # [(Kachel, Bild-ID)]
        self._control_ids = []
        self._signature = None
        self._paused_player = False
        self._folder = _scratch_folder()
        self._thread = threading.Thread(
            target=self._run, name='frigate-overlay', daemon=True)
        self._thread.start()

    # -- Aufrufe von außen ---------------------------------------------------

    def configure(self, client, settings):
        with self._lock:
            changed = client is not self._client
            self._client = client
            self._settings = settings
            self._signature = None
            if changed:
                self._drop(list(self._tiles))
        self._wake.set()

    def show_event(self, segment, caption, look):
        """Blendet ein Frigate-Ereignis ein. False, wenn es unterdrückt wird.

        look: die für diese Kamera gültigen Werte aus rules.py
        """
        with self._lock:
            settings = self._settings
            tile = self._find(segment.camera)
            if tile is None:
                closed = self._closed_at.get(segment.camera)
                if closed and time.monotonic() - closed < settings.cooldown:
                    return False
            if settings.only_video and not xbmc.Player().isPlayingVideo():
                return False
            if tile is not None:
                tile.renew(caption, segment.severity, look, settings.max_duration)
                tile.follow = settings.follow_event
            else:
                tile = self._open(segment.camera, caption, segment.severity,
                                  look, settings.follow_event)
            tile.running = tile.follow and segment.end is None
        self._attention(look)
        self._wake.set()
        return True

    def show_manual(self, camera, caption, look):
        with self._lock:
            tile = self._find(camera)
            if tile is not None:
                self._drop([tile])
            self._open(camera, caption, '', look, False)
        self._wake.set()

    def show_large(self, camera, caption):
        """Eine Kamera groß in der Mitte, ein laufendes Video wartet so lange."""
        look = Look(position=layout.CENTER, width=88, duration=LARGE_SECONDS,
                    sound=False, pause=True, min_seconds=0, ignores_quiet=True)
        with self._lock:
            self._drop(list(self._tiles))
            tile = self._open(camera, caption, '', look, False, LARGE_FRAMES)
            tile.large = True
        self._attention(look)
        self._wake.set()

    def is_large(self):
        with self._lock:
            return any(tile.large for tile in self._tiles)

    def sync(self, running, caption_for):
        """Gleicht offene Kacheln mit den laufenden Ereignissen ab."""
        with self._lock:
            for tile in self._tiles:
                if not tile.severity:
                    continue
                segment = running.get(tile.camera)
                tile.running = tile.follow and segment is not None
                if segment is not None:
                    tile.caption = caption_for(segment)
                    tile.severity = segment.severity
        self._wake.set()

    def hide(self):
        with self._lock:
            self._drop(list(self._tiles))
        self._wake.set()

    def top_camera(self):
        """Kamera der obersten Kachel oder None."""
        with self._lock:
            return self._tiles[0].camera if self._tiles else None

    def release_player(self):
        """Gibt ein vom Overlay angehaltenes Video aus der Hand.

        Rückgabe: ob es angehalten war. Das Livebild übernimmt es dann.
        """
        with self._lock:
            paused, self._paused_player = self._paused_player, False
            return paused

    def stop(self):
        self._stopping = True
        with self._lock:
            tiles = list(self._tiles)
            self._drop(tiles)
        self._wake.set()
        for thread in [self._thread] + [tile.feed for tile in tiles]:
            thread.join(1)
        shutil.rmtree(self._folder, ignore_errors=True)

    # -- Kacheln (immer unter self._lock) --------------------------------------

    def _find(self, camera):
        for tile in self._tiles:
            if tile.camera == camera:
                return tile
        return None

    def _open(self, camera, caption, severity, look, follow, frames=0):
        settings = self._settings
        self._serial += 1
        feed = _Feed(
            self._client, camera,
            os.path.join(self._folder, str(self._serial)),
            layout.request_height(1920, look.width, 16 / 9.0),
            1.0 / (frames or settings.frames_per_second), settings.boxes)
        tile = _Tile(camera, caption, severity, feed, look,
                     settings.max_duration, follow)
        self._tiles.insert(0, tile)
        self._drop(self._tiles[settings.max_tiles:])
        feed.start()
        return tile

    def _drop(self, tiles):
        for tile in tiles:
            tile.feed.stop()
            self._closed_at[tile.camera] = time.monotonic()
            self._tiles.remove(tile)

    def _attention(self, look):
        settings = self._settings
        if settings.wake_screen and xbmc.getCondVisibility('System.ScreenSaverActive'):
            kodi.rpc('Input.ExecuteAction', {'action': 'noop'})
        if look.sound:
            xbmc.playSFX(kodi.media('chime.wav'))
        if (look.pause and not self._paused_player and not self.live_running
                and xbmc.getCondVisibility('Player.Playing + Player.HasVideo')):
            xbmc.Player().pause()
            self._paused_player = True

    # -- Zeichnen (nur im eigenen Thread) --------------------------------------

    def _run(self):
        self._remove_leftovers()
        while not (self._stopping or self._abort_requested()):
            try:
                busy = self._tick()
            except Exception as error:  # pylint: disable=broad-except
                # Ein Fehler beim Zeichnen darf den Dienst nie beenden.
                kodi.log('Overlay-Fehler: {!r}'.format(error), xbmc.LOGERROR)
                self._signature = None
                busy = True
            self._wake.wait(TICK if busy else None)
            self._wake.clear()

    def _remove_leftovers(self):
        home = xbmcgui.Window(HOME)
        try:
            window_id, _, numbers = home.getProperty(LEFTOVERS).partition(':')
            home.clearProperty(LEFTOVERS)
            if numbers:
                self._window = int(window_id)
                self._control_ids = [int(number) for number in numbers.split(',')]
                self._detach()
        except (RuntimeError, ValueError):
            pass

    def _tick(self):
        now = time.monotonic()
        with self._lock:
            self._drop([tile for tile in self._tiles if tile.expired(now)])
            tiles = list(self._tiles)
            settings = self._settings
        if not tiles:
            self._detach()
            self._resume_player()
            return False

        ready = [tile for tile in tiles if tile.feed.path]
        for tile in tiles:
            if not tile.feed.path and not tile.warned and now - tile.opened > NO_IMAGE_AFTER:
                tile.warned = True
                kodi.notify(tile.caption, kodi.text(30422))

        window_id = xbmcgui.getCurrentWindowId()
        if not ready or xbmc.getCondVisibility('System.ScreenSaverActive'):
            self._detach()
            return True

        signature = (window_id, settings.caption, tuple(tile.look() for tile in ready))
        if signature != self._signature or not self._still_attached():
            self._detach()
            self._attach(window_id, ready, settings)
            self._signature = signature
        else:
            self._refresh()
        return True

    def _attach(self, window_id, tiles, settings):
        window = xbmcgui.Window(window_id)
        width, height = window.getWidth(), window.getHeight()
        # Kacheln in der Mitte zuletzt, sie liegen über den anderen
        tiles = sorted(tiles, key=lambda tile: tile.position == layout.CENTER)
        boxes = layout.arrange(
            width, height,
            [layout.Wish(tile.feed.aspect, tile.position, tile.width) for tile in tiles],
            settings.caption)
        controls, images = [], []
        white = kodi.media('white.png')
        for tile, box in zip(tiles, boxes):
            # Bildschirmhöhe zählt in echten Pixeln, nicht in Skin-Einheiten
            tile.feed.height = layout.request_height(
                1920, box.image.width * 100.0 / width, tile.feed.aspect)
            color = {ALERT: COLOR_ALERT, '': COLOR_MANUAL}.get(
                tile.severity, COLOR_DETECTION)
            tile.shown = tile.feed.path
            controls.append(_image(box.frame, white, color))
            if box.caption:
                bar = layout.Box(box.image.x, box.image.y + box.image.height,
                                 box.image.width, box.caption.height)
                controls.append(_image(bar, white, COLOR_BAR))
            # Leerer Hintergrund, falls ein Bild einmal nicht lesbar ist
            controls.append(_image(box.image, white, COLOR_BAR))
            picture = xbmcgui.ControlImage(*box.image, filename='',
                                           aspectRatio=ASPECT_STRETCH)
            picture.setImage(tile.shown, False)
            controls.append(picture)
            images.append((tile, picture))
            if box.caption:
                controls.append(xbmcgui.ControlLabel(
                    *box.caption, label=tile.caption, font='font13',
                    textColor=COLOR_TEXT, alignment=ALIGN_LEFT_MIDDLE))
            if box.clock:
                controls.append(xbmcgui.ControlLabel(
                    *box.clock, label=tile.clock, font='font13',
                    textColor=COLOR_CLOCK, alignment=ALIGN_RIGHT_MIDDLE))
        window.addControls(controls)
        for control in controls:
            control.setVisibleCondition(WHILE_ENABLED)
        self._window = window_id
        self._control_ids = [control.getId() for control in controls]
        xbmcgui.Window(HOME).setProperty(LEFTOVERS, '{}:{}'.format(
            window_id, ','.join(map(str, self._control_ids))))
        self._controls = [(tile, picture.getId()) for tile, picture in images]

    def _still_attached(self):
        """Kodi wirft beim Schließen eines Fensters alle Elemente weg."""
        if not self._control_ids:
            return False
        try:
            xbmcgui.Window(self._window).getControl(self._control_ids[-1])
        except RuntimeError:
            return False
        return True

    def _refresh(self):
        # Elemente werden jedes Mal frisch über ihre Nummer geholt. Ein
        # gemerktes Objekt würde nach einem Fensterwechsel auf freigegebenen
        # Speicher zeigen und Kodi abstürzen lassen.
        window = None
        for tile, control_id in self._controls:
            path = tile.feed.path
            if path == tile.shown:
                continue
            if window is None:
                window = xbmcgui.Window(self._window)
            try:
                window.getControl(control_id).setImage(path, False)
            except RuntimeError:
                self._signature = None
                return
            tile.shown = path

    def _detach(self):
        if self._control_ids:
            try:
                window = xbmcgui.Window(self._window)
                # Gebündelt, denn Kodi wartet sonst je Element ein Bild lang
                window.removeControls(
                    [window.getControl(control_id) for control_id in self._control_ids])
            except RuntimeError:
                pass  # Fenster ist geschlossen, Kodi hat selbst aufgeräumt
            xbmcgui.Window(HOME).clearProperty(LEFTOVERS)
        self._window = None
        self._controls = []
        self._control_ids = []
        self._signature = None

    def _resume_player(self):
        if self._paused_player:
            self._paused_player = False
            if xbmc.getCondVisibility('Player.Paused'):
                xbmc.Player().pause()


def _image(box, filename, color):
    return xbmcgui.ControlImage(*box, filename=filename,
                                aspectRatio=ASPECT_STRETCH, colorDiffuse=color)


def _scratch_folder():
    """Ordner für die Einzelbilder, möglichst im Arbeitsspeicher.

    Mehrere Bilder pro Sekunde sollen keine SD-Karte abnutzen.
    """
    for base in ('/dev/shm', xbmcvfs.translatePath('special://temp/')):
        if os.path.isdir(base) and os.access(base, os.W_OK):
            try:
                return tempfile.mkdtemp(prefix='frigate-overlay-', dir=base)
            except OSError:
                continue
    return tempfile.mkdtemp(prefix='frigate-overlay-')
