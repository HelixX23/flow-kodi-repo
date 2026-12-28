# -*- coding: utf-8 -*-
"""Lädt die Fotos im Hintergrund, immer eines im Voraus."""
import os
import shutil
import threading
import time
from collections import deque, namedtuple

import xbmcvfs

from . import kodi, thumbhash
from .client import ImmichError, picture_suffix
from .deck import Deck

LIST_EVERY = 15 * 60        # so oft wird nach Änderungen im Album gesehen
RETRY_AFTER = 30
RECENT = 12                 # Fotos, die beim Ausfall des Servers weiterlaufen
FOLDER = 'special://temp/immich-photos/'

# landscape: Querformat, backdrop: unscharfer Hintergrund oder ''
Slide = namedtuple('Slide', 'photo file backdrop landscape')


class Loader(threading.Thread):
    def __init__(self, settings, last_id=''):
        super().__init__(name='immich-photos')
        self.daemon = True
        self.problem = None         # Textnummer, solange es kein Foto gibt
        self._settings = settings
        self._client = settings.client()
        self._deck = Deck(settings.order, last_id)
        self._folder = xbmcvfs.translatePath(FOLDER)
        self._stopping = threading.Event()
        self._wanted = threading.Event()
        self._slide = None
        self._recent = deque()
        self._counter = 0
        self._list_due = 0

    # -- Aufrufe aus dem Hauptthread -----------------------------------------

    def take(self):
        """Das nächste Foto oder None, wenn noch keines fertig ist."""
        slide, self._slide = self._slide, None
        if slide is not None:
            self._wanted.set()
        return slide

    def stop(self):
        self._stopping.set()
        self._wanted.set()
        self._client.abort()

    def clean_up(self):
        shutil.rmtree(self._folder, ignore_errors=True)

    # -- Hintergrund ---------------------------------------------------------

    def run(self):
        self.clean_up()
        try:
            os.makedirs(self._folder, exist_ok=True)
            while not self._stopping.is_set():
                self._wanted.clear()
                slide = self._load_next()
                if self._stopping.is_set():
                    break
                if slide is None:
                    self._stopping.wait(RETRY_AFTER)
                    continue
                self._slide = slide
                self._wanted.wait()
        except Exception as error:  # pylint: disable=broad-except
            # Ein Fehler hier darf nie ein schwarzes Bild ohne Erklärung hinterlassen
            kodi.log('Unerwarteter Fehler: {!r}'.format(error))
            self.problem = 30437

    def _load_next(self):
        try:
            if time.monotonic() >= self._list_due:
                self._read_albums()
            # Einzelne Fotos können fehlen, etwa weil sie eben gelöscht wurden
            for _ in range(min(10, len(self._deck))):
                photo = self._deck.next()
                try:
                    slide = self._store(photo, self._client.picture(photo.id))
                    self.problem = None
                    return slide
                except ImmichError as error:
                    if error.reason != ImmichError.NOT_FOUND:
                        raise
                    kodi.log('Foto übersprungen: {}'.format(error))
            self.problem = 30437 if len(self._deck) else 30438
        except ImmichError as error:
            if self._stopping.is_set():
                return None
            kodi.log('Immich: {}'.format(error))
            self.problem = kodi.ERROR_TEXTS.get(error.reason, 30437)
        return self._repeat()

    def _read_albums(self):
        found, missing = {}, None
        for album_id in self._settings.album_ids:
            try:
                found.update((photo.id, photo) for photo in self._client.photos(album_id))
            except ImmichError as error:
                if error.reason != ImmichError.NOT_FOUND:
                    raise
                missing = error     # gelöscht, die übrigen Alben gelten weiter
        if missing and not found:
            raise missing
        self._deck.update(found.values())
        self._list_due = time.monotonic() + LIST_EVERY
        kodi.log('{} Fotos in der Auswahl'.format(len(self._deck)))
        if not found:
            # Aus einem geleerten Album darf nichts weiterlaufen
            self._recent.clear()
            self._list_due = 0

    def _store(self, photo, data):
        self._counter += 1
        base = os.path.join(self._folder, str(self._counter))
        backdrop = ''
        ratio = thumbhash.ratio(photo.thumbhash)
        try:
            picture = thumbhash.to_png(photo.thumbhash)
            with open(base + '.png', 'wb') as target:
                target.write(picture)
            backdrop = base + '.png'
        except ValueError:
            pass        # dann bleibt der Rand schwarz
        # Kodi richtet sich nach der Endung, und Immich kann auch WebP liefern
        file = base + '-foto' + picture_suffix(data)
        with open(file, 'wb') as target:
            target.write(data)
        slide = Slide(photo, file, backdrop, ratio > 1.2)
        self._recent.append(slide)
        while len(self._recent) > RECENT:
            old = self._recent.popleft()
            for path in (old.file, old.backdrop):
                if path:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
        return slide

    def _repeat(self):
        """Ohne Server laufen die letzten Fotos im Kreis, damit nichts einbrennt."""
        if len(self._recent) < 2:
            return None
        self._recent.rotate(-1)
        return self._recent[-1]
