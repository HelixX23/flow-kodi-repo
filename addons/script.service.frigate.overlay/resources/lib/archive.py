# -*- coding: utf-8 -*-
"""Vergangene Ereignisse, ihre Bilder und Aufnahmen aus Frigate, ohne Kodi.

Was Frigate zu einem Ereignis hat:
  Standbild   /clips/review/thumb-….webp, Ausschnitt mit dem Erkannten
  Vorschau    …/preview.gif, etwa achtfacher Zeitraffer mit 180 Zeilen
  Aufnahme    …/clip.mp4, volle Qualität

Aufnahmen werden erst geladen und dann abgespielt. Direkt vom Server bricht
Kodi beim Spulen ab, weil Frigate sie ab Version 0.17 in Bruchstücken liefert.
"""
import errno
import os
import re
import shutil
import struct
import threading
import time
from collections import namedtuple
from urllib.parse import quote

from .client import FrigateError
from .tracker import ALERT, DETECTION, parse_segment

PAGE = 40
# So viel zeigt auch Frigate selbst vor und nach einem Ereignis
PADDING = 5
# Lange Ereignisse werden in Teilen geladen, damit der erste schnell beginnt
PART_SECONDS = 180
# Kodi hält alle Bilder einer Vorschau im Speicher, je Sekunde etwa eines
PREVIEW_SECONDS = 100
MIN_FREE_BYTES = 200 * 1024 * 1024
CHUNK = 256 * 1024

Entry = namedtuple('Entry', 'segment thumb seen summary')
Entry.__new__.__defaults__ = (False, None)
# Was eine KI in Frigate geschrieben hat. level: 0 bis 2, None ohne Einschätzung
Summary = namedtuple('Summary', 'title text level concerns')


# -- Liste ---------------------------------------------------------------------

def load(client, cameras=(), severities=(ALERT,), labels=(), before=None, after=None,
         limit=PAGE, new_only=False):
    """Eine Seite Ereignisse, neueste zuerst. Rückgabe: (Einträge, ob mehr folgt)."""
    found, more = {}, False
    for severity in severities:
        items = client.history(
            severity, cameras, labels, before, after, limit, new_only)
        more = more or len(items) >= limit
        for item in items:
            entry = Entry(parse_segment(item), _thumb_path(item.get('thumb_path')),
                          bool(item.get('has_been_reviewed')), parse_summary(item))
            if entry.segment.start is not None:
                found[entry.segment.id] = entry
    entries = sorted(found.values(), key=lambda entry: -entry.segment.start)
    if len(severities) > 1 and more:
        # Reicht eine der Abfragen nicht so weit zurück wie die andere, fehlt
        # dahinter etwas. Bis dorthin ist die Liste vollständig.
        entries = entries[:limit]
    return entries, more


def export_path(item):
    """Adresse der gesicherten Aufnahme im Webserver oder ''."""
    _, found, rest = str(item.get('video_path') or '').partition('/exports/')
    return '/exports/' + quote(rest) if found else ''


def export_entry(item):
    """Eintrag, mit dem sich das Vorschaubild laden lässt."""
    return Entry(parse_segment({'id': 'export-{}'.format(item.get('id')),
                                'camera': item.get('camera') or ''}),
                 _thumb_path(item.get('thumb_path')))


def parse_summary(item):
    """KI-Beschreibung oder None. Es gibt sie erst, wenn das Ereignis vorbei ist."""
    found = (item.get('data') or {}).get('metadata')
    if not isinstance(found, dict):
        return None
    title = str(found.get('title') or '').strip()
    text = str(found.get('scene') or found.get('shortSummary') or '').strip()
    if not (title or text):
        return None
    try:
        level = max(0, min(2, int(found.get('potential_threat_level') or 0)))
    except (TypeError, ValueError):
        level = 0
    concerns = found.get('other_concerns')
    return Summary(title or text, text, level, tuple(
        str(concern) for concern in (concerns if isinstance(concerns, list) else ())))


def severities(alerts_only):
    return (ALERT,) if alerts_only else (ALERT, DETECTION)


