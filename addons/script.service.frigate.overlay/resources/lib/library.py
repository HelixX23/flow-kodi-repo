# -*- coding: utf-8 -*-
"""Startseite unter „Video-Add-ons“: Livebilder, Ereignisse und Aufnahmen."""
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from urllib.parse import parse_qsl, urlencode

import xbmc
import xbmcgui
import xbmcplugin
import xbmcvfs

from . import archive, dates, events, kodi, overview
from .client import BIRDSEYE, FrigateError, birdseye_shared, camera_names, pretty
from .tracker import ALERT

MANY = 3000
# In einem Stück geladen, deshalb höchstens so viel
LONGEST = 900
THUMB_SECONDS = 12
# Bilder aus diesem Ordner zeigt Kodi unmittelbar an. Andere merkt es sich einen
# Tag lang, die Livebilder wären dann veraltet.
LIVE_FOLDER = 'special://temp/frigate-overlay/livebilder/'


def main(arguments):
    base, handle = arguments[0], int(arguments[1])
    query = dict(parse_qsl(arguments[2][1:], keep_blank_values=True))
    settings = kodi.Settings()
    view = _View(base, handle, settings)
    # Die Startseite braucht keine Verbindung, damit die Einstellungen immer
    # erreichbar sind.
    if not query:
        view.start()
        return
    if 'settings' in query:
        view.leave()
        kodi.open_settings()
        return
    if not settings.url:
        _fail(handle, kodi.text(30421 if not settings.url_valid else 30420))
        return
    try:
        if 'play' in query:
            view.play(query)
        elif 'day' in query:
            view.events(query.get('camera', ''), date.fromisoformat(query['day']))
        elif 'camera' in query:
            view.days(query['camera'])
        elif 'list' in query:
            view.leave()
            events.show()
        elif 'overview' in query:
            view.leave()
            overview.show()
        elif 'open' in query:
            view.leave()
            kodi.tell_service('open', {'camera': query['open']})
        elif 'live' in query:
            view.live()
        else:
            view.cameras()
    except FrigateError as error:
        kodi.log('Video-Add-ons: {}'.format(error))
        _fail(handle, kodi.error_text(error), 'play' in query)


def _fail(handle, message, playing=False):
    xbmcgui.Dialog().ok(kodi.addon().getAddonInfo('name'), message)
    if playing:
        xbmcplugin.setResolvedUrl(handle, False, xbmcgui.ListItem())
    else:
        xbmcplugin.endOfDirectory(handle, succeeded=False)


