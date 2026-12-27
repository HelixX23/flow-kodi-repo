# -*- coding: utf-8 -*-
"""Laufende Einzelbilder einer Kamera für Kacheln und Übersicht."""
import os
import shutil
import tempfile
import threading
import time

import xbmc
import xbmcvfs

from . import kodi, layout
from .client import FrigateError

KEEP_FILES = 6


class Feed(threading.Thread):
    """Holt fortlaufend das aktuelle Bild einer Kamera."""

    def __init__(self, client, camera, folder, height, interval, boxes):
        super().__init__(name='frigate-feed-' + camera, daemon=True)
        self._client = client
        self._camera = camera
        self._folder = folder
        self.interval = interval
        self._boxes = boxes
        self._stopping = threading.Event()
        self._files = []
        self.height = height
        self.path = ''
        self.failures = 0       # vergebliche Versuche in Folge
        self.aspect = 16 / 9.0

    def run(self):
        os.makedirs(self._folder, exist_ok=True)
        number, last = 0, b''
        while not self._stopping.is_set():
            begun = time.monotonic()
            try:
                data = self._client.latest_jpeg(self._camera, self.height, self._boxes)
                self.failures = 0
                if data != last:
                    last = data
                    number += 1
                    self._publish(number, data)
            except (FrigateError, OSError) as error:
                self.failures += 1
                if self.failures == 1:
                    kodi.log('Kein Bild von {}: {}'.format(self._camera, error),
                             xbmc.LOGWARNING)
            pause = self.interval - (time.monotonic() - begun)
            if self.failures:
                pause = min(3.0, 0.5 * self.failures)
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


def scratch_folder():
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