def _thumb_path(path):
    """Aus dem Ablageort auf dem Server wird die Adresse im Webserver."""
    _, found, rest = str(path or '').partition('/clips/')
    return '/clips/' + quote(rest) if found else ''


def duration(segment, now):
    """Sekunden, bei laufenden Ereignissen bis jetzt."""
    end = segment.end if segment.end is not None else now
    return max(0.0, end - segment.start)


def parts(segment, now, longest=PART_SECONDS):
    """Zeitabschnitte der Aufnahme. Ein kurzer Rest kommt zum letzten Teil."""
    start = segment.start - PADDING
    end = min(now, segment.end + PADDING) if segment.end is not None else now
    end = max(end, start + 1)
    result = []
    while end - start > longest * 1.25:
        result.append((start, start + longest))
        start += longest
    result.append((start, end))
    return result


def file_name(identifier):
    return re.sub(r'[^A-Za-z0-9._-]', '_', identifier)


# -- Bilder --------------------------------------------------------------------

def _is_picture(data):
    return (data[:3] == b'\xff\xd8\xff' or data[:4] == b'\x89PNG'
            or (data[:4] == b'RIFF' and data[8:12] == b'WEBP'))


def fetch_thumb(client, entry):
    """Standbild als (Endung, Daten) oder None."""
    if entry.thumb:
        try:
            data = _thumb(client, entry.thumb)
            if _is_picture(data):
                return '.webp' if data[:4] == b'RIFF' else '.jpg', data
        except FrigateError as error:
            if error.reason != FrigateError.NOT_FOUND:
                raise
    for identifier in entry.segment.objects[:3]:
        try:
            data = client.picture('/api/events/{}/thumbnail.jpg'.format(
                quote(identifier, safe='')))
            if _is_picture(data):
                return '.jpg', data
        except FrigateError as error:
            if error.reason != FrigateError.NOT_FOUND:
                raise
    return None


def _thumb(client, path):
    try:
        return client.picture(path)
    except FrigateError as error:
        # Ältere Versionen kennen Bilder aus Aufnahmen nur als PNG
        if error.reason != FrigateError.NOT_FOUND or '/snapshot.jpg' not in path:
            raise
        return client.picture(path.replace('/snapshot.jpg', '/snapshot.png'))


def fetch_preview(client, entry, now):
    """Bewegte Vorschau als (Endung, Daten) oder None."""
    segment = entry.segment
    start = segment.start - PADDING
    end = min(now, start + PREVIEW_SECONDS,
              (segment.end if segment.end is not None else now) + PADDING)
    try:
        data = client.picture('/api/{}/start/{:.3f}/end/{:.3f}/preview.gif'.format(
            quote(segment.camera, safe=''), start, max(end, start + 1)))
    except FrigateError as error:
        if error.reason in (FrigateError.NOT_FOUND, FrigateError.BAD_ANSWER):
            return None     # ohne Aufnahme gibt es auch keine Vorschau
        raise
    return ('.gif', data) if data[:4] == b'GIF8' and len(data) > 100 else None


def is_wide(path):
    """Ob eine GIF-Datei Breitbild zeigt."""
    try:
        with open(path, 'rb') as handle:
            width, height = struct.unpack('<6xHH', handle.read(10))
        return width >= 1.6 * height
    except (OSError, struct.error):
        return True


