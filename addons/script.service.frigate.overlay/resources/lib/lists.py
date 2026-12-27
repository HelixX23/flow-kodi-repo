# -*- coding: utf-8 -*-
"""Durchgehende Aufnahmen und Suchergebnisse im Fenster der Ereignisliste."""
import time

import xbmcgui

from . import archive, dates, events, kodi, screen, timeline
from .client import FrigateError, abilities, camera_names, pretty
from .tracker import DETECTION, Segment

# Ein Abschnitt in zwei Teilen, damit die Wiedergabe schnell beginnt
PLAY_SECONDS = timeline.BLOCK / 2
# Am Stück höchstens zwei Stunden, danach geht es in der Liste weiter
MOST_PARTS = 48


def show_recordings(camera='', begin=None):
    """Öffnet die durchgehenden Aufnahmen einer Kamera ab einem Zeitpunkt."""
    settings = _prepare()
    if settings is None:
        return
    if not camera:
        camera = _choose_camera(settings)
    if camera:
        RecordingList(settings, camera, begin).run()


def show_search(text=''):
    settings = _prepare()
    if settings is None:
        return
    text = text or xbmcgui.Dialog().input(kodi.text(30690)).strip()
    if text:
        SearchList(settings, text).run()


def _prepare():
    """Schließt eine offene Liste. Rückgabe: Einstellungen oder None."""
    screen.close_other(screen.EVENTS, screen.EVENTS_CLOSE)
    settings = kodi.Settings()
    if settings.url:
        return settings
    xbmcgui.Dialog().ok(kodi.addon().getAddonInfo('name'),
                        kodi.text(30421 if not settings.url_valid else 30420))
    return None


def _choose_camera(settings):
    name = kodi.addon().getAddonInfo('name')
    try:
        config = settings.client(timeout=8).config()
    except FrigateError as error:
        xbmcgui.Dialog().ok(name, kodi.error_text(error))
        return ''
    cameras = abilities(config)['recording']
    if not cameras:
        xbmcgui.Dialog().ok(name, kodi.text(30681))
        return ''
    titles = camera_names(config)
    choice = 0 if len(cameras) == 1 else xbmcgui.Dialog().select(
        kodi.text(30652), [titles[camera] for camera in cameras])
    return cameras[choice] if choice >= 0 else ''


def day_titles(hours):
    """[(Tag, Beschriftung)], neueste zuerst."""
    count = {}
    for hour in hours:
        day = dates.day_of(hour.start)
        count[day] = count.get(day, 0) + 1
    return [(day, '{}  ({})'.format(dates.day_name(day), kodi.text(
        30683 if count[day] == 1 else 30682).format(count[day])))
            for day in sorted(count, reverse=True)]


def hour_titles(hours, day):
    """[(Beginn, Beschriftung)] eines Tages, früheste zuerst."""
    result = []
    for hour in hours:
        if dates.day_of(hour.start) != day:
            continue
        title = '{} – {}'.format(dates.clock(hour.start), dates.clock(hour.start + timeline.HOUR))
        if hour.events:
            title += '  ·  ' + (kodi.text(30632) if hour.events == 1
                                else kodi.text(30631).format(hour.events))
        result.append((hour.start, title))
    return result


