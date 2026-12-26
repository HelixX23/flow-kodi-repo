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
import json
import os
import shutil
import tempfile
import threading
import time
from collections import deque

import xbmc
import xbmcgui
import xbmcvfs

from . import keymaps, kodi, layout, ptz
from .client import FrigateError
from .rules import Look
from .tilekeys import TileKeys
from .tracker import ALERT

TICK = 0.1
KEEP_FILES = 6
NO_IMAGE_AFTER = 5.0
LARGE_SECONDS = 180
LARGE_FRAMES = 5

# So lange behalten die Tasten nach dem Erscheinen ihre normale Bedeutung.
# Wer genau in dem Moment OK drückt, meint noch nicht die Kachel.
GRACE_SECONDS = 1.0
HINT_SECONDS = 5.0

# Die Steuerleiste liegt als eigenes Fenster über dem Film und fängt alle
# Mausklicks ab. Solange sie offen ist, wohnt die Kachel deshalb dort.
VIDEO_OSD = 12901
FILM_WINDOWS = (12005, 12006)

HOME = 10000
LEFTOVERS = 'frigate.overlay.controls'
WHILE_ENABLED = 'System.AddonIsEnabled({})'.format(kodi.ADDON_ID)
HINT = 'frigate.overlay.hint'
WHILE_HINT = '!String.IsEmpty(Window(home).Property({}))'.format(HINT)

ALIGN_LEFT_MIDDLE = 4 | 8       # senkrecht mittig, zu lange Texte kürzen
ALIGN_RIGHT_MIDDLE = 1 | 4
ALIGN_CENTER = 2 | 4
ASPECT_STRETCH = 0