class _View:
    def __init__(self, base, handle, settings):
        self._base = base
        self._handle = handle
        self._settings = settings
        self._client = settings.client(timeout=10) if settings.url else None

    def _address(self, **query):
        return '{}?{}'.format(self._base, urlencode(query))

    def _load(self, camera, **query):
        return archive.load(
            self._client, cameras=(camera,) if camera else (),
            severities=archive.severities(self._settings.events_alerts_only), **query)

    def _finish(self, content=''):
        if content:
            xbmcplugin.setContent(self._handle, content)
        xbmcplugin.addSortMethod(self._handle, xbmcplugin.SORT_METHOD_UNSORTED)
        # Nichts zwischenspeichern, es kommen laufend Ereignisse dazu
        xbmcplugin.endOfDirectory(self._handle, cacheToDisc=False)

    def _folder(self, title, note='', folder=True, icon='', **query):
        item = xbmcgui.ListItem(title, note)
        icon = icon or kodi.addon().getAddonInfo('icon')
        item.setArt({'icon': icon, 'thumb': icon})
        xbmcplugin.addDirectoryItem(self._handle, self._address(**query), item, folder)

    def leave(self):
        """Der Eintrag öffnet etwas anderes als einen Ordner."""
        xbmcplugin.endOfDirectory(self._handle, succeeded=False)

    # -- Ebenen ------------------------------------------------------------------

    def start(self):
        self._folder(kodi.text(30640), folder=False, overview='1')
        self._folder(kodi.text(30650), live='1')
        self._folder(kodi.text(30633), folder=False, list='1')
        self._folder(kodi.text(30651), browse='1')
        self._folder(kodi.text(30404), folder=False, icon='DefaultAddonProgram.png',
                     settings='1')
        self._finish()

    def live(self):
        config = self._client.config()
        names = camera_names(config)
        if birdseye_shared(config):
            names[BIRDSEYE] = kodi.text(30643)
        if not names:
            kodi.notify(kodi.addon().getAddonInfo('name'), kodi.text(30424))
        pictures = self._live_pictures(names)
        for name, title in names.items():
            self._folder(title, folder=False, icon=pictures[name], open=name)
        self._finish()

    def _live_pictures(self, cameras):
        """Lädt von jeder Kamera das aktuelle Bild. Rückgabe: {Kamera: Pfad oder ''}"""
        folder = xbmcvfs.translatePath(LIVE_FOLDER)
        os.makedirs(folder, exist_ok=True)
        archive.sweep(folder, 60)
        stamp = int(time.time() * 1000)
        client = self._settings.client()

        def fetch(job):
            number, camera = job
            # Kameranamen taugen nicht immer als Dateiname
            name = '{}-{}.jpg'.format(stamp, number)
            try:
                data = client.latest_jpeg(camera)
                with open(os.path.join(folder, name), 'wb') as handle:
                    handle.write(data)
            except (FrigateError, OSError) as error:
                kodi.log('Bild von {}: {}'.format(camera, error))
                return ''
            finally:
                client.close()
            return LIVE_FOLDER + name

        with ThreadPoolExecutor(max_workers=6) as pool:
            return dict(zip(cameras, pool.map(fetch, enumerate(cameras))))

    def cameras(self):
        names = camera_names(self._client.config())
        self._folder(kodi.text(30630), camera='')
        for name, title in names.items():
            self._folder(title, camera=name)
        self._finish()

    def days(self, camera):
        found, _ = self._load(camera, limit=MANY)
        counts = Counter(dates.day_of(entry.segment.start) for entry in found)
        for day in sorted(counts, reverse=True):
            count = counts[day]
            note = kodi.text(30632) if count == 1 else kodi.text(30631).format(count)
            self._folder('{}  ({})'.format(dates.day_name(day), note),
                         camera=camera, day=day.isoformat())
        if not counts:
            kodi.notify(kodi.addon().getAddonInfo('name'), kodi.text(30605))
        self._finish()

    def events(self, camera, day):
        begin, end = dates.bounds(day)
        found, _ = self._load(camera, after=begin - 86400, before=end + 3600, limit=MANY)
        found = [entry for entry in found if begin <= entry.segment.start < end]
        names = {} if camera else camera_names(self._client.config())
        pictures = self._pictures(found)
        now = time.time()
        for entry in found:
            segment = entry.segment
            clock = time.strftime('%H:%M', time.localtime(segment.start))
            title = '  ·  '.join(part for part in (
                clock, '' if camera else names.get(segment.camera) or pretty(segment.camera),
                events.describe(segment)) if part)
            item = xbmcgui.ListItem(title)
            path = pictures.get(entry)
            if path:
                item.setArt({'icon': path, 'thumb': path, 'poster': path})
            _describe(item, title, archive.duration(segment, now), segment, day)
            item.setProperty('IsPlayable', 'true')
            xbmcplugin.addDirectoryItem(self._handle, self._address(
                play=segment.id, camera=segment.camera, start=segment.start,
                end='' if segment.end is None else segment.end, title=title), item, False)
        pictures.stop()
        self._finish('videos')

    def _pictures(self, entries):
        """Lädt die Standbilder vorab, denn Kodi kennt die Anmeldung nicht."""
        folder = os.path.join(kodi.recordings_folder(), 'stoebern')
        pictures = archive.Pictures(self._client, folder, archive.fetch_thumb,
                                    workers=6, log=kodi.log, keep=True)
        pictures.want(entries)
        monitor, until = xbmc.Monitor(), time.monotonic() + THUMB_SECONDS
        while (time.monotonic() < until
               and any(pictures.get(entry) is None for entry in entries)
               and not monitor.waitForAbort(0.05)):
            pass
        return pictures

    # -- Abspielen ---------------------------------------------------------------

    def play(self, query):
        start = float(query['start'])
        end = float(query['end']) + archive.PADDING if query.get('end') else time.time()
        end = min(end, time.time(), start + LONGEST)
        # Zwei Namen im Wechsel, falls die vorige Aufnahme noch läuft
        path = os.path.join(kodi.recordings_folder(),
                            'stoebern-{}.mp4'.format(int(time.time()) % 2))
        download = archive.Download(self._settings.client(timeout=40), query['camera'],
                                    start - archive.PADDING, end, path)
        progress = xbmcgui.DialogProgress()
        progress.create(kodi.addon().getAddonInfo('name'), kodi.text(30607).format(0))
        download.start()
        monitor = xbmc.Monitor()
        try:
            while download.is_alive() and not monitor.waitForAbort(0.1):
                size = download.bytes / 1048576.0
                # Die Größe steht vorher nicht fest, 1 MB je Sekunde ist üblich
                progress.update(min(95, int(100 * size / max(1.0, end - start))),
                                kodi.text(30607).format(int(size)))
                if progress.iscanceled():
                    download.stop()
                    break
        finally:
            progress.close()
        item = xbmcgui.ListItem(query.get('title', ''), path=path)
        if not download.done and not progress.iscanceled():
            message = {archive.Download.MISSING: 30608,
                       archive.Download.SPACE: 30609}.get(download.error, 30610)
            text = (kodi.error_text(download.error)
                    if isinstance(download.error, FrigateError) else kodi.text(message))
            xbmcgui.Dialog().ok(kodi.addon().getAddonInfo('name'), text)
        xbmcplugin.setResolvedUrl(self._handle, download.done, item)


def _describe(item, title, seconds, segment, day):
    plot = '{}, {}'.format(dates.day_name(day), time.strftime(
        '%H:%M:%S', time.localtime(segment.start)))
    if segment.severity == ALERT:
        plot = '[COLOR FFE53935]•[/COLOR] ' + plot
    if segment.zones:
        plot += '[CR]' + ', '.join(pretty(zone) for zone in segment.zones)
    if hasattr(item, 'getVideoInfoTag') and hasattr(item.getVideoInfoTag(), 'setDuration'):
        tag = item.getVideoInfoTag()
        tag.setTitle(title)
        tag.setPlot(plot)
        tag.setDuration(int(seconds) + 2 * archive.PADDING)
    else:
        item.setInfo('video', {'title': title, 'plot': plot,
                               'duration': int(seconds) + 2 * archive.PADDING})
