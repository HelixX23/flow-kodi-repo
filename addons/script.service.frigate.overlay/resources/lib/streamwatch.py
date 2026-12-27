# -*- coding: utf-8 -*-
"""Erkennt, ob im Livebild noch neue Bilder ankommen.

Kodi nennt zwar eine Bildrate, sie stammt aber vom Beginn des Streams und bleibt
stehen, wenn er hängt. Zwei andere Zeichen verraten, was wirklich ankommt:

- Das Bild ändert sich. Das ist der Beweis, doch nicht jedes Gerät lässt das Addon
  das Bild sehen, und eine Szene ganz ohne Bewegung ändert sich nicht.
- Die Abspielzeit rückt vor. Sie bleibt allerdings auch dann stehen, wenn Kodi auf
  Daten wartet und solange aus dem Vorrat weiterspielt. Danach holt sie auf.
"""
from collections import deque

WINDOW = 3.0            # über so viele Sekunden wird gemittelt
SILENT_AFTER = 3.0      # ab dann gilt der Stream als stehen geblieben
BLIND_AFTER = 10.0      # so lange, wenn nur die Abspielzeit Auskunft gibt
PATIENCE = 0.5          # Kodi rückt die Abspielzeit etwa alle 0,2 Sekunden vor
CONNECTED = 2.0         # nur Schritte der Uhr mit kleinerem Abstand gehören zusammen
CAUGHT_UP = 0.8         # so viel der Wartezeit muss die Uhr nachholen
SIGHT = 5               # ab so vielen Änderungen je WINDOW ist auf das Bild Verlass
STEADY = 0.9            # kleine Schwankungen sollen die Zahl nicht zappeln lassen
SLOW = 0.7
MOST_FPS = 240          # mehr ist eine Falschangabe des Streams

# Zustände
WAITING, RUNNING, STUTTERING, SILENT = 'waiting', 'running', 'stuttering', 'silent'


def read_fps(text):
    """Kodis Angabe, je nach Sprache mit Komma. 0, wenn sie unbrauchbar ist."""
    try:
        value = float(text.replace(',', '.'))
    except ValueError:
        return 0.0
    return value if 0 < value <= MOST_FPS else 0.0


class StreamWatch:
    def __init__(self):
        self.reset()

    def reset(self):
        self._position = None
        self._started = self._moved = self._changed = None
        self._running = False       # kam schon ein Bild?
        self._starved = False
        self._moves = deque()       # (wann, wie viele Sekunden davon Bilder kamen)
        self._pictures = deque()    # wann sich das Bild geändert hat

    def note(self, now, position, fps, picture=False, starved=False):
        """position: Abspielzeit in Sekunden, fps: Kodis Angabe oder 0,
        picture: ob sich das Bild seit dem letzten Mal geändert hat,
        starved: ob Kodi angehalten hat, weil ihm Daten fehlen
        """
        # Hat Kodi einmal angehalten, steht das Bild bis zum nächsten Lebenszeichen
        starved = self._starved = self._starved or starved
        if self._started is None:
            self._started = self._moved = self._changed = now
            self._position = position
            return
        if picture:
            self._pictures.append(now)
            self._came(now, _patience(fps))
        if position != self._position:
            gap = now - self._changed
            caught_up = not starved and position - self._position >= CAUGHT_UP * gap
            if self._blind(fps) and caught_up and gap <= BLIND_AFTER:
                self._came(now, gap)
            elif gap <= max(CONNECTED, _patience(fps)):
                # Hängt der Stream, stellt Kodi die Uhr nach etwa 20 Sekunden einmal
                # nach, ganz ohne neues Bild. Erst der nächste Schritt zählt deshalb.
                self._came(now, _patience(fps))
            self._position, self._changed = position, now
        while self._moves and now - self._moves[0][0] > WINDOW:
            self._moves.popleft()

    def _came(self, now, longest):
        """Neue Bilder sind da. longest: so lange können sie höchstens gereicht haben."""
        self._moves.append((now, min(now - self._moved, longest)))
        self._moved, self._running, self._starved = now, True, False
        while self._pictures and now - self._pictures[0] > WINDOW:
            self._pictures.popleft()

    def _blind(self, fps):
        """Ob sich das Bild zuletzt zu selten geändert hat, um daran etwas abzulesen."""
        needed = min(SIGHT, max(2, fps * WINDOW / 2)) if fps else SIGHT
        return len(self._pictures) < needed

    def silence(self, now):
        """Sekunden seit dem letzten neuen Bild."""
        return now - self._moved if self._moved is not None else 0.0

    def state(self, now, fps):
        """(Zustand, Bilder pro Sekunde). Die Bildrate ist 0, wenn Kodi keine nennt."""
        patience = _patience(fps)
        limit = max(SILENT_AFTER, 2 * patience)
        if self._blind(fps) and not self._starved:
            # Die Uhr steht, vielleicht spielt Kodi aber nur aus dem Vorrat
            patience = limit = max(BLIND_AFTER, limit)
        if self.silence(now) >= limit:
            return SILENT, 0
        if not self._running:
            return WAITING, 0
        flowing = sum(seconds for _, seconds in self._moves)
        flowing += min(self.silence(now), patience)
        share = min(1.0, flowing / max(min(WINDOW, now - self._started), 0.001))
        shown = fps if share >= STEADY else fps * share
        return (RUNNING if share >= SLOW else STUTTERING), int(shown + 0.5)


def _patience(fps):
    """So lange darf es bis zum nächsten Bild dauern, ohne dass etwas fehlt."""
    return max(PATIENCE, 2.5 / fps) if fps else PATIENCE
