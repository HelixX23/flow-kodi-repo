# -*- coding: utf-8 -*-
"""Livebild einer Kamera im Vollbild, danach zurück zum vorherigen Video.

Kodi kann nur ein Video gleichzeitig abspielen. Der laufende Film wird deshalb
vollständig gemerkt (Titel, Stelle, Wiedergabeliste, Pause), das Livebild
gestartet und der Film danach wiederhergestellt. Bevor irgendetwas unterbrochen
wird, prüft das Addon, ob der Livestream überhaupt antwortet.
"""
import base64
import socket
import threading
import time
from urllib.parse import quote, urlsplit

import xbmc
import xbmcgui

from . import kodi

RTSP_PORT = 8554
CHECK_TIMEOUT = 8
START_TIMEOUT = 25
RETURN_TIMEOUT = 40
LEFT_FULLSCREEN_AFTER = 0.8

LIST_GONE_AFTER = 3

# HOLDING: Eine Aufnahme ist zu Ende, die Ereignisliste ist wieder offen. Der
# Film bleibt gemerkt, bis sie geschlossen wird.
IDLE, CHECKING, STARTING, PLAYING, RETURNING, HOLDING = range(6)

# Womit eine Aufnahme endete
ENDED, STOPPED, FAILED, REPLACED = 'ended', 'stopped', 'failed', 'replaced'

LIBRARY_KEYS = {'movie': 'movieid', 'episode': 'episodeid',
                'musicvideo': 'musicvideoid', 'song': 'songid'}


class StreamError(Exception):
    OFFLINE, AUTH, MISSING = 'offline', 'auth', 'missing'

    def __init__(self, reason, detail=''):
        super().__init__('{} {}'.format(reason, detail).strip())
        self.reason = reason


def stream_address(frigate_url, own_address):
    """(Rechner, Port) des Livestreams. Ohne eigene Angabe wie bei Frigate."""
    parts = urlsplit('//' + own_address.split('://')[-1].strip().rstrip('/'))
    try:
        port = parts.port or RTSP_PORT
    except ValueError:
        port = RTSP_PORT
    return parts.hostname or urlsplit(frigate_url).hostname or '', port


def stream_url(host, port, name, username='', password=''):
    login = ''
    if username:
        login = '{}:{}@'.format(quote(username, safe=''), quote(password, safe=''))
    if ':' in host:
        host = '[{}]'.format(host)
    return 'rtsp://{}{}:{}/{}'.format(login, host, port, quote(name, safe=''))


def check_stream(host, port, name, username='', password='', timeout=CHECK_TIMEOUT):
    """Fragt den Stream an, ohne ihn abzuspielen. Wirft StreamError."""
    request = ['DESCRIBE {} RTSP/1.0'.format(stream_url(host, port, name)),
               'CSeq: 1', 'Accept: application/sdp', 'User-Agent: Kodi']
    if username:
        login = '{}:{}'.format(username, password).encode('utf-8')
        request.append('Authorization: Basic ' + base64.b64encode(login).decode('ascii'))
    try:
        with socket.create_connection((host, port), min(4, timeout)) as connection:
            connection.settimeout(timeout)
            connection.sendall(('\r\n'.join(request) + '\r\n\r\n').encode('utf-8'))
            answer = connection.recv(4096).decode('latin-1')
    except (OSError, UnicodeError) as error:
        raise StreamError(StreamError.OFFLINE, str(error))
    status = answer.split(' ')[1] if answer.startswith('RTSP/') else ''
    if status == '200':
        return
    if status == '401':
        raise StreamError(StreamError.AUTH)
    if status:
        raise StreamError(StreamError.MISSING, status)
    raise StreamError(StreamError.OFFLINE, 'closed')


