# -*- coding: utf-8 -*-
"""Ereignisliste: links die Ereignisse, rechts eine bewegte Vorschau.

Durchgehende Aufnahmen und Suchergebnisse nutzen dasselbe Fenster (lists.py).

Läuft als eigenes Skript. Das Abspielen übernimmt der Dienst (live.py), denn er
merkt sich den Film und setzt ihn fort, sobald die Liste geschlossen ist.
Auch hier gilt: Alle Zugriffe auf die Oberfläche laufen im Hauptthread.
"""
import os
import shutil
import threading
import time

import xbmc
import xbmcgui

from . import archive, dates, kodi, live, screen
from .client import BIRDSEYE, FrigateError, camera_names, object_labels, pretty
from .tracker import ALERT, DETECTION

ACTION_LEFT, ACTION_RIGHT, ACTION_SELECT = 1, 2, 7
ACTION_BACK = (9, 10, 92)
ACTION_FILTER = (24, 101, 117, 163)     # Menütasten, langes OK, Rechtsklick
ACTION_CLICK, ACTION_MOUSE_LAST = 100, 109
ACTION_NOTHING = 122                    # weckt nur die Maus auf

REFRESH_SECONDS = 15
PREVIEW_AFTER = 0.35
LOAD_AHEAD = 8
OVERLAP_SECONDS = 300
MESSAGE_SECONDS = 6
DOWNLOAD_TIMEOUT = 40       # Frigate stellt die Aufnahme erst zusammen
FILES = 4

# Maße für 1920 x 1080
BAR = (90, 150, 1740, 54)
CELLS = 6
LIST = (90, 232, 780, 792)
ROW = 132
PREVIEW = (930, 232, 900, 506)

COLOR_BACK = '0xFF10161C'
COLOR_TEXT = '0xFFE8EEF2'
COLOR_SOFT = '0xFFB0BEC5'
COLOR_CELL = '0xFF1C262E'
COLOR_ACTIVE = '0xFF1E628C'
COLOR_ALERT = '0xFFE53935'
COLOR_DETECTION = '0xFFFFA000'
COLOR_NONE = '0xFF27323B'
COLOR_SEEN = '0xFF90A0AA'
COLORS = {ALERT: COLOR_ALERT, DETECTION: COLOR_DETECTION}
COLOR_LEVELS = {1: COLOR_DETECTION, 2: COLOR_ALERT}     # Einschätzung der KI
ALIGN_CENTER = 2 | 4
ALIGN_MIDDLE = 4
ALIGN_RIGHT = 1 | 4
KEEP_ASPECT = 2


def show(camera=''):
    """Öffnet die Liste. Ist sie schon offen, wird sie geschlossen."""
    if screen.close_other(screen.EVENTS, screen.EVENTS_CLOSE):
        return
    settings = kodi.Settings()
    if not settings.url:
        xbmcgui.Dialog().ok(kodi.addon().getAddonInfo('name'),
                            kodi.text(30421 if not settings.url_valid else 30420))
        return
    camera = camera or screen.ask(screen.PLAYER).get('camera') or ''
    # Zu Birdseye gehören alle Kameras
    EventList(settings, '' if camera == BIRDSEYE else camera).run()


def level_mark(summary):
    """Farbiges Zeichen vor KI-Texten, wenn die KI etwas verdächtig findet."""
    color = COLOR_LEVELS.get(summary.level)
    return '[COLOR {}]▲[/COLOR] '.format(color[2:]) if color else ''


def read_summary(entry):
    """Zeigt die ganze KI-Beschreibung."""
    summary = entry.summary
    text = [summary.text or summary.title]
    if summary.level is not None:
        text.insert(0, level_mark(summary) + kodi.text(30730 + summary.level))
    if summary.concerns:
        text.append('\n'.join('•  ' + concern for concern in summary.concerns))
    heading = summary.title if summary.text != summary.title else kodi.text(30734)
    xbmcgui.Dialog().textviewer(heading, '\n\n'.join(text))


def secure(client, camera, start, end, name):
    """Beauftragt Frigate, einen Abschnitt dauerhaft aufzuheben. Rückgabe: Meldung."""
    try:
        client.start_export(camera, start, end, name)
    except FrigateError as error:
        kodi.log('Export: {}'.format(error))
        return kodi.text(30608) if error.reason in (
            FrigateError.BAD_ANSWER, FrigateError.NOT_FOUND) else kodi.error_text(error)
    return kodi.text(30723)