class RecordingList(events.EventList):
    """Abschnitte von fünf Minuten, hier läuft die Zeit von oben nach unten."""

    heading, hint, nothing = 30652, 30684, 30685

    def __init__(self, settings, camera, begin):
        super().__init__(settings, camera)
        self._begin = begin             # ab wann die Liste zeigt, None: letzte Stunde
        self._hours = {}                # Kamera -> Stunden mit Aufnahmen
        self._follows = None            # ab wann sich weitere Abschnitte laden lassen

    # -- Laden -------------------------------------------------------------------

    def _first_page(self):
        client, camera, begin = self._client, self._camera, self._begin

        def work():
            hours = self._hours[camera] = timeline.hours(client, camera)
            now = time.time()
            start = begin
            if start is None:
                start = now - timeline.HOUR
                if hours and hours[-1].start + timeline.HOUR < start:
                    start = hours[-1].start     # wird nicht mehr aufgenommen
                start -= start % timeline.BLOCK
            return self._remember(timeline.load(client, camera, hours, start, now))
        return work

    def _next_page(self):
        client, camera, follows = self._client, self._camera, self._follows
        return lambda: self._remember(timeline.load(
            client, camera, self._hours[camera], follows, time.time()))

    def _new_page(self):
        """Verlängert den letzten Abschnitt, wenn die Liste bis jetzt reicht."""
        now = time.time()
        if self._more or not self._entries or now - self._entries[-1].segment.end > 1800:
            return None
        client, camera, begin = self._client, self._camera, self._entries[-1].segment.start
        return lambda: (timeline.blocks(client, camera, begin, now), False)

    def _remember(self, found):
        entries, self._follows = found
        return entries, self._follows is not None

    @staticmethod
    def _place(entry):
        return entry.segment.start

    def _nothing(self):
        return kodi.text(self.nothing)

    def _merge(self, entries):
        fresh = not self._entries
        result = super()._merge(entries)
        if fresh and entries and self._begin is not None and (
                entries[0].segment.start - self._begin >= timeline.HOUR):
            self._say(kodi.text(30689))
        return result

    # -- Anzeige -----------------------------------------------------------------

    def _set_cameras(self):
        names = camera_names(self._config)
        wanted = abilities(self._config)['recording']
        if self._camera not in wanted:
            wanted = [self._camera] + wanted
        self._cameras = [(name, names.get(name) or pretty(name)) for name in wanted]
        self._draw_bar()

    def _filters(self):
        if self._begin is None:
            return [kodi.text(30686)]
        return [dates.day_name(dates.day_of(self._begin)), dates.clock(self._begin)]

    def _line(self, entry):
        segment = entry.segment
        text = '  '.join((dates.moment(segment.start), events.describe(segment)))
        return events.bullet(segment) + text

    # -- Menü --------------------------------------------------------------------

    def _entry_actions(self, entry):
        return [] if entry is None else [(kodi.text(30721), lambda: self._secure(entry))]

    def _list_actions(self):
        return [(kodi.text(30687), self._choose_time),
                (kodi.text(30688), lambda: self._jump(None))]

    def _choose_time(self):
        hours = self._hours.get(self._camera) or []
        days = day_titles(hours)
        if not days:
            self._say(kodi.text(self.nothing))
            return
        choice = xbmcgui.Dialog().select(kodi.text(30687), [title for _, title in days])
        if choice < 0 or self._gone():
            return
        day = days[choice][0]
        found = hour_titles(hours, day)
        choice = xbmcgui.Dialog().select(dates.day_name(day), [title for _, title in found])
        if choice >= 0 and not self._gone():
            self._jump(found[choice][0])

    def _jump(self, begin):
        self._begin = begin
        self._draw_bar()
        self._reload()

    # -- Abspielen ---------------------------------------------------------------

    @staticmethod
    def _span(entry):
        return entry.segment.start, entry.segment.end

    def _parts(self, entry):
        """Läuft vom gewählten Abschnitt an weiter, bis zur nächsten Lücke."""
        index = self._entries.index(entry)
        return timeline.parts(self._entries[index:], PLAY_SECONDS)[:MOST_PARTS]

    def _part_title(self, segment, parts, number):
        return '{}  ·  {}'.format(self._title(segment.camera), dates.moment(parts[number][0]))

    def _played(self, entry):
        pass        # „gesehen“ gibt es nur bei Ereignissen


class SearchList(events.EventList):
    """Treffer der Textsuche, die besten zuerst."""

    heading, hint, nothing = 30653, 30692, 30693

    def __init__(self, settings, text):
        super().__init__(settings, '')
        self._text = text

    def _heading(self):
        return '{}: {}'.format(kodi.text(self.heading), self._text)

    def _first_page(self):
        client, camera, text = self._client, self._camera, self._text
        return lambda: (_hits(client.search(text), camera), False)

    def _new_page(self):
        return None

    def _place(self, entry):
        return self._ranks.get(entry.segment.id, 0)

    def _merge(self, entries):
        self._ranks = {entry.segment.id: rank for rank, entry in enumerate(entries)}
        return super()._merge(entries)

    def _nothing(self):
        return kodi.text(self.nothing)

    def _filters(self):
        return []

    def _entry_actions(self, entry):
        # Treffer sind einzelne Objekte, „gesehen“ gibt es für sie nicht
        if entry is None:
            return []
        actions = [(kodi.text(30720), lambda: self._secure(entry))]
        if entry.summary is not None:
            actions.insert(0, (kodi.text(30733), lambda: events.read_summary(entry)))
        return actions

    def _list_actions(self):
        return [(kodi.text(30694), self._search_again)]

    def _search_again(self):
        text = xbmcgui.Dialog().input(kodi.text(30690), self._text).strip()
        if text and not self._gone():
            self._text = text
            self._window.heading.setLabel(self._heading())
            self._reload()

    def _played(self, entry):
        pass


def _hits(found, camera):
    entries = []
    for item in found:
        if camera and item.get('camera') != camera:
            continue
        data = item.get('data') or {}
        name = item.get('sub_label')
        if isinstance(name, (list, tuple)):
            name = name[0] if name else ''
        text = str(data.get('description') or '').strip()
        try:
            segment = Segment(
                id=str(item['id']), camera=str(item['camera']), severity=DETECTION,
                start=float(item['start_time']),
                end=float(item['end_time']) if item.get('end_time') else None,
                labels=(str(item.get('label') or ''),), names=(str(name),) if name else (),
                zones=tuple(str(zone) for zone in item.get('zones') or ()),
                objects=(str(item['id']),))
        except (KeyError, TypeError, ValueError):
            continue
        entries.append(archive.Entry(segment, '', False, archive.Summary(
            text, text, None, ()) if text else None))
    return entries