COLOR_ALERT = '0xFFE53935'
COLOR_DETECTION = '0xFFFFA000'
COLOR_MANUAL = '0xFF1E88E5'
COLOR_BAR = '0xF2141A20'
COLOR_TEXT = '0xFFFFFFFF'
COLOR_CLOCK = '0xFFB0BEC5'
COLOR_HINT = '0xD91E3A52'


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
        # Mausklicks auf Kacheln: ('open' oder 'close', Kamera)
        self.clicks = deque(maxlen=10)
        # Zustand der Oberfläche, nur vom Zeichen-Thread angefasst
        self._keys = TileKeys()
        self._buttons = []      # [(Kachel, ID zum Öffnen, ID zum Schließen)]
        self._areas = []        # [(Kamera, Kachel, Kreuz)] in Anteilen des Schirms
        self._told = ''
        self._focus_before = None
        self._shown_since = None
        self._hint_until = 0
        self._hint_shown = False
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

    def close_tile(self, camera):
        with self._lock:
            tile = self._find(camera)
            if tile is not None:
                self._drop([tile])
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
        self._keys.apply(None)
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
        self._keys.clean_up()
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
        home.clearProperty(ptz.TILES)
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
            self._release_input()
            self._resume_player()
            return False

        ready = [tile for tile in tiles if tile.feed.path]
        for tile in tiles:
            if not tile.feed.path and not tile.warned and now - tile.opened > NO_IMAGE_AFTER:
                tile.warned = True
                kodi.notify(tile.caption, kodi.text(30422))

        window_id = xbmcgui.getCurrentWindowId()
        if settings.interactive and xbmcgui.getCurrentWindowDialogId() == VIDEO_OSD:
            window_id = VIDEO_OSD
        if not ready or xbmc.getCondVisibility('System.ScreenSaverActive'):
            self._detach()
            self._release_input()
            return True

        signature = (window_id, settings.look(), tuple(tile.look() for tile in ready))
        if signature != self._signature or not self._still_attached():
            self._detach()
            self._attach(window_id, ready, settings)
            self._signature = signature
        else:
            self._refresh()
        if settings.interactive:
            self._offer_input(now, any(tile.large for tile in ready), settings)
        else:
            self._release_input()
        return True

    # -- Bedienung (nur im eigenen Thread) -------------------------------------

    def _offer_input(self, now, large, settings):
        if self._shown_since is None:
            self._shown_since = now
        if large:
            self._keys.apply(keymaps.LARGE)
        elif now - self._shown_since >= GRACE_SECONDS:
            if not self._hint_until and settings.hint:
                self._hint_until = now + HINT_SECONDS
            self._keys.apply(keymaps.TILE)
        self._show_hint(now < self._hint_until)
        self._tell_remote(json.dumps({
            'areas': self._areas,
            'keys': large or now - self._shown_since >= GRACE_SECONDS}))

        for tile, open_id, close_id in self._buttons:
            # Ein Klick setzt immer auch den Fokus. Diese Abfrage ist billig
            # und erspart es, die Schalter ständig einzeln auszulesen.
            if not xbmc.getCondVisibility(
                    'Control.HasFocus({}) | Control.HasFocus({})'.format(open_id, close_id)):
                continue
            window = xbmcgui.Window(self._window)
            try:
                for control_id, wish in ((close_id, 'close'), (open_id, 'open')):
                    control = window.getControl(control_id)
                    if control.isSelected():
                        control.setSelected(False)
                        self.clicks.append((wish, tile.camera))
                        break
            except RuntimeError:
                return

    def _release_input(self):
        self._shown_since = None
        self._hint_until = 0
        self._show_hint(False)
        self._keys.apply(None)
        self._tell_remote('')

    def _tell_remote(self, text):
        """Sagt der Kamerasteuerung (ptz.py), wo Kacheln sind.

        Ihr Fenster liegt über den Kacheln und bekommt deren Tasten und Klicks.
        """
        if text != self._told:
            self._told = text
            home = xbmcgui.Window(HOME)
            if text:
                home.setProperty(ptz.TILES, text)
            else:
                home.clearProperty(ptz.TILES)

    def _show_hint(self, visible):
        if visible != self._hint_shown:
            self._hint_shown = visible
            home = xbmcgui.Window(HOME)
            if visible:
                home.setProperty(HINT, '1')
            else:
                home.clearProperty(HINT)

    def _attach(self, window_id, tiles, settings):
        window = xbmcgui.Window(window_id)
        width, height = window.getWidth(), window.getHeight()
        # Kacheln in der Mitte zuletzt, sie liegen über den anderen
        tiles = sorted(tiles, key=lambda tile: tile.position == layout.CENTER)
        boxes = layout.arrange(
            width, height,
            [layout.Wish(tile.feed.aspect, tile.position, tile.width) for tile in tiles],
            settings.caption)
        controls, images, buttons, conditions = [], [], [], []
        if settings.interactive:
            self._remember_focus(window)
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
            if settings.interactive:
                extra = self._input_controls(box, tile, height / 1080.0, window_id, settings)
                controls += extra['all']
                conditions += extra['conditions']
                buttons.append((tile, extra['open'], extra['close'], extra['cross']))
        window.addControls(controls)
        for control in controls:
            control.setVisibleCondition(WHILE_ENABLED)
        for control, condition in conditions:
            control.setVisibleCondition('{} + {}'.format(WHILE_ENABLED, condition))
        self._areas = [
            (tile.camera, _share(box.frame, width, height),
             _share(_corner(box, height / 1080.0), width, height))
            for tile, box in zip(tiles, boxes)]
        self._buttons = []
        for tile, opener, closer, cross in buttons:
            self._buttons.append((tile, opener.getId(), closer.getId()))
            # Das Kreuz erscheint erst, wenn die Maus über der Kachel ist
            cross.setVisibleCondition(
                '{} + [Control.HasFocus({}) | Control.HasFocus({}) | '
                '!String.IsEmpty(Window(home).Property({}))]'.format(
                    WHILE_ENABLED, opener.getId(), closer.getId(), ptz.HOVER))
            self._lead_back(window, opener, closer)
        self._window = window_id
        self._control_ids = [control.getId() for control in controls]
        xbmcgui.Window(HOME).setProperty(LEFTOVERS, '{}:{}'.format(
            window_id, ','.join(map(str, self._control_ids))))
        self._controls = [(tile, picture.getId()) for tile, picture in images]

    @staticmethod
    def _input_controls(box, tile, unit, window_id, settings):
        """Unsichtbare Schaltflächen für die Maus, Kreuz und Hinweistext."""
        corner = _corner(box, unit)
        controls, conditions = [], []
        # In der Steuerleiste bedient OK deren Knöpfe, dort wäre er falsch
        if (settings.hint and not tile.large and window_id != VIDEO_OSD
                and box.image.width >= 420 * unit):
            in_film = window_id in FILM_WINDOWS
            bar = round(44 * unit)
            strip = layout.Box(box.image.x, box.image.y + box.image.height - bar,
                               box.image.width, bar)
            hint = [_image(strip, kodi.media('white.png'), COLOR_HINT),
                    xbmcgui.ControlLabel(
                        *strip, label=kodi.text(30460 if in_film else 30461),
                        font='font12', textColor=COLOR_TEXT, alignment=ALIGN_CENTER)]
            controls += hint
            conditions += [(control, WHILE_HINT) for control in hint]
        opener = _button(box.frame)
        cross = xbmcgui.ControlImage(*corner, filename=kodi.media('close.png'))
        closer = _button(corner)
        controls += [opener, cross, closer]
        return {'all': controls, 'conditions': conditions,
                'open': opener, 'close': closer, 'cross': cross}

    def _remember_focus(self, window):
        """Merkt sich, wo der Fokus im Menü stand, bevor die Maus kam."""
        self._focus_before = None
        try:
            self._focus_before = window.getFocusId()
        except (RuntimeError, SystemError):
            pass  # nichts hat den Fokus, etwa im Vollbild

    def _lead_back(self, window, *buttons):
        """Pfeiltasten führen von der Kachel zurück ins Menü."""
        if not self._focus_before:
            return
        try:
            target = window.getControl(self._focus_before)
            for button in buttons:
                button.setNavigation(target, target, target, target)
        except (RuntimeError, TypeError):
            pass  # Element, das Kodi an Python nicht herausgibt

    def _still_attached(self):
        """Kodi wirft beim Schließen eines Fensters alle Elemente weg."""
        if not self._control_ids:
            return False
        try:
            # Kodi gibt ein Element zusammen mit seinem Fensterobjekt frei,
            # deshalb bleibt das Fenster in einer Variablen.
            window = xbmcgui.Window(self._window)
            window.getControl(self._control_ids[-1])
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
                self._give_focus_back(window)
                # Gebündelt, denn Kodi wartet sonst je Element ein Bild lang
                window.removeControls(
                    [window.getControl(control_id) for control_id in self._control_ids])
            except RuntimeError:
                pass  # Fenster ist geschlossen, Kodi hat selbst aufgeräumt
            xbmcgui.Window(HOME).clearProperty(LEFTOVERS)
        self._window = None
        self._controls = []
        self._control_ids = []
        self._buttons = []
        self._signature = None

    def _give_focus_back(self, window):
        if not self._focus_before or not self._buttons:
            return
        try:
            if window.getFocusId() in self._control_ids:
                window.setFocusId(self._focus_before)
        except (RuntimeError, SystemError):
            pass

    def _resume_player(self):
        if self._paused_player:
            self._paused_player = False
            if xbmc.getCondVisibility('Player.Paused'):
                xbmc.Player().pause()


def _image(box, filename, color):
    return xbmcgui.ControlImage(*box, filename=filename,
                                aspectRatio=ASPECT_STRETCH, colorDiffuse=color)


def _corner(box, unit):
    """Platz für das Kreuz oben rechts im Bild."""
    size = min(round(56 * unit), box.image.height // 2, box.image.width // 3)
    pad = round(8 * unit)
    return layout.Box(box.image.x + box.image.width - size - pad,
                      box.image.y + pad, size, size)


def _share(box, width, height):
    """Dieselbe Fläche als Anteil des Bildschirms."""
    return (box.x / float(width), box.y / float(height),
            box.width / float(width), box.height / float(height))


def _button(box):
    """Unsichtbarer Umschalter.

    Fremde Fenster melden Klicks nicht an Python. Ein Umschalter merkt sich
    den Klick aber selbst, und das lässt sich abfragen.
    """
    return xbmcgui.ControlRadioButton(
        *box, label='', focusTexture='', noFocusTexture='',
        focusOnTexture='', noFocusOnTexture='', focusOffTexture='', noFocusOffTexture='')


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