def describe(segment):
    """Was erkannt wurde: Namen bekannter Personen oder die Objektarten."""
    return ', '.join(segment.names) or ', '.join(
        kodi.label_text(label) for label in segment.labels)


class Job(threading.Thread):
    """Eine Abfrage im Hintergrund."""

    def __init__(self, purpose, work):
        super().__init__(name='frigate-events-' + purpose, daemon=True)
        self._work = work
        self.purpose = purpose
        self.result = None
        self.error = None
        self.start()

    def run(self):
        try:
            self.result = self._work()
        except FrigateError as error:
            self.error = error


class _Window(xbmcgui.WindowDialog):
    owner = None

    def build(self, title, hint):
        width, height = self.getWidth(), self.getHeight()
        self._unit = height / 1080.0
        white = kodi.media('white.png')

        def image(box, color, name=white, aspect=0):
            return xbmcgui.ControlImage(*self._fit(box), filename=name, aspectRatio=aspect,
                                        colorDiffuse=color)

        def label(box, font='font13', color=COLOR_TEXT, align=ALIGN_MIDDLE):
            return xbmcgui.ControlLabel(*self._fit(box), label='', font=font,
                                        textColor=color, alignment=align)

        left, top, wide, high = PREVIEW
        self.heading = label((90, 44, 1100, 64), 'font40_title', '0xFFFFFFFF')
        self.filter = label((1000, 52, 830, 50), 'font12', COLOR_SOFT, ALIGN_RIGHT)
        self.frame = image((left - 4, top - 4, wide + 8, high + 8), COLOR_NONE)
        self.still = image(PREVIEW, '', '', KEEP_ASPECT)
        self.moving = image(PREVIEW, '', '', KEEP_ASPECT)
        self.what = label((left, top + high + 24, wide, 50))
        self.when = label((left, top + high + 76, wide, 44), 'font12', COLOR_SOFT)
        self.where = label((left, top + high + 120, wide, 44), 'font12', COLOR_SOFT)
        self.summary = label((left, top + high + 166, wide, 44), 'font12')
        self.message = label((left, top + high + 220, wide, 50), 'font13', '0xFFFFFFFF')
        self.count = label((90, 1026, 780, 40), 'font12', COLOR_SOFT, ALIGN_RIGHT)
        self.hint = label((left, 1026, wide, 40), 'font12', COLOR_SOFT)
        controls = [xbmcgui.ControlImage(0, 0, width, height, white, colorDiffuse=COLOR_BACK),
                    self.heading, self.filter, self.frame, image(PREVIEW, '0xFF0A0E12'),
                    self.still, self.moving, self.what, self.when, self.where,
                    self.summary, self.message, self.count, self.hint]
        self.cells = []
        x, y, total, high = BAR
        cell = total // CELLS
        for number in range(CELLS):
            box = (x + number * cell, y, cell - 10, high)
            back, active = image(box, COLOR_CELL), image(box, COLOR_ACTIVE)
            text = label(box, 'font12', COLOR_TEXT, ALIGN_CENTER)
            self.cells.append((back, active, text))
            controls += [back, active, text]
        self.addControls(controls)
        self.list = xbmcgui.ControlList(
            # Kodi zieht den Platz für die (unsichtbare) Seitenanzeige ab
            *self._fit(LIST[:3] + (LIST[3] + 40,)), font='font13', textColor=COLOR_TEXT,
            buttonTexture='', buttonFocusTexture=kodi.media('focus.png'),
            selectedColor='0xFFFFFFFF', _imageWidth=self._size(208),
            _imageHeight=self._size(117), _itemTextXOffset=self._size(20),
            _itemTextYOffset=0, _itemHeight=self._size(ROW), _space=0,
            _alignmentY=ALIGN_MIDDLE)
        # Ohne fokussiertes Element verschweigt Kodi dem Fenster die Maus. Neben
        # der Liste nimmt deshalb eine unsichtbare Fläche den Fokus an, jede
        # Taste bringt ihn zurück.
        self.surface = xbmcgui.ControlButton(
            0, 0, width, height, label='', font='', focusTexture='', noFocusTexture='')
        self.addControls([self.surface, self.list])
        self.surface.setNavigation(self.list, self.list, self.list, self.list)
        self.list.setPageControlVisible(False)
        self.heading.setLabel(title)
        self.hint.setLabel(hint)

    def _size(self, value):
        return int(round(value * self._unit))

    def _fit(self, box):
        return [self._size(value) for value in box]

    def onAction(self, action):  # pylint: disable=invalid-name
        if self.owner is not None:
            self.owner.act(action.getId(), action.getAmount1(), action.getAmount2())