class Memory:
    """Merkt sich die laufende Wiedergabe und stellt sie wieder her."""

    def __init__(self, target, playlist, position, seconds, live_tv, paused, fullscreen):
        self.target = target
        self.playlist = playlist        # (Nummer, Einträge) oder None
        self.position = position
        self.seconds = seconds
        self.live_tv = live_tv
        self.paused = paused
        self.fullscreen = fullscreen
        self._tries = {}

    @classmethod
    def take(cls, ignore_pause):
        """Momentaufnahme oder None, wenn nichts läuft."""
        players = kodi.rpc('Player.GetActivePlayers').get('result') or []
        players = [player for player in players if player.get('type') in ('video', 'audio')]
        if not players:
            return None
        number = players[0]['playerid']
        state = kodi.rpc('Player.GetProperties', {
            'playerid': number,
            'properties': ['time', 'playlistid', 'position', 'live']}).get('result') or {}
        item = (kodi.rpc('Player.GetItem', {
            'playerid': number, 'properties': ['file']}).get('result') or {}).get('item') or {}
        target = _address(item)
        if not target:
            return None

        playlist, playlist_id = None, state.get('playlistid', -1)
        if playlist_id >= 0:
            entries = (kodi.rpc('Playlist.GetItems', {
                'playlistid': playlist_id,
                'properties': ['file']}).get('result') or {}).get('items') or []
            entries = [_address(entry) for entry in entries]
            # Eine Liste mit einem Eintrag ist nur der laufende Film selbst
            if len(entries) > 1 and all(entries):
                playlist = (playlist_id, entries)

        clock = state.get('time') or {}
        seconds = (clock.get('hours', 0) * 3600 + clock.get('minutes', 0) * 60
                   + clock.get('seconds', 0) + clock.get('milliseconds', 0) / 1000.0)
        return cls(
            target, playlist, max(0, state.get('position', 0)), seconds,
            'channelid' in target or bool(state.get('live')),
            xbmc.getCondVisibility('Player.Paused') and not ignore_pause,
            xbmc.getCondVisibility('VideoPlayer.IsFullscreen'))

    def restore(self):
        if self.playlist:
            number, entries = self.playlist
            kodi.rpc('Playlist.Clear', {'playlistid': number})
            kodi.rpc('Playlist.Add', {'playlistid': number, 'item': entries})
            answer = kodi.rpc('Player.Open', {
                'item': {'playlistid': number, 'position': self.position}})
        else:
            request = {'item': self.target}
            if self.seconds > 1 and not self.live_tv:
                whole = int(self.seconds)
                request['options'] = {'resume': {
                    'hours': whole // 3600, 'minutes': whole // 60 % 60,
                    'seconds': whole % 60,
                    'milliseconds': int(self.seconds * 1000) % 1000}}
            answer = kodi.rpc('Player.Open', request)
        if 'error' in answer:
            kodi.log('Fortsetzen abgelehnt: {}'.format(answer['error']), xbmc.LOGWARNING)
            return False
        return True

    def settle(self, player, age):
        """Stellt Stelle, Pause und Fenster wieder her, ein Schritt je Aufruf.

        Kodi verschluckt Befehle kurz nach dem Start gern. Deshalb wird jeder
        Schritt nachgeprüft und höchstens dreimal versucht.
        age: Sekunden, seit das Bild wieder läuft. Rückgabe: ob alles stimmt.
        """
        offset = player.getTime() - self.seconds
        if (not self.live_tv and not -4 < offset < age + 8 and self._may_try('seek')):
            player.seekTime(self.seconds)
            return False
        if (self.paused and not xbmc.getCondVisibility('Player.Paused')
                and self._may_try('pause')):
            kodi.toggle_pause()
            return False
        if not self.fullscreen:
            # Lief das Video vorher nur im Hintergrund, soll es dorthin zurück
            if age < 1.5:
                return False
            if (xbmc.getCondVisibility('VideoPlayer.IsFullscreen')
                    and self._may_try('window')):
                xbmc.executebuiltin('Action(FullScreen)')
                return False
        return True

    def _may_try(self, step):
        self._tries[step] = self._tries.get(step, 0) + 1
        return self._tries[step] <= 3


def _address(item):
    """Womit Kodi einen Eintrag wieder öffnen kann."""
    identifier, kind = item.get('id'), item.get('type')
    if identifier and kind in LIBRARY_KEYS:
        return {LIBRARY_KEYS[kind]: identifier}
    if identifier and kind == 'channel':
        return {'channelid': identifier}
    return {'file': item['file']} if item.get('file') else None


class _Check(threading.Thread):
    def __init__(self, arguments):
        super().__init__(name='frigate-live-check', daemon=True)
        self._arguments = arguments
        self.error = None

    def run(self):
        try:
            # Kodi beendet Dienste nach 5 Sekunden, deshalb nicht länger warten
            check_stream(*self._arguments, timeout=4)
        except StreamError as error:
            self.error = error


class _Player(xbmc.Player):
    def __init__(self):
        super().__init__()
        self.failed = False
        self.ended = False
        self.stopped = False
        self.started_at = None

    def onPlayBackEnded(self):  # pylint: disable=invalid-name
        self.ended = True

    def onPlayBackStopped(self):  # pylint: disable=invalid-name
        self.stopped = True

    def onAVStarted(self):  # pylint: disable=invalid-name
        self.ended = self.stopped = False
        self.started_at = time.monotonic()

    def onPlayBackError(self):  # pylint: disable=invalid-name
        self.failed = True


