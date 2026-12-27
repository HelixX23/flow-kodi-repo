# -*- coding: utf-8 -*-
"""Bringt nach dem Film das normale Licht zurück, falls so eingestellt."""
import time

import xbmc

from . import kodi, switch
from .scenes import FilmEnd

POLL_SECONDS = 2
WAIT_SECONDS = 15


def main():
    monitor, player = xbmc.Monitor(), xbmc.Player()
    film_end = FilmEnd(WAIT_SECONDS)
    while not monitor.waitForAbort(POLL_SECONDS):
        if film_end.update(player.isPlayingVideo(), time.monotonic()):
            if kodi.Settings().after_film:
                switch.after_film()