class EventList:
    heading, hint = 30606, 30611
    nothing = 30605             # Meldung, wenn die Liste leer bleibt

    def __init__(self, settings, camera, paused=False):
        """paused: Die Kameraübersicht hat den Film schon angehalten."""
        self._settings = settings
        self._camera = camera
        self._monitor = xbmc.Monitor()
        self._folder = os.path.join(kodi.recordings_folder(), 'liste')
        shutil.rmtree(self._folder, ignore_errors=True)
        self._client = settings.client(timeout=8)
        self._thumbs = archive.Pictures(
            self._client, os.path.join(self._folder, 'bilder'), archive.fetch_thumb,
            workers=3, log=kodi.log)
        slow = settings.client(timeout=20)
        self._previews = archive.Pictures(
            slow, os.path.join(self._folder, 'vorschau'),
            lambda client, entry: archive.fetch_preview(client, entry, time.time()),
            log=kodi.log)
        self._alerts_only = settings.events_alerts_only
        self._new_only = settings.events_new_only
        self._label = ''
        self._config = None
        self._cameras = [('', kodi.text(30601))]
        self._entries = []
        self._items = {}            # Kennung -> Listeneintrag ohne Bild
        self._more = False
        self._job = None
        self._again = False         # nach der laufenden Abfrage neu laden
        self._refreshed = 0
        self._selected = None       # Kennung des markierten Ereignisses
        self._selected_at = 0
        self._expected = None       # (Position, bis wann) nach einem Neuaufbau
        self._still = self._moving = ''
        self._cover_until = 0
        self._message_until = 0
        self._wish = None           # 'play', 'close', 'filter' oder ('camera', Schritt)
        self._mouse = None          # Position, solange mit der Maus bedient wird
        self._window = None
        self._paused = paused
        self._replaced = False      # ein anderes Fenster übernimmt den Film
        self._clips = 0
        self._playing = ''
        self._leaving = False
        self._overview = False
        self._live = screen.ask(screen.PLAYER).get('live')
        self._changes = []          # laufende Änderungen in Frigate

    # -- Ablauf ------------------------------------------------------------------

    def run(self):
        self._paused = (self._paused or bool(screen.ask(screen.OVERVIEW).get('paused'))
                        or screen.pause_film())
        self._overview = bool(screen.ask(screen.OVERVIEW))
        screen.tell(screen.EVENTS_CLOSE, None)
        try:
            if self._open_window():
                self._reload()
                self._browse()
        finally:
            self._thumbs.stop()
            self._previews.stop()
            for job in self._changes:
                job.join(2)
            if self._close_window():
                screen.tell(screen.EVENTS, None)
                screen.tell(screen.EVENTS_CLOSE, None)
                if not self._replaced:
                    kodi.tell_service('events_closed')
                    # Lief eine Aufnahme, setzt der Dienst den Film fort
                    if self._paused and xbmc.getCondVisibility('Player.Paused'):
                        kodi.toggle_pause()
                self._stop_forgotten()
            shutil.rmtree(self._folder, ignore_errors=True)

    def _stop_forgotten(self):
        """Endete der Dienst mitten in einer Aufnahme, soll sie nicht unsichtbar
        im Hintergrund weiterlaufen."""
        player = xbmc.Player()
        try:
            running = (self._playing and player.isPlaying()
                       and player.getPlayingFile() == self._playing)
        except RuntimeError:
            return
        if running and not xbmc.getCondVisibility('VideoPlayer.IsFullscreen'):
            kodi.stop_player()

    def _open_window(self):
        screen.tell(screen.EVENTS, {'visible': True, 'paused': self._paused})
        self._window = _Window()
        self._window.build(self._heading(), kodi.text(self.hint))
        self._window.owner = self
        self._still = self._moving = ''
        self._draw_bar()
        self._fill()
        if self._entries:
            self._show_details(self._current())
        if not screen.open_window(self._window, self._monitor):
            self._window = None
            return False
        self._focus()
        return True

    def _close_window(self):
        """Rückgabe: ob Kodi weiterläuft."""
        if self._window is not None:
            self._window.owner = None
        if not screen.is_free(self._monitor):
            return False
        if self._window is not None:
            self._window.close()
            self._window = None
        return True

    def _browse(self):
        checked = 0
        while not (self._leaving or self._monitor.waitForAbort(0.04) or self._gone()):
            now = time.monotonic()
            if now - checked > 0.2:
                checked = now
                if self._should_leave():
                    return
                self._keep_focus()
            wish, self._wish = self._wish, None
            if wish == 'close':
                return
            if wish == 'play':
                self._play()
                continue
            if wish == 'filter':
                self._menu()
            elif wish:
                self._switch(wish[1])
            self._collect(now)
            self._collect_changes()
            self._follow_selection(now)
            self._show_pictures()
            if self._message_until and now > self._message_until:
                self._say('')

    def _gone(self):
        """Kodi hat das Fenster geschlossen, dann darf es niemand mehr anfassen."""
        if self._window is None or screen.is_open(self._window):
            return False
        self._window, self._leaving = None, True
        return True

    def _should_leave(self):
        """Ein Livebild geht vor, und ohne Dienst kann nichts abgespielt werden.

        Startet der Dienst neu, etwa nach einem Update, löscht er EVENTS.
        """
        current = screen.ask(screen.PLAYER).get('live')
        overview = bool(screen.ask(screen.OVERVIEW))
        self._replaced = (self._replaced or bool(current and current != self._live)
                          or overview and not self._overview)
        self._overview = overview
        self._leaving = (self._replaced
                         or xbmcgui.Window(screen.HOME).getProperty(screen.EVENTS_CLOSE) != ''
                         or not screen.ask(screen.EVENTS)
                         or not xbmc.getCondVisibility(screen.ENABLED))
        return self._leaving

    def act(self, action, x, y):
        if ACTION_CLICK <= action <= ACTION_MOUSE_LAST:
            # Die Maus kommt in echten Bildpunkten an
            self._mouse = x, y = (x * 1920.0 / xbmcgui.getScreenWidth(),
                                  y * 1080.0 / xbmcgui.getScreenHeight())
        elif action != ACTION_NOTHING:
            self._mouse = None
        if action in ACTION_BACK:
            self._wish = 'close'
        elif action == ACTION_SELECT:
            self._wish = 'play'
        elif action in ACTION_FILTER:
            self._wish = 'filter'
        elif action in (ACTION_LEFT, ACTION_RIGHT):
            step = -1 if action == ACTION_LEFT else 1
            if isinstance(self._wish, tuple):
                step += self._wish[1]       # zweimal schnell gedrückt
            self._wish = ('camera', step)
        elif action == ACTION_CLICK:
            if _inside(BAR, x, y):
                shown = self._first_cell() + int((x - BAR[0]) // (BAR[2] // CELLS))
                if shown < len(self._cameras):
                    self._wish = ('camera', shown - self._position())
            elif _inside(LIST, x, y) or _inside(PREVIEW, x, y):
                self._wish = 'play'

    # -- Laden -------------------------------------------------------------------

    # Die drei Abfragen laufen im Hintergrund. Sie werden hier vorbereitet,
    # damit sie nicht auf Werte zugreifen, die sich inzwischen ändern.

    def _first_page(self):
        query = self._query()
        return lambda: archive.load(self._client, **query)

    def _next_page(self):
        query = self._query()
        before = self._entries[-1].segment.start + OVERLAP_SECONDS
        return lambda: archive.load(
            self._client, before=before, limit=2 * archive.PAGE, **query)

    def _new_page(self):
        return self._first_page()

    def _query(self):
        cameras = (self._camera,) if self._camera else ()
        return {'cameras': cameras, 'severities': archive.severities(self._alerts_only),
                'labels': (self._label,) if self._label else (),
                'new_only': self._new_only}

    def _reload(self):
        """Liste neu aufbauen, nach dem Öffnen oder einem Wechsel."""
        self._entries, self._more = [], False
        self._selected = None
        self._fill()
        if self._job is not None and self._job.is_alive():
            self._again = True
            return
        self._again = False
        load, known = self._first_page(), self._config

        def work():
            return known or self._client.config(), load()
        self._job = Job('first', work)
        self._say(kodi.text(30604), keep=True)

    def _load_more(self):
        self._job = Job('more', self._next_page())

    def _refresh(self):
        load = self._new_page()
        if load is not None:
            self._job = Job('new', load)

    def _collect(self, now):
        """Übernimmt fertige Abfragen und startet die nächste."""
        job = self._job
        if job is not None:
            if job.is_alive():
                return
            self._job = None
            self._refreshed = now
            if self._again:
                self._reload()
                return
            if job.error is not None:
                kodi.log('Ereignisliste: {}'.format(job.error))
                if job.purpose != 'new':
                    self._more = False
                    self._say(kodi.error_text(job.error), keep=not self._entries)
            elif job.purpose == 'first':
                self._config, (entries, self._more) = job.result
                self._set_cameras()
                self._say('' if entries else self._nothing(), keep=not entries)
                self._merge(entries)
            elif job.purpose == 'more':
                entries, self._more = job.result
                self._more = self._merge(entries) and self._more
            else:
                self._merge(job.result[0])
                if self._entries and self._message_until == 0:
                    self._say('')
        elif self._more and self._index() >= len(self._entries) - LOAD_AHEAD:
            self._load_more()
        elif now - self._refreshed > REFRESH_SECONDS:
            self._refreshed = now
            if self._config is None:
                self._reload()      # Frigate war beim Öffnen nicht erreichbar
            else:
                self._refresh()

    def _merge(self, entries):
        """Fügt Ereignisse ein. Rückgabe: ob neue dabei waren."""
        known = {entry.segment.id: entry for entry in self._entries}
        fresh = [entry for entry in entries if entry.segment.id not in known]
        ended = [entry for entry in entries if entry.segment.id in known
                 and known[entry.segment.id] != entry]
        if not fresh and not ended:
            return False
        for entry in ended:
            if known[entry.segment.id].segment != entry.segment:
                self._previews.forget(entry)
        known.update((entry.segment.id, entry) for entry in entries)
        ordered = sorted(known.values(), key=self._place)
        # Meist kommt nur unten etwas dazu, dann bleibt die Liste stehen
        if not ended and ordered[:len(self._entries)] == self._entries:
            added = ordered[len(self._entries):]
            self._entries = ordered
            self._window.list.addItems([self._item(entry) for entry in added])
            self._focus()
        else:
            self._entries = ordered
            self._fill()
        self._thumbs.want(fresh)
        return bool(fresh)

    @staticmethod
    def _place(entry):
        """Wonach die Liste sortiert ist: das Neueste oben."""
        return -entry.segment.start

    def _heading(self):
        return kodi.text(self.heading)

    def _nothing(self):
        return kodi.text(30714 if self._new_only else self.nothing)

    # -- Kameras und Filter ------------------------------------------------------

    def _set_cameras(self):
        names = camera_names(self._config)
        if self._camera and self._camera not in names:
            names[self._camera] = pretty(self._camera)
        self._cameras = [('', kodi.text(30601))] + list(names.items())
        self._draw_bar()

    def _title(self, camera):
        return dict(self._cameras).get(camera) or pretty(camera)

    def _position(self):
        for number, (name, _) in enumerate(self._cameras):
            if name == self._camera:
                return number
        return 0

    def _first_cell(self):
        """Erste sichtbare Kamera, falls nicht alle nebeneinander passen."""
        return max(0, min(self._position() - CELLS // 2, len(self._cameras) - CELLS))

    def _draw_bar(self):
        first, current = self._first_cell(), self._position()
        for offset, (back, active, text) in enumerate(self._window.cells):
            number = first + offset
            used = number < len(self._cameras)
            back.setVisible(used and number != current)
            active.setVisible(used and number == current)
            text.setVisible(used)
            if used:
                title = self._cameras[number][1]
                if offset == 0 and first > 0:
                    title = '‹  ' + title
                elif offset == CELLS - 1 and number < len(self._cameras) - 1:
                    title += '  ›'
                text.setLabel(title)
        self._window.filter.setLabel('  ·  '.join(self._filters()))

    def _filters(self):
        shown = [kodi.text(30602 if self._alerts_only else 30603)]
        if self._new_only:
            shown.append(kodi.text(30710))
        if self._label:
            shown.append(kodi.label_text(self._label))
        return shown

    def _switch(self, step):
        if step and len(self._cameras) > 1:
            self._camera = self._cameras[(self._position() + step) % len(self._cameras)][0]
            self._draw_bar()
            self._reload()

    def _menu(self):
        """Menütaste: was sich mit dem Ereignis und der Liste tun lässt."""
        entries = self._entry_actions(self._current()) + self._list_actions()
        choice = xbmcgui.Dialog().select(self._heading(), [title for title, _ in entries])
        if choice >= 0 and not self._gone():
            entries[choice][1]()

    def _entry_actions(self, entry):
        if entry is None:
            return []
        actions = [(kodi.text(30720), lambda: self._secure(entry))]
        if entry.summary is not None:
            actions.insert(0, (kodi.text(30733), lambda: read_summary(entry)))
        actions.append((kodi.text(30712 if entry.seen else 30711),
                        lambda: self._set_seen([entry], not entry.seen)))
        return actions

    def _list_actions(self):
        label = kodi.label_text(self._label) if self._label else kodi.text(30615)
        return [
            (kodi.text(30713), self._all_seen),
            (kodi.text(30613).format(kodi.text(30602 if self._alerts_only else 30603)),
             self._switch_alerts),
            (kodi.text(30715).format(kodi.text(30717 if self._new_only else 30716)),
             self._switch_new),
            (kodi.text(30614).format(label), self._choose_label),
            (kodi.text(30616), self._reload)]

    def _switch_alerts(self):
        self._alerts_only = not self._alerts_only
        kodi.addon().setSetting('events_severity', '0' if self._alerts_only else '1')
        self._filter_changed()

    def _switch_new(self):
        self._new_only = not self._new_only
        kodi.addon().setSetting('events_new_only', 'true' if self._new_only else 'false')
        self._filter_changed()

    def _choose_label(self):
        labels = object_labels(self._config or {})
        picked = xbmcgui.Dialog().select(
            kodi.text(30123), [kodi.text(30615)] + [kodi.label_text(name) for name in labels],
            preselect=labels.index(self._label) + 1 if self._label in labels else 0)
        if picked >= 0 and not self._gone():
            self._label = labels[picked - 1] if picked else ''
            self._filter_changed()

    def _filter_changed(self):
        self._draw_bar()
        self._reload()

    # -- In Frigate ändern -------------------------------------------------------

    def _change(self, work):
        """Schickt eine Änderung im Hintergrund ab. work liefert die Meldung dazu."""
        self._changes.append(Job('change', work))

    def _collect_changes(self):
        for job in [job for job in self._changes if not job.is_alive()]:
            self._changes.remove(job)
            if job.error is not None:
                kodi.log('Änderung in Frigate: {}'.format(job.error))
                self._say(kodi.error_text(job.error))
            elif job.result:
                self._say(job.result)

    def _secure(self, entry):
        client, segment = self._client, entry.segment
        start, end = self._span(entry)
        name = self._name(segment, dates.full(segment.start))
        self._say(kodi.text(30722), keep=True)
        self._change(lambda: secure(client, segment.camera, start, end, name))

    @staticmethod
    def _span(entry):
        """Zeitraum zum Sichern, so wie ihn auch die Wiedergabe zeigt."""
        parts = archive.parts(entry.segment, time.time())
        return parts[0][0], parts[-1][1]

    def _all_seen(self):
        fresh = [entry for entry in self._entries if not entry.seen]
        if not fresh:
            self._say(kodi.text(30714))
        elif xbmcgui.Dialog().yesno(self._heading(), kodi.text(30718).format(len(fresh))):
            if not self._gone():
                self._set_seen(fresh)

    def _set_seen(self, entries, seen=True):
        numbers = [entry.segment.id for entry in entries if entry.seen != seen]
        if not numbers:
            return
        client = self._client

        def work():
            if seen:
                client.mark_seen(numbers)
            else:
                client.mark_new(numbers[0])
        self._change(work)
        changed = set(numbers)
        self._entries = [entry._replace(seen=seen) if entry.segment.id in changed else entry
                         for entry in self._entries]
        if self._window is not None:
            self._fill()

    # -- Anzeige -----------------------------------------------------------------

    def _say(self, text, keep=False):
        self._window.message.setLabel(text)
        self._message_until = (time.monotonic() + MESSAGE_SECONDS) if text and not keep else 0

    def _item(self, entry):
        segment = entry.segment
        item = xbmcgui.ListItem(self._line(entry))
        path = self._thumbs.get(entry)
        if path:
            item.setArt({'icon': path, 'thumb': path})
        elif path is None:
            self._items[segment.id] = item
        return item

    def _line(self, entry):
        segment = entry.segment
        parts = [] if self._camera else [self._title(segment.camera)]
        parts.append(describe(segment) or '–')
        text = '{}  {}'.format(dates.moment(segment.start), ' · '.join(parts))
        if entry.seen:
            text = '[COLOR {}]{}[/COLOR]'.format(COLOR_SEEN[2:], text)
        if not self._alerts_only:
            text = bullet(segment) + text
        return text

    def _fill(self):
        """Baut die Liste neu auf und behält die Markierung."""
        self._expected = None
        self._items = {}
        items = [self._item(entry) for entry in self._entries]
        self._window.list.reset()
        if items:
            self._window.list.addItems(items)
            for number, entry in enumerate(self._entries):
                if entry.segment.id == self._selected:
                    self._window.list.selectItem(number)
                    self._expected = (number, time.monotonic() + 1)
                    break
            self._focus()
        else:
            self._show_details(None)

    def _focus(self):
        if self._mouse is not None and not _inside(LIST, *self._mouse):
            self._window.setFocus(self._window.surface)
        elif self._entries:     # eine leere Liste nimmt keinen Fokus an
            self._window.setFocus(self._window.list)

    def _keep_focus(self):
        """Beim Neuaufbau kann der Fokus verloren gehen, dann wirkt keine Taste."""
        try:
            lost = not self._window.getFocusId()
        except (RuntimeError, SystemError):
            lost = True
        if lost:
            self._focus()

    def _index(self):
        if not self._entries:
            return 0
        index = self._window.list.getSelectedPosition()
        if self._expected is not None:
            # Kodi setzt die Markierung erst mit dem nächsten Bild um
            if index == self._expected[0] or time.monotonic() > self._expected[1]:
                self._expected = None
            else:
                index = self._expected[0]
        return index

    def _current(self):
        index = self._index()
        return self._entries[index] if 0 <= index < len(self._entries) else None

    def _follow_selection(self, now):
        entry = self._current()
        if entry is None:
            return
        if entry.segment.id != self._selected:
            self._selected, self._selected_at = entry.segment.id, now
            index = self._index()
            self._thumbs.want(self._entries[max(0, index - 6):index + LOAD_AHEAD])
            self._show_details(entry)
        elif now - self._selected_at > PREVIEW_AFTER and not self._moving:
            path = self._previews.get(entry)
            if path is None:
                self._previews.want([entry], only=True)
            elif path:
                self._moving = path
                self._window.moving.setImage(path, False)
                # Das Standbild überbrückt den Moment, bis Kodi die Vorschau
                # geladen hat. Bei Hochkant-Kameras würde es hervorschauen.
                self._cover_until = now + (0.6 if archive.is_wide(path) else 0)
        elif self._cover_until and now >= self._cover_until:
            self._cover_until = 0
            self._window.still.setImage('', False)

    def _show_details(self, entry):
        window = self._window
        self._still = self._moving = ''
        self._cover_until = 0
        window.moving.setImage('', False)
        window.still.setImage('', False)
        window.count.setLabel('' if entry is None else '{} / {}{}'.format(
            self._index() + 1, len(self._entries), '+' if self._more else ''))
        if entry is None:
            window.frame.setColorDiffuse(COLOR_NONE)
            for label in (window.what, window.when, window.where, window.summary):
                label.setLabel('')
            return
        segment = entry.segment
        window.frame.setColorDiffuse(COLORS.get(segment.severity, COLOR_NONE))
        window.what.setLabel('  ·  '.join(
            part for part in (self._title(segment.camera), describe(segment)) if part))
        clock = time.strftime('%H:%M:%S', time.localtime(segment.start))
        window.when.setLabel('  ·  '.join((
            dates.day_name(dates.day_of(segment.start)), clock,
            dates.length(archive.duration(segment, time.time()))
            if segment.end is not None else kodi.text(30617))))
        window.where.setLabel(', '.join(pretty(zone) for zone in segment.zones))
        window.summary.setLabel(
            level_mark(entry.summary) + entry.summary.title if entry.summary else '')

    def _show_pictures(self):
        """Setzt Standbilder ein, sobald sie geladen sind."""
        for entry in self._entries if self._items else ():
            item = self._items.get(entry.segment.id)
            path = self._thumbs.get(entry) if item is not None else None
            if path is not None:
                del self._items[entry.segment.id]
                if path:
                    item.setArt({'icon': path, 'thumb': path})
        if not (self._still or self._moving):
            entry = self._current()
            path = self._thumbs.get(entry) if entry is not None else None
            if path:
                self._still = path
                self._window.still.setImage(path, False)

    # -- Abspielen ---------------------------------------------------------------

    def _play(self):
        entry = self._current()
        if entry is None:
            return
        segment = entry.segment
        parts = self._parts(entry)
        download, result = None, live.ENDED
        try:
            for number in range(len(parts)):
                if download is None:
                    download = self._download(segment.camera, parts[number])
                if self._window is None and not download.done and not self._open_window():
                    return
                if not self._wait_for(download):
                    return
                current, download = download, None
                if number + 1 < len(parts):
                    download = self._download(segment.camera, parts[number + 1])
                if self._window is not None and not self._close_window():
                    return
                if number == 0:
                    self._played(entry)
                result = self._watch(self._part_title(segment, parts, number), current.path)
                archive.remove(current.path)
                if result != live.ENDED or self._leaving:
                    break
        finally:
            if download is not None:
                download.stop()
        if self._leaving:
            return
        if self._window is None and self._open_window() and result == live.FAILED:
            self._say(kodi.text(30610))

    def _name(self, segment, when=''):
        return '  ·  '.join(part for part in (
            self._title(segment.camera), describe(segment),
            when or dates.moment(segment.start)) if part)

    def _parts(self, entry):
        return archive.parts(entry.segment, time.time())

    def _part_title(self, segment, parts, number):
        name = self._name(segment)
        return name if len(parts) == 1 else '{}  ·  {}'.format(
            name, kodi.text(30619).format(number + 1, len(parts)))

    def _played(self, entry):
        if self._settings.events_mark_seen:
            self._set_seen([entry])

    def _download(self, camera, part):
        self._clips += 1
        download = archive.Download(
            self._settings.client(timeout=DOWNLOAD_TIMEOUT), camera, part[0], part[1],
            os.path.join(self._folder, 'aufnahme-{}.mp4'.format(self._clips % FILES)))
        download.start()
        return download

    def _wait_for(self, download):
        """Wartet auf die Datei und zeigt den Fortschritt. False beim Abbruch."""
        shown = -1
        while download.is_alive():
            if self._monitor.waitForAbort(0.05) or self._gone() or self._should_leave():
                download.stop()
                return False
            size = download.bytes // (1024 * 1024)
            if self._window is not None and size != shown:
                shown = size
                self._say(kodi.text(30607).format(size), keep=True)
            wish, self._wish = self._wish, None
            if wish == 'close':
                download.stop()
                self._say('')
                return False
        if download.done:
            return True
        kodi.log('Aufnahme nicht geladen: {}'.format(download.error))
        if self._window is None and not self._open_window():
            return False
        self._say(self._reason(download))
        return False

    def _reason(self, download):
        if download.error == archive.Download.MISSING:
            entry = self._current()
            details = ((self._config or {}).get('cameras') or {}).get(
                entry.segment.camera if entry else '') or {}
            recording = (details.get('record') or {}).get('enabled')
            return kodi.text(30618 if recording is False else 30608)
        if download.error == archive.Download.SPACE:
            return kodi.text(30609)
        if isinstance(download.error, FrigateError):
            return kodi.error_text(download.error)
        return kodi.text(30610)

    def _watch(self, title, path):
        """Lässt den Dienst abspielen und wartet auf das Ende."""
        screen.tell(screen.EVENTS, {'visible': False, 'paused': self._paused})
        serial = '{}-{}'.format(int(time.time()), self._clips)
        self._playing = path
        kodi.tell_service('clip', {'serial': serial, 'title': title, 'path': path})
        asked, stopping = time.monotonic(), False
        while not self._monitor.waitForAbort(0.1):
            state = screen.ask(screen.PLAYER)
            if state.get('clip') == serial:
                if state.get('result'):
                    self._replaced = self._replaced or state['result'] == live.REPLACED
                    self._leaving = self._leaving or self._replaced
                    return state['result']
            elif time.monotonic() - asked > 6:
                self._replaced = self._replaced or bool(state.get('live'))
                self._leaving = self._leaving or self._replaced
                return live.FAILED
            if self._should_leave() and not stopping:
                if state.get('live'):
                    return live.REPLACED
                stopping = True
                kodi.tell_service('clip_stop', {'serial': serial})
            if stopping and not xbmc.getCondVisibility(screen.ENABLED):
                return live.STOPPED
        self._leaving = True
        return live.STOPPED


def bullet(segment):
    color = COLORS.get(segment.severity)
    return '[COLOR {}]•[/COLOR] '.format(color[2:]) if color else ''


def _inside(box, x, y):
    return box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]
