"""Kodi service. Recheck the local schedule each minute, without polling the API."""
import time
import xbmc

from resources.lib.runtime import Config, HomePanel, PANEL_REFRESH, publish
from resources.lib.solar_model import build


def main():
    monitor = xbmc.Monitor()
    panel = HomePanel()
    next_check = 0
    last_error = None
    try:
        while not monitor.abortRequested():
            now = time.time()
            scheduled = now >= next_check or next_check - now > 60
            if scheduled or panel.home.getProperty(PANEL_REFRESH) == "1":
                panel.home.clearProperty(PANEL_REFRESH)
                try:
                    config = Config()
                    if config.ready():
                        # An extra dashboard wake-up must never cause a request.
                        auto = scheduled and config.automatic and config.limit
                        info = config.refresh("auto" if auto else "read",
                                              stopping=monitor.abortRequested)
                        stamp = time.time()
                        week = build(info["series"], stamp)
                        publish(info, week)
                        panel.update(config, info, week, stamp)
                    else:
                        publish()
                        panel.clear()
                    last_error = None
                except Exception as exc:
                    panel.clear()
                    # Never log credentials, installation IDs or network responses.
                    kind = type(exc).__name__
                    if kind != last_error:
                        xbmc.log("Solcast: Hintergrunddienst pausiert ({})".format(kind), xbmc.LOGERROR)
                        last_error = kind
                if scheduled:
                    now = time.time()
                    next_check = now + max(2, 60 - now % 60)
            # Check only the local signal between regular cache reads.
            if monitor.waitForAbort(min(3, max(.1, next_check - time.time()))):
                break
    finally:
        try:
            panel.clear()
            panel.home.clearProperty(PANEL_REFRESH)
            publish()
        except RuntimeError:
            pass  # The Kodi home window may already be gone during shutdown.


if __name__ == "__main__":
    main()
