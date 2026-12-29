"""Kodi service. Recheck the local schedule each minute, without polling the API."""
import time
import xbmc

from resources.lib.runtime import Config, publish
from resources.lib.solar_model import build


def main():
    monitor = xbmc.Monitor()
    last_error = None
    while not monitor.abortRequested():
        try:
            config = Config()
            if config.ready():
                info = config.refresh("auto" if config.automatic and config.limit else "read",
                                      stopping=monitor.abortRequested)
                publish(info, build(info["series"], time.time()))
            else:
                publish()
            last_error = None
        except Exception as exc:
            # No exception strings, URLs or API responses in Kodi's shared log.
            kind = type(exc).__name__
            if kind != last_error:
                xbmc.log("Solcast: Hintergrunddienst pausiert ({})".format(kind), xbmc.LOGERROR)
                last_error = kind
        if monitor.waitForAbort(max(2, 60 - time.time() % 60)):
            break
    try:
        publish()
    except RuntimeError:
        pass  # The Kodi home window may already be gone during shutdown.


if __name__ == "__main__":
    main()