class Pictures:
    """Lädt Bilder im Hintergrund, das zuletzt gewünschte zuerst."""

    def __init__(self, client, folder, fetch, workers=1, log=None, keep=False):
        """keep: feste Dateinamen, vorhandene Bilder werden wiederverwendet."""
        self._client = client
        self._folder = folder
        self._fetch = fetch
        self._keep = keep
        self._log = log or (lambda text: None)
        self._wishes = []
        self._known = {}        # Kennung -> Pfad oder '' für „gibt es nicht“
        self._busy = set()
        self._changed = threading.Condition()
        self._stopping = False
        os.makedirs(folder, exist_ok=True)
        for number in range(workers):
            threading.Thread(target=self._work, daemon=True,
                             name='frigate-picture-{}'.format(number)).start()

    def get(self, entry):
        """Pfad, '' wenn es kein Bild gibt, oder None, solange es noch lädt."""
        return self._known.get(entry.segment.id)

    def want(self, entries, only=False):
        """Wünscht Bilder an. only: Alles, was noch wartet, wird vergessen."""
        with self._changed:
            if only:
                self._wishes = []
            for entry in reversed(entries):
                number = entry.segment.id
                if number in self._known or number in self._busy:
                    continue
                self._wishes = [wish for wish in self._wishes if wish.segment.id != number]
                self._wishes.append(entry)
            self._changed.notify_all()

    def forget(self, entry):
        """Beim nächsten Mal neu laden, etwa weil das Ereignis noch lief."""
        with self._changed:
            self._known.pop(entry.segment.id, None)

    def stop(self):
        with self._changed:
            self._stopping = True
            self._changed.notify_all()

    def _work(self):
        while True:
            with self._changed:
                while not (self._wishes or self._stopping):
                    self._changed.wait()
                if self._stopping:
                    break
                entry = self._wishes.pop()
                self._busy.add(entry.segment.id)
            path = ''
            try:
                path = self._load(entry)
            except (FrigateError, OSError) as error:
                self._log('Bild zu {}: {}'.format(entry.segment.id, error))
            with self._changed:
                self._busy.discard(entry.segment.id)
                self._known[entry.segment.id] = path
        self._client.close()

    def _load(self, entry):
        base = os.path.join(self._folder, file_name(entry.segment.id))
        if self._keep:
            for ending in ('.webp', '.jpg'):
                if os.path.exists(base + ending):
                    return base + ending
        found = self._fetch(self._client, entry)
        if found is None:
            return ''
        if not self._keep:
            # Neuer Name je Ladevorgang, denn Kodi lädt bekannte Namen nicht neu
            base = '{}-{}'.format(base, int(time.time() * 1000) % 100000)
        path = base + found[0]
        with open(path, 'wb') as handle:
            handle.write(found[1])
        return path


# -- Aufnahmen -----------------------------------------------------------------

class Download(threading.Thread):
    """Lädt einen Abschnitt der Aufnahme in eine Datei."""

    MISSING, SPACE, FAILED = 'missing', 'space', 'failed'

    def __init__(self, client, camera, start, end, path):
        super().__init__(name='frigate-download', daemon=True)
        self._client = client
        self._address = '/api/{}/start/{:.3f}/end/{:.3f}/clip.mp4'.format(
            quote(camera, safe=''), start, end)
        self._stopping = threading.Event()
        self.path = path
        self.bytes = 0
        self.done = False
        self.error = None       # MISSING, SPACE, FAILED oder ein FrigateError

    def stop(self):
        self._stopping.set()

    def run(self):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            if shutil.disk_usage(os.path.dirname(self.path)).free < MIN_FREE_BYTES:
                self.error = self.SPACE
                return
            self._receive()
        except FrigateError as error:
            # Je nach Version meldet Frigate fehlende Aufnahmen als 400, 404
            # oder 500
            self.error = (self.MISSING if error.reason in (
                FrigateError.NOT_FOUND, FrigateError.BAD_ANSWER) else error)
        except OSError as error:
            self.error = self.SPACE if error.errno == errno.ENOSPC else self.FAILED
        finally:
            if not self.done:
                remove(self.path)

    def _receive(self):
        head = b''
        with open(self.path, 'wb') as handle:
            for chunk in self._client.stream(self._address, CHUNK):
                if self._stopping.is_set():
                    return
                if len(head) < 12:
                    head += chunk[:12]
                handle.write(chunk)
                self.bytes += len(chunk)
        # Ältere Versionen antworten ohne Aufnahme mit einer leeren Datei
        if head[4:8] != b'ftyp' or self.bytes < 2000:
            self.error = self.MISSING
        elif not self._stopping.is_set():
            self.done = True


def remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def sweep(folder, older_than, now=None):
    """Löscht liegen gebliebene Dateien."""
    now = now or time.time()
    for directory, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(directory, name)
            try:
                if now - os.path.getmtime(path) > older_than:
                    os.remove(path)
            except OSError:
                pass
