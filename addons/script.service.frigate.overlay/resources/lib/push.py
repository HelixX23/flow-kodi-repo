# -*- coding: utf-8 -*-
"""Empfängt Ereignisse in dem Moment, in dem Frigate sie meldet.

Der Kanal ist eine Beschleunigung, keine Voraussetzung: Solange er steht,
fragt der Dienst nur noch selten nach. Fällt er aus oder lässt ihn ein
Reverse-Proxy nicht durch, gilt wieder die normale Abfrage.
"""
import json
import threading
import time
from collections import deque

from .client import FrigateError

PING_AFTER = 45
DEAD_AFTER = 120
FIRST_RETRY = 5
MAX_RETRY = 300


class PushChannel(threading.Thread):
    def __init__(self, client, log):
        super().__init__(name='frigate-push', daemon=True)
        self._client = client
        self._log = log
        self._stopping = threading.Event()
        self._queue = deque(maxlen=200)
        self._failed = False
        self.connected = False
        # Wird bei jedem Verbinden gesetzt: Was in der Lücke passiert ist, muss
        # der Dienst einmal abfragen.
        self.resync = False

    def run(self):
        pause = FIRST_RETRY
        while not self._stopping.is_set():
            begun = time.monotonic()
            try:
                self._listen()
            except (FrigateError, OSError, ValueError) as error:
                if not self._stopping.is_set() and not self._failed:
                    self._failed = True
                    self._log('Sofortmeldungen nicht verfügbar, es wird abgefragt: '
                              '{}'.format(error))
            self.connected = False
            if time.monotonic() - begun > 60:
                pause = FIRST_RETRY
            self._stopping.wait(pause)
            pause = min(MAX_RETRY, pause * 2)

    def _listen(self):
        socket = self._client.open_websocket('/ws')
        try:
            self.resync = True
            self.connected = True
            self._failed = False
            self._log('Sofortmeldungen verbunden')
            pinged = time.monotonic()
            while not self._stopping.is_set():
                message = socket.receive(1.0)
                if message is not None:
                    self._accept(message)
                now = time.monotonic()
                if now - socket.last_received > DEAD_AFTER:
                    raise OSError('no answer')
                if now - pinged > PING_AFTER:
                    pinged = now
                    socket.ping()
        finally:
            self.connected = False
            socket.close()

    def _accept(self, message):
        # Über den Kanal läuft viel anderes, deshalb erst grob vorsortieren
        if b'"reviews"' not in message[:400]:
            return
        try:
            envelope = json.loads(message.decode('utf-8'))
            if envelope.get('topic') != 'reviews':
                return
            payload = envelope.get('payload')
            if isinstance(payload, str):
                payload = json.loads(payload)
            self._queue.append(payload['after'])
        except (ValueError, KeyError, TypeError, AttributeError):
            return

    def take(self):
        """Alle seit dem letzten Aufruf gemeldeten Ereignisse."""
        items = []
        while self._queue:
            items.append(self._queue.popleft())
        return items

    def stop(self):
        self._stopping.set()
