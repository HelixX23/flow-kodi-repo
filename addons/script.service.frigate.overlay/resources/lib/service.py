# -*- coding: utf-8 -*-
"""Hintergrunddienst: nimmt Frigate-Ereignisse entgegen und steuert das Overlay."""
import json
import time

import xbmc

from . import archive, kodi, live, screen
from .client import FrigateError, camera_names, live_stream, pretty
from .overlay import Overlay
from .ptz import PtzControl
from .push import PushChannel
from .rules import longest_presence
from .tracker import EventTracker

# So lange darf Frigate wortlos fehlen, etwa während das Netzwerk beim
# Einschalten noch hochfährt.
QUIET_FAILURE_SECONDS = 60
MAX_BACKOFF = 60
CONFIG_REFRESH_SECONDS = 1800
# Mit Sofortmeldungen ist die Abfrage nur noch ein Sicherheitsnetz
POLL_WITH_PUSH = 20
WAITING_CHECK_SECONDS = 1.0
IN_FILM = 'Window.IsActive(fullscreenvideo) | Window.IsActive(visualisation)'


class Monitor(xbmc.Monitor):
    def __init__(self):
        super().__init__()
        self.settings_changed = False
        self.commands = []

    def onSettingsChanged(self):  # pylint: disable=invalid-name
        self.settings_changed = True

    def onNotification(self, sender, method, data):  # pylint: disable=invalid-name
        if sender != kodi.ADDON_ID or not method.startswith('Other.'):
            return
        try:
            payload = json.loads(data) if data else {}
        except ValueError:
            payload = {}
        self.commands.append((method[len('Other.'):],
                              payload if isinstance(payload, dict) else {}))


