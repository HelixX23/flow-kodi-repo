# -*- coding: utf-8 -*-
"""Bewegt eine drehbare Kamera über Frigate, ohne Kodi-Abhängigkeit.

Frigate kennt nur „losfahren“ und „anhalten“. Kodi meldet dagegen nur, dass
eine Taste gedrückt ist, aber nie, dass sie losgelassen wurde. Der Motor läuft
deshalb in einem eigenen Thread und hält an, sobald keine Meldung mehr kommt.
Das klappt auch, wenn der Rest des Addons gerade auf das Netzwerk wartet.
"""
import json
import threading
import time
from collections import deque, namedtuple

from .client import FrigateError

UP, DOWN, LEFT, RIGHT = 'MOVE_UP', 'MOVE_DOWN', 'MOVE_LEFT', 'MOVE_RIGHT'
ZOOM_IN, ZOOM_OUT = 'ZOOM_IN', 'ZOOM_OUT'
STOP = 'STOP'

# Ein kurzer Tipp bewegt die Kamera so lange
TAP_SECONDS = 0.3
# Bei gehaltener Taste: so lange nach der letzten Meldung wird angehalten.
# Fernbedienungen wiederholen unterschiedlich schnell.
RELEASE_SECONDS = 0.4
# Kommt danach noch einmal dieselbe Taste, zählt sie als neuer Tipp
REPEAT_WINDOW = 0.9
# Sicherheitsnetz, falls eine Taste „hängt“
LONGEST_MOVE = 20.0

QUICK_RETRY, SLOW_RETRY = 0.2, 2.0
ASK_TIMES = 4

Abilities = namedtuple('Abilities', 'move zoom presets')
NOTHING = Abilities(False, False, ())


def read_abilities(info):
    """Wertet die Auskunft von /api/<kamera>/ptz/info aus."""
    if not isinstance(info, dict):
        return NOTHING
    features = info.get('features') or ()
    presets = tuple(str(name) for name in info.get('presets') or ())
    return Abilities('pt' in features, 'zoom' in features, presets)


class Pressure:
    """Übersetzt Tastenmeldungen in die Frage: Soll sich gerade etwas bewegen?"""

    def __init__(self):
        self.command = None
        self._first = 0
        self._last = 0
        self._count = 0

    def press(self, command, now):
        if command == self.command and now - self._last < REPEAT_WINDOW:
            self._count += 1
        else:
            self.command = command
            self._count = 1
        if self._count == 1 or now - self._last > RELEASE_SECONDS:
            self._first = now       # neue Bewegung, nicht die Fortsetzung
        self._last = now

    def wanted(self, now):
        """Aktuell gewünschte Bewegung oder None."""
        if self.command is None:
            return None
        allowance = TAP_SECONDS if self._count == 1 else RELEASE_SECONDS
        if now - self._last >= allowance or now - self._first >= LONGEST_MOVE:
            # Der Zähler bleibt stehen: Die erste Wiederholung einer
            # gehaltenen Taste kommt oft erst nach einer halben Sekunde.
            return None
        return self.command


class Inquiry(threading.Thread):
    """Fragt Frigate, was eine Kamera kann.

    Beim ersten Mal meldet Frigate sich dafür erst bei der Kamera an. Das kann
    länger dauern, als das Addon auf eine Antwort wartet, deshalb mehrmals.
    """

    def __init__(self, client, camera, log):
        super().__init__(name='frigate-ptz-inquiry', daemon=True)
        self._client = client
        self._log = log
        self._stopping = threading.Event()
        self.camera = camera
        self.abilities = None       # None, solange die Antwort aussteht

    def stop(self):
        self._stopping.set()

    def run(self):
        abilities = NOTHING
        for attempt in range(ASK_TIMES):
            try:
                abilities = read_abilities(self._client.ptz_info(self.camera))
                break
            except FrigateError as error:
                self._log('Kamerasteuerung für {}: {}'.format(self.camera, error))
                if (error.reason != FrigateError.UNREACHABLE
                        or self._stopping.wait(attempt + 1)):
                    break
        self._client.close()
        self.abilities = abilities


class PtzMotor(threading.Thread):
    def __init__(self, client, camera, log):
        super().__init__(name='frigate-ptz', daemon=True)
        self._client = client
        self._camera = camera
        self._log = log
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._pressure = Pressure()
        self._orders = deque(maxlen=5)
        self._moving = None
        self._stopped_at = 0
        self._uncertain = False
        self.broken = False

    # -- Aufrufe aus der Oberfläche --------------------------------------------

    def press(self, command):
        with self._lock:
            self._pressure.press(command, time.monotonic())

    def go_to(self, preset):
        self._orders.append('preset_' + preset)

    def stop(self):
        self._stopping.set()

    # -- eigener Thread --------------------------------------------------------

    def run(self):
        pause = QUICK_RETRY
        while not self._stopping.is_set():
            try:
                self._drive()
                pause = QUICK_RETRY
            except (FrigateError, OSError, ValueError) as error:
                if not self.broken:
                    self.broken = True
                    self._log('Kamerasteuerung unterbrochen: {}'.format(error))
                self._stopping.wait(pause)
                pause = SLOW_RETRY
        if self._uncertain:
            self._last_stop()

    def _drive(self):
        channel = self._client.open_websocket('/ws')
        try:
            self.broken = False
            if self._uncertain:
                # Die Verbindung riss womöglich mitten in einer Bewegung ab.
                # Ob der letzte Befehl noch ankam, weiß niemand.
                self._send(channel, STOP)
            pinged = time.monotonic()
            while not self._stopping.is_set():
                self._step(channel)
                channel.receive(0.05)   # hält nebenbei den Kanal am Leben
                now = time.monotonic()
                if self._uncertain and not self._moving and now - self._stopped_at > 1:
                    self._uncertain = False     # der Stopp kam an
                if now - pinged > 45:
                    pinged = now
                    channel.ping()
            if self._uncertain:
                self._send(channel, STOP)
                channel.finish()
                self._uncertain = False
        finally:
            channel.close()

    def _last_stop(self):
        """Letzter Versuch, falls beim Verlassen keine Verbindung bestand."""
        try:
            channel = self._client.open_websocket('/ws')
            self._send(channel, STOP)
            channel.finish()
        except (FrigateError, OSError, ValueError) as error:
            self._log('Kamera ließ sich nicht anhalten: {}'.format(error))

    def _step(self, channel):
        with self._lock:
            wanted = self._pressure.wanted(time.monotonic())
        if wanted != self._moving:
            if self._moving:
                self._send(channel, STOP)
            if wanted:
                self._send(channel, wanted)
        while self._orders and not self._moving:
            self._send(channel, self._orders.popleft())

    def _send(self, channel, command):
        if command != STOP and not command.startswith('preset_'):
            self._uncertain = True      # ab jetzt muss sicher ein Stopp folgen
        channel.send_text(json.dumps(
            {'topic': '{}/ptz'.format(self._camera), 'payload': command, 'retain': False}))
        if command == STOP:
            self._moving = None
            self._stopped_at = time.monotonic()
        elif not command.startswith('preset_'):
            self._moving = command