class LiveView:
    """Zustandsautomat, den der Dienst regelmäßig mit tick() antreibt."""

    def __init__(self, overlay, on_unavailable, cover):
        """cover: liefert, ob Ereignisliste oder Übersicht offen ist und den Film anhielt."""
        self._overlay = overlay
        self._cover = cover
        self._on_unavailable = on_unavailable
        self._player = _Player()
        self._state = IDLE
        self._since = 0
        self._check = None
        self._memory = None
        self._url = ''
        self._title = ''
        self._wanted = None
        self._switching = False
        self._before = IDLE
        self._lost_at = None
        self._silent_since = None
        self._next_step = 0
        self._serial = 0        # zählt Livebilder
        self._clip = None       # Kennung der Aufnahme, None beim Livebild
        self._clip_result = ''
        self.camera = None

    @property
    def busy(self):
        return self._state in (CHECKING, STARTING, PLAYING)

    @property
    def on_screen(self):
        """(Kamera, Titel), deren Livebild gerade zu sehen ist, sonst None."""
        if self._clip is None and (self._state == PLAYING or (
                self._state == CHECKING and self._before == PLAYING)):
            return self.camera, self._title
        return None

    def report(self):
        """Stand für Ereignisliste und Übersicht, die als eigene Skripte laufen."""
        # Solange nur geprüft wird, läuft noch das, was vorher lief
        live = self._clip is None and (self._state in (STARTING, PLAYING) or (
            self._state == CHECKING and self._before == PLAYING))
        return {'live': self._serial if live else 0,
                'camera': self.camera if live else '',
                'clip': self._clip or '', 'result': self._clip_result}

    @property
    def clip_running(self):
        return self._clip is not None and self._state in (STARTING, PLAYING)

    def _enter(self, state):
        self._state = state
        self._since = time.monotonic()

    def open(self, camera, title, address, name, username, password):
        """Öffnet eine Kamera. Läuft schon ein Livebild, wird umgeschaltet."""
        if self._state not in (IDLE, PLAYING, HOLDING):
            return
        self._before = self._state
        self._switching = self._state != IDLE
        if not self._switching:
            self.camera = camera
        self._wanted = (camera, title, stream_url(
            address[0], address[1], name, username, password))
        self._check = _Check((address[0], address[1], name, username, password))
        self._check.start()
        self._enter(CHECKING)
        kodi.notify(title, kodi.text(30440), seconds=3)

    def play_clip(self, serial, title, path):
        """Spielt eine geladene Aufnahme, danach wartet die Ereignisliste."""
        if self._state not in (IDLE, PLAYING, HOLDING):
            self._clip, self._clip_result = serial, FAILED
            return
        if self._state == IDLE:
            self._remember()
        self._clip, self._clip_result = serial, ''
        self.camera, self._title, self._url = None, title, path
        self._start('')

    def release(self):
        """Die Ereignisliste ist geschlossen: zurück zum Film."""
        if self._state == HOLDING:
            self._go_back()

    def _remember(self):
        paused_by_us = self._overlay.release_player()
        self._memory = Memory.take(
            ignore_pause=paused_by_us or bool(self._cover().get('paused')))

    def close(self):
        """Livebild beenden und zurück zum Film."""
        if self._state == CHECKING and not self._switching:
            self._reset()
        elif self.busy and self._clip is not None:
            self._hold(STOPPED)
        elif self.busy:
            self._go_back()

    def _hold(self, result):
        self._clip_result = result
        self._overlay.live_running = False
        if self._player.isPlaying():
            kodi.stop_player()
        self._lost_at = None
        self._enter(HOLDING)

    def tick(self):
        if self._state == IDLE:
            return
        waited = time.monotonic() - self._since
        if self._state == CHECKING:
            self._tick_checking()
        elif self._state == STARTING:
            if self._is_live_playing():
                if xbmc.getCondVisibility('VideoPlayer.IsFullscreen'):
                    self._lost_at = None
                    self._enter(PLAYING)
                elif waited > 5:
                    xbmc.executebuiltin('ActivateWindow(fullscreenvideo)')
            elif (self._clip is not None and self._player.ended
                  and self._player.started_at is not None):
                self._hold(ENDED)       # so kurz, dass sie schon vorbei ist
            elif self._player.failed or waited > START_TIMEOUT:
                if self._clip is not None:
                    kodi.log('Aufnahme ließ sich nicht abspielen', xbmc.LOGWARNING)
                    self._hold(FAILED)
                    return
                kodi.log('Livebild ließ sich nicht starten', xbmc.LOGWARNING)
                camera, title = self.camera, self._title
                self._go_back()
                if self._memory is None:
                    self._on_unavailable(camera, title, StreamError.OFFLINE)
                else:
                    kodi.notify(title, kodi.text(30441), True)
        elif self._state == PLAYING:
            self._tick_playing()
        elif self._state == RETURNING:
            self._tick_returning(waited)
        elif self._state == HOLDING:
            if self._player.isPlaying() and not self._is_live_playing():
                self._memory = None     # inzwischen läuft etwas anderes
                self._reset()
            elif waited > LIST_GONE_AFTER and not self._cover():
                self._go_back()

    def _tick_checking(self):
        if self._check.is_alive():
            return
        error = self._check.error
        if error is not None:
            kodi.log('Livestream nicht verfügbar: {}'.format(error), xbmc.LOGWARNING)
            camera, title, _ = self._wanted
            if self._switching:
                self._check = None
                self._enter(self._before)   # was bisher lief, läuft weiter
            else:
                self._reset()
            self._on_unavailable(camera, title, error.reason)
            return
        # Erst jetzt den Film unterbrechen. Beim Umschalten ist er bereits
        # gemerkt, da darf das Livebild ihn nicht überschreiben.
        if not self._switching:
            self._remember()
        self.camera, self._title, self._url = self._wanted
        if self._clip is not None and not self._clip_result:
            self._clip_result = REPLACED
        self._clip = None
        self._serial += 1
        self._start('video/rtsp')

    def _start(self, mime_type):
        if xbmc.getCondVisibility('Window.IsActive(videoosd)'):
            xbmc.executebuiltin('Dialog.Close(videoosd)')
        self._overlay.live_running = True
        self._overlay.hide()
        self._player.failed = self._player.ended = self._player.stopped = False
        self._player.started_at = None
        item = xbmcgui.ListItem(self._title, path=self._url)
        if mime_type:
            item.setMimeType(mime_type)
        item.setContentLookup(False)
        if hasattr(item, 'getVideoInfoTag') and hasattr(item.getVideoInfoTag(), 'setTitle'):
            item.getVideoInfoTag().setTitle(self._title)
        else:
            item.setInfo('video', {'title': self._title})
        # Als einziger Eintrag der Wiedergabeliste, sonst startet Kodi nach dem
        # Ende oder einem Abbruch von selbst den Film, der noch darin steht, und
        # zwar von vorn.
        playlist = xbmc.PlayList(xbmc.PLAYLIST_VIDEO)
        playlist.clear()
        playlist.add(self._url, item)
        self._player.play(playlist, windowed=False)
        self._silent_since = None
        self._enter(STARTING)

    def _tick_playing(self):
        if not self._player.isPlaying():
            # Ob beendet oder abgebrochen, meldet Kodi manchmal etwas später
            if self._silent_since is None:
                self._silent_since = time.monotonic()
            late = time.monotonic() - self._silent_since > 0.4
            if self._clip is None:
                if self._player.ended:
                    kodi.log('Livestream abgebrochen', xbmc.LOGWARNING)
                    kodi.notify(self._title, kodi.text(30445), True)
                if self._player.ended or self._player.stopped or late:
                    self._go_back()
            elif self._player.ended:
                self._hold(ENDED)
            elif late:
                self._hold(STOPPED)
            return
        self._silent_since = None
        if not self._is_live_playing():
            # Jemand hat inzwischen etwas anderes gestartet, das hat Vorrang
            self._clip_result = REPLACED
            self._memory = None
            self._reset()
            return
        if xbmc.getCondVisibility('VideoPlayer.IsFullscreen'):
            self._lost_at = None
        elif self._lost_at is None:
            self._lost_at = time.monotonic()
        elif time.monotonic() - self._lost_at > LEFT_FULLSCREEN_AFTER:
            # „Zurück“ gedrückt: das Livebild soll nicht im Hintergrund laufen
            self.close()

    def _tick_returning(self, waited):
        now = time.monotonic()
        started = self._player.started_at
        if waited > RETURN_TIMEOUT:
            kodi.log('Voriges Video ließ sich nicht fortsetzen', xbmc.LOGWARNING)
        elif started is None or self._is_live_playing() or now < self._next_step:
            return
        else:
            self._next_step = now + 0.6
            try:
                if not self._memory.settle(self._player, now - started):
                    return
            except RuntimeError:
                return  # Wiedergabe noch nicht bereit
        self._memory = None
        self._reset()

    def _go_back(self):
        self._overlay.live_running = False
        self._player.started_at = None
        self._next_step = 0
        if self._memory is not None and self._memory.restore():
            self._enter(RETURNING)
            return
        if self._memory is not None:
            kodi.notify(self._title, kodi.text(30442), True)
        self._memory = None
        if self._player.isPlaying():
            kodi.stop_player()
        self._reset()

    def _reset(self):
        self._overlay.live_running = False
        self._check = None
        self._switching = False
        self._lost_at = None
        self.camera = None
        self._enter(IDLE)

    def _is_live_playing(self):
        try:
            playing = self._player.getPlayingFile()
        except RuntimeError:
            return False
        # Kodi kann Zugangsdaten in der Adresse umschreiben
        return playing.split('@')[-1].split('://')[-1] == self._url.split('@')[-1].split('://')[-1]