class Service:
    def __init__(self):
        self._monitor = Monitor()
        self._settings = kodi.Settings()
        self._rules = self._settings.rules()
        self._client = self._new_client()
        self._tracker = EventTracker(self._settings.event_filter())
        self._overlay = Overlay(
            self._client, self._settings, self._monitor.abortRequested)
        self._live = live.LiveView(self._overlay, self._live_unavailable,
                                   lambda: screen.ask(screen.EVENTS))
        self._ptz = PtzControl()
        self._told_player = None
        screen.tell(screen.EVENTS, None)
        archive.sweep(kodi.recordings_folder(), 3600)
        self._push = None
        self._next_poll = 0
        self._clock = None
        self._waiting = {}
        self._waiting_check = 0
        self._running = {}
        self._forget_config()
        self._forget_errors()

    def _new_client(self):
        return self._settings.client() if self._settings.url else None

    def _forget_config(self):
        self._names = {}
        self._streams = {}
        self._config_at = 0

    def _forget_errors(self):
        self._failures = 0
        self._failing_since = None
        self._reported = None

    def run(self):
        kodi.log('Dienst gestartet')
        if not self._settings.url:
            kodi.notify(kodi.addon().getAddonInfo('name'), kodi.text(30420))
        self._start_push()
        try:
            while not self._monitor.abortRequested():
                if self._monitor.settings_changed:
                    self._monitor.settings_changed = False
                    self._reload()
                while self._monitor.commands:
                    self._execute(*self._monitor.commands.pop(0))
                while self._overlay.clicks:
                    self._clicked(*self._overlay.clicks.popleft())
                if self._client and self._settings.enabled:
                    self._watch()
                self._live.tick()
                self._offer_steering()
                self._tell_player()
                if self._monitor.waitForAbort(0.1):
                    break
        finally:
            self._ptz.halt()
            self._stop_push(wait=True)
            self._overlay.stop()
            kodi.log('Dienst beendet')

    def _reload(self):
        before = self._settings
        self._settings = kodi.Settings()
        self._rules = self._settings.rules()
        reconnect = self._settings.connection() != before.connection()
        if reconnect:
            self._client = self._new_client()
            self._forget_config()
            self._forget_errors()
        if (reconnect or self._settings.push != before.push
                or self._settings.enabled != before.enabled):
            self._start_push()
        if not self._settings.enabled:
            self._overlay.hide()
        self._tracker.set_filter(self._settings.event_filter())
        self._waiting = {}
        self._overlay.configure(self._client, self._settings)
        self._next_poll = 0

    # -- Sofortmeldungen -----------------------------------------------------

    def _start_push(self):
        self._stop_push()
        if self._client and self._settings.enabled and self._settings.push:
            self._push = PushChannel(self._client, kodi.log)
            self._push.start()

    def _stop_push(self, wait=False):
        if self._push is not None:
            self._push.stop()
            if wait:
                self._push.join(1.5)
            self._push = None

    # -- Ereignisse ----------------------------------------------------------

    def _watch(self):
        now = time.monotonic()
        push = self._push
        pushed = push is not None and push.connected
        if pushed and push.resync:
            push.resync = False
            self._next_poll = 0
        elif (not pushed and not self._failures
              and self._next_poll - now > self._settings.poll_seconds):
            self._next_poll = 0     # Kanal ausgefallen, wieder normal abfragen
        if now >= self._next_poll:
            pause = self._poll(POLL_WITH_PUSH if pushed else self._settings.poll_seconds)
            self._next_poll = time.monotonic() + pause
        if push is not None:
            for item in push.take():
                self._handle(*self._tracker.push(item, self._server_now()))
        if self._waiting and now >= self._waiting_check:
            self._waiting_check = now + WAITING_CHECK_SECONDS
            self._check_waiting()

    def _poll(self, pause):
        """Fragt einmal ab und liefert die Pause bis zum nächsten Mal."""
        settings = self._settings
        try:
            self._refresh_config()
            server_now, items = self._client.reviews(
                settings.cameras, settings.alerts_only)
        except FrigateError as error:
            return self._failed(error)
        if self._failures:
            kodi.log('Verbindung zu Frigate steht wieder')
        self._forget_errors()
        # Die Kopfzeile kennt nur ganze Sekunden, im Mittel fehlt eine halbe
        self._clock = (server_now + 0.5 - time.monotonic()) if server_now else None
        self._handle(*self._tracker.update(items, server_now))
        return pause

    def _server_now(self):
        """Aktuelle Zeit auf dem Frigate-Rechner."""
        if self._clock is None:
            return time.time()
        return self._clock + time.monotonic()

    def _handle(self, fresh, running):
        self._running = running
        for segment in running.values():
            if segment.id in self._waiting:
                self._waiting[segment.id] = segment
        self._overlay.sync(running, self._caption)
        for segment in fresh:
            if self._rules.look(segment.camera).min_seconds > 0:
                self._waiting[segment.id] = segment
                self._waiting_check = 0
            else:
                self._show(segment)

    def _check_waiting(self):
        """Zeigt zurückgestellte Ereignisse, sobald sie lange genug dauern."""
        now = self._server_now()
        for segment in list(self._waiting.values()):
            needed = self._rules.look(segment.camera).min_seconds
            if segment.start is not None and now - segment.start < needed:
                continue
            try:
                objects = [self._client.event(number) for number in segment.objects[-5:]]
            except FrigateError:
                return
            objects = [item for item in objects if item]
            current = self._running.get(segment.camera)
            over = current is None or current.id != segment.id
            # Speichert Frigate zu dem Objekt nichts, lässt sich die Dauer
            # nicht beurteilen. Dann lieber zeigen als etwas verpassen.
            if not objects or longest_presence(objects, now) >= needed:
                del self._waiting[segment.id]
                self._show(segment)
            elif over:
                del self._waiting[segment.id]
                kodi.log('Ereignis auf {} war kürzer als {} s'.format(
                    segment.camera, needed))

    def _show(self, segment):
        clock = time.localtime()
        look = self._rules.decide(segment, clock.tm_hour * 60 + clock.tm_min)
        if look is None:
            result = ' (Ruhezeit)'
        elif screen.ask(screen.EVENTS).get('visible'):
            result = ' (Ereignisliste ist offen)'
        elif self._live.busy and self._live.camera == segment.camera:
            result = ' (Livebild läuft bereits)'
        elif self._overlay.show_event(segment, self._caption(segment), look):
            result = ''
        else:
            result = ' (unterdrückt)'
        kodi.log('Ereignis {} auf {}: {}{}'.format(
            segment.severity, segment.camera, ', '.join(segment.labels) or '-', result))

    def _refresh_config(self):
        now = time.monotonic()
        if self._names and now - self._config_at < CONFIG_REFRESH_SECONDS:
            return
        config = self._client.config()
        self._names = camera_names(config)
        self._streams = {name: live_stream(config, name) for name in self._names}
        self._config_at = now

    def _failed(self, error):
        now = time.monotonic()
        self._failures += 1
        if self._failing_since is None:
            self._failing_since = now
            kodi.log('Frigate-Abfrage fehlgeschlagen: {}'.format(error), xbmc.LOGWARNING)
        patient = (error.reason == FrigateError.UNREACHABLE
                   and now - self._failing_since < QUIET_FAILURE_SECONDS)
        if not patient and self._reported != error.reason:
            self._reported = error.reason
            kodi.notify(kodi.addon().getAddonInfo('name'), kodi.error_text(error), True)
        # Falsche Zugangsdaten nicht im Sekundentakt wiederholen, Frigate
        # sperrt sonst die Anmeldung.
        if error.reason == FrigateError.AUTH:
            return MAX_BACKOFF
        return min(MAX_BACKOFF, self._settings.poll_seconds * 2 ** min(self._failures, 5))

    def _caption(self, segment):
        what = ', '.join(segment.names) or ', '.join(
            kodi.label_text(label) for label in segment.labels)
        name = self._title(segment.camera)
        return '{} · {}'.format(name, what) if what else name

    def _title(self, camera):
        return self._names.get(camera) or pretty(camera)

    def _offer_steering(self):
        """Menü im Livebild, bei drehbaren Kameras auch Schwenken und Zoomen."""
        wanted = self._client is not None and self._live.busy
        self._ptz.update(self._client, self._live.camera if wanted else None,
                         self._live.on_screen if wanted else None, self._settings.ptz)

    def _tell_player(self):
        """Hält die Ereignisliste auf dem Laufenden."""
        state = self._live.report()
        if state != self._told_player:
            self._told_player = state
            screen.tell(screen.PLAYER, state)

    # -- Befehle aus dem Menü, von Tasten oder aus der Hausautomation ----------

    def _execute(self, command, data):
        if command == 'hide':
            self._overlay.hide()
        elif command == 'leave_live' and data.get('camera') == self._live.camera:
            self._live.close()
        elif command == 'clip' and data.get('path'):
            self._live.play_clip(str(data.get('serial')), str(data.get('title') or ''),
                                 str(data['path']))
        elif command == 'clip_stop':
            state = self._live.report()
            if state['clip'] == data.get('serial') and not state['result']:
                self._live.close()
        elif command == 'events_closed':
            self._live.release()
        elif command == 'tile_open':
            self._open_tile()
        elif command == 'tile_close':
            self._close_tile()
        elif command == 'tile_click' and data.get('camera'):
            self._clicked(data.get('wish'), str(data['camera']))
        elif command == 'live' and self._client:
            self._toggle_live(str(data.get('camera') or ''))
        elif command == 'show' and self._client and data.get('camera'):
            camera = str(data['camera'])
            look = self._rules.look(camera)
            try:
                duration = max(3, min(3600, int(data.get('duration'))))
            except (TypeError, ValueError):
                duration = look.duration
            caption = str(data.get('title') or self._title(camera))
            self._overlay.show_manual(camera, caption, look._replace(duration=duration))

    def _toggle_live(self, camera):
        """Eine Taste für alles: öffnen, und beim zweiten Druck zurück."""
        if self._overlay.is_large():
            self._overlay.hide()
            return
        camera = camera or self._overlay.top_camera()
        if self._live.busy and camera in (None, self._live.camera):
            self._live.close()
            return
        if not camera:
            xbmc.executebuiltin('RunScript({},live)'.format(kodi.ADDON_ID))
            return
        self._open_camera(camera)

    def _open_tile(self):
        """OK oder Menütaste, während eine Kachel sichtbar ist."""
        if self._overlay.top_camera():
            self._toggle_live('')
        # Die Kachel verschwand im selben Augenblick: Die Taste soll dann tun,
        # was sie sonst auch tut.
        elif xbmc.getCondVisibility(IN_FILM):
            xbmc.executebuiltin('Action(OSD)')
        else:
            xbmc.executebuiltin('Action(ContextMenu)')

    def _close_tile(self):
        """Zurück, während eine Kachel sichtbar ist."""
        if self._overlay.top_camera():
            self._overlay.hide()
        elif xbmc.getCondVisibility(IN_FILM):
            xbmc.executebuiltin('Action(FullScreen)')
        else:
            xbmc.executebuiltin('Action(Back)')

    def _clicked(self, wish, camera):
        if wish == 'close' or self._overlay.is_large():
            self._overlay.close_tile(camera)
        else:
            self._open_camera(camera)

    def _open_camera(self, camera):
        title = self._title(camera)
        if self._settings.live_as_picture:
            self._overlay.show_large(camera, title)
            return
        try:
            self._refresh_config()
        except FrigateError as error:
            kodi.notify(title, kodi.error_text(error), True)
            return
        stream = self._streams.get(camera)
        if not stream:
            self._live_unavailable(camera, title, live.StreamError.MISSING)
            return
        settings = self._settings
        self._live.open(
            camera, title, live.stream_address(settings.url, settings.live_address),
            stream, settings.live_username, settings.live_password)

    def _live_unavailable(self, camera, title, reason):
        """Ohne Livestream gibt es wenigstens ein großes Bild."""
        texts = {live.StreamError.AUTH: 30444, live.StreamError.MISSING: 30443}
        kodi.notify(title, kodi.text(texts.get(reason, 30441)), True)
        self._overlay.show_large(camera, title)


def main():
    Service().run()
