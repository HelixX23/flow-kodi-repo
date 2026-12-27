# -*- coding: utf-8 -*-
"""Erkennt an der Abspielzeit, ob im Livebild noch neue Bilder ankommen.

Kodi nennt zwar eine Bildrate, sie stammt aber vom Beginn des Streams und bleibt
stehen, wenn er hängt. Die Abspielzeit dagegen rückt nur vor, solange Kodi neue
Bilder bekommt. Aus beidem zusammen ergibt sich, was wirklich ankommt.
"""
from collections import deque

WINDOW = 3.0            # über so viele Sekunden wird gemittelt
SILENT_AFTER = 3.0      # ab dann gilt der Stream als stehen geblieben
PATIENCE = 0.5          # Kodi rückt die Abspielzeit etwa alle 0,2 Sekunden vor
CONNECTED = 2.0         # nur Bilder mit kleinerem Abstand gehören zusammen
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
        self._moves = deque()       # (wann, wie viele Sekunden davon Bilder kamen)

    def note(self, now, position, fps):
        """position: Abspielzeit in Sekunden, fps: Kodis Angabe oder 0."""
        if self._started is None:
            self._started = self._moved = self._changed = now
            self._position = position
            return
        if position != self._position:
            # Hängt der Stream, stellt Kodi die Uhr nach etwa 20 Sekunden einmal
            # nach, ganz ohne neues Bild. Erst der nächste Schritt zählt deshalb.
            gap = now - self._changed
            if gap <= max(CONNECTED, _patience(fps)):
                self._moves.append((now, min(gap, _patience(fps))))
                self._moved, self._running = now, True
            self._position, self._changed = position, now
        while self._moves and now - self._moves[0][0] > WINDOW:
            self._moves.popleft()

    def silence(self, now):
        """Sekunden seit dem letzten neuen Bild."""
        return now - self._moved if self._moved is not None else 0.0

    def state(self, now, fps):
        """(Zustand, Bilder pro Sekunde). Die Bildrate ist 0, wenn Kodi keine nennt."""
        patience = _patience(fps)
        if self.silence(now) >= max(SILENT_AFTER, 2 * patience):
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
