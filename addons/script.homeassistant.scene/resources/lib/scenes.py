# -*- coding: utf-8 -*-
"""Entscheidet, welche Szene als Nächstes dran ist, ohne Kodi-Abhängigkeit."""
from datetime import datetime

# So lange gilt die Kino-Szene als „noch an“. Ohne diese Grenze würde der erste
# Druck am nächsten Abend das normale Licht wählen, obwohl die Lampen
# inzwischen längst anders geschaltet wurden.
CINEMA_SECONDS = 6 * 3600


def cinema_is_on(cinema, normal, now):
    """Der Zustand einer Szene ist der Zeitpunkt, an dem sie zuletzt lief."""
    started, ended = last_activated(cinema), last_activated(normal)
    if started is None or now - started > CINEMA_SECONDS:
        return False
    return ended is None or started > ended


def last_activated(state):
    """Unix-Zeit oder None, wenn die Szene noch nie aktiviert wurde."""
    try:
        moment = datetime.fromisoformat(state['state'].replace('Z', '+00:00'))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None     # zum Beispiel „unknown“
    return moment.timestamp()


class FilmEnd:
    """Erkennt, dass ein Film wirklich vorbei ist.

    Zwischen zwei Folgen, beim Wechsel ins Livebild einer Kamera und zurück
    steht die Wiedergabe kurz still. Das zählt nicht als Ende.
    """

    def __init__(self, wait_seconds):
        self._wait = wait_seconds
        self._played = False
        self._stopped_at = None

    def update(self, playing, now):
        """Regelmäßig aufrufen. Rückgabe: genau einmal True nach dem Ende."""
        if playing:
            self._played, self._stopped_at = True, None
            return False
        if not self._played:
            return False
        if self._stopped_at is None:
            self._stopped_at = now
        if now - self._stopped_at < self._wait:
            return False
        self._played, self._stopped_at = False, None
        return True
