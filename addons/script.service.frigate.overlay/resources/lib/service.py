# -*- coding: utf-8 -*-
"""Hintergrunddienst: fragt Frigate ab und steuert das Overlay."""
import json
import time

import xbmc

from . import kodi
from .client import FrigateError, camera_names, pretty
from .overlay import Overlay
from .tracker import EventTracker

# So lange darf Frigate wortlos fehlen, etwa während das Netzwerk beim
# Einschalten noch hochfährt.
QUIET_FAILURE_SECONDS = 60
MAX_BACKOFF = 60
NAMES_REFRESH_SECONDS = 1800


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
        self._client = self._new_client()
        self._tracker = EventTracker(self._settings.event_filter())
        self._overlay = Overlay(
            self._client, self._settings, self._monitor.abortRequested)
        self._names = {}
        self._names_at = 0
        self._forget_errors()

    def _new_client(self):
        return self._settings.client() if self._settings.url else None

    def _forget_errors(self):
        self._failures = 0
        self._failing_since = None
        self._reported = None

    def run(self):
        kodi.log('Dienst gestartet')
        if not self._settings.url:
            kodi.notify(kodi.addon().getAddonInfo('name'), kodi.text(30420))
        try:
            next_poll = 0
            while not self._monitor.abortRequested():
                if self._monitor.settings_changed:
                    self._monitor.settings_changed = False
                    self._reload()
                    next_poll = 0
                while self._monitor.commands:
                    self._execute(*self._monitor.commands.pop(0))
                if (self._client and self._settings.enabled
                        and time.monotonic() >= next_poll):
                    next_poll = time.monotonic() + self._poll()
                if self._monitor.waitForAbort(0.25):
                    break
        finally:
            self._overlay.stop()
            kodi.log('Dienst beendet')

    def _reload(self):
        before = self._settings
        self._settings = kodi.Settings()
        if self._settings.connection() != before.connection():
            self._client = self._new_client()
            self._names = {}
            self._names_at = 0
            self._forget_errors()
        if not self._settings.enabled:
            self._overlay.hide()
        self._tracker.set_filter(self._settings.event_filter())
        self._overlay.configure(self._client, self._settings)

    # -- Abfrage -------------------------------------------------------------

    def _poll(self):
        """Fragt einmal ab und liefert die Pause bis zum nächsten Mal."""
        settings = self._settings
        try:
            self._refresh_names()
            server_now, items = self._client.reviews(
                settings.cameras, settings.alerts_only)
        except FrigateError as error:
            return self._failed(error)
        if self._failures:
            kodi.log('Verbindung zu Frigate steht wieder')
        self._forget_errors()

        fresh, running = self._tracker.update(items, server_now)
        self._overlay.sync(running, self._caption)
        for segment in fresh:
            shown = self._overlay.show_event(segment, self._caption(segment))
            kodi.log('Ereignis {} auf {}: {}{}'.format(
                segment.severity, segment.camera,
                ', '.join(segment.labels) or '-', '' if shown else ' (unterdrückt)'))
        return settings.poll_seconds

    def _refresh_names(self):
        now = time.monotonic()
        if self._names and now - self._names_at < NAMES_REFRESH_SECONDS:
            return
        self._names = camera_names(self._client.config())
        self._names_at = now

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

    # -- Befehle aus dem Menü, von Tasten oder aus der Hausautomation ----------

    def _execute(self, command, data):
        if command == 'hide':
            self._overlay.hide()
        elif command == 'show' and self._client and data.get('camera'):
            camera = str(data['camera'])
            try:
                duration = max(3, min(3600, int(data.get('duration'))))
            except (TypeError, ValueError):
                duration = self._settings.duration
            caption = str(data.get('title') or self._title(camera))
            self._overlay.show_manual(camera, caption, duration)


def main():
    Service().run()
