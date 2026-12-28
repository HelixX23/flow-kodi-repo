# -*- coding: utf-8 -*-
"""Reihenfolge der Fotos, ohne Kodi."""
import random

RANDOM, OLDEST_FIRST, NEWEST_FIRST = 0, 1, 2


class Deck:
    """Gibt jedes Foto einmal aus, bevor sich eines wiederholt."""

    def __init__(self, order=RANDOM, last_id='', chance=random):
        self._order = order
        self._last = last_id        # hier ging es beim letzten Mal zu Ende
        self._chance = chance
        self._photos = {}
        self._waiting = []

    def __len__(self):
        return len(self._photos)

    def update(self, photos):
        """Übernimmt den neuen Stand des Albums, ohne von vorn zu beginnen."""
        fresh = {photo.id: photo for photo in photos}
        if self._order == RANDOM:
            self._waiting = [key for key in self._waiting if key in fresh]
            for key in fresh:
                if key not in self._photos:
                    self._waiting.insert(self._chance.randint(0, len(self._waiting)), key)
        else:
            ordered = sorted(fresh, key=lambda key: (fresh[key].taken, key),
                             reverse=self._order == NEWEST_FIRST)
            self._waiting = ordered[self._place_after_last(ordered, fresh):]
        self._photos = fresh

    def _place_after_last(self, ordered, fresh):
        if self._last in fresh:
            return ordered.index(self._last) + 1
        previous = self._photos.get(self._last)
        if previous is None:
            return 0
        # Das letzte Foto wurde entfernt, weiter geht es an seiner Stelle
        place = (previous.taken, previous.id)
        for index, key in enumerate(ordered):
            here = (fresh[key].taken, key)
            if here > place if self._order == OLDEST_FIRST else here < place:
                return index
        return len(ordered)

    def next(self):
        """Das nächste Foto oder None, wenn es keine gibt."""
        if not self._photos:
            return None
        if not self._waiting:
            self._waiting = self._new_round()
        self._last = self._waiting.pop(0)
        return self._photos[self._last]

    def _new_round(self):
        keys = list(self._photos)
        if self._order == RANDOM:
            self._chance.shuffle(keys)
            if len(keys) > 1 and keys[0] == self._last:
                keys.append(keys.pop(0))
            return keys
        return sorted(keys, key=lambda key: (self._photos[key].taken, key),
                      reverse=self._order == NEWEST_FIRST)
