"""Solcast programme add-on. All Kodi UI operations stay on the main script thread."""
import copy
import os
import queue
import sys
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui

from resources.lib.dashboard import render
from resources.lib.diagnostics import diagnosis_text, sites_text
from resources.lib.runtime import Config, TITLE, publish, publish_sites, refresh_panel, status_text
from resources.lib.solar_model import build

LEFT, RIGHT, UP, DOWN = 1, 2, 3, 4
OK = (7, 11, 100, 117, 135)
EXIT = (9, 10, 92, 101)


def settings_action(action):
    """RunScript action from Kodi settings, independent of the dashboard loop."""
    dialog = xbmcgui.Dialog()
    if action == "edit_key":
        if xbmc.getCondVisibility("Window.IsActive(addonsettings)"):
            try:
                from resources.lib.key_editor import edit_key
                edit_key(Config(), dialog)
            except Exception:
                # Never include the contents of the field or a raw exception.
                dialog.ok(TITLE, "Der Schlüssel konnte nicht bearbeitet werden. "
                          "Öffne das Schlüsselfeld und wähle „Passwort anzeigen“ auf der Kodi-Tastatur.")
        return
    config = Config()
    if action == "check":
        if not config.ready():
            dialog.ok(TITLE, "Trage den API-Schlüssel ein und speichere zuerst mit OK.")
            return
        if not config.limit:
            dialog.ok(TITLE, "Tageslimit 0 pausiert auch den Verbindungstest.")
            return
        progress = xbmcgui.DialogProgress()
        progress.create(TITLE, "Verbindung zu Solcast wird geprüft …")
        try:
            info = config.refresh("scan", stopping=progress.iscanceled)
            canceled = progress.iscanceled()
        finally:
            progress.close()
        if info.get("scan_ok"):
            publish_sites(info)
            refresh_panel()
        if canceled:
            return
        if info.get("busy"):
            dialog.ok(TITLE, "Ein Abruf läuft bereits. Bitte warte, bis er abgeschlossen ist.")
            return
        if info.get("scan_ok"):
            dialog.textviewer("Solcast · Anlagenliste erfolgreich abgerufen", sites_text(config, info))
        else:
            dialog.textviewer("Solcast · Verbindungstest", diagnosis_text(config, info))
        return
    info = config.refresh("read")
    if action == "sites":
        publish_sites(info)
        dialog.textviewer("Solcast · Zuordnung im Dashboard", sites_text(config, info))
    else:
        dialog.textviewer("Solcast · Verbindungsdiagnose", diagnosis_text(config, info))


class SolarWindow(xbmcgui.WindowXMLDialog):
    def onInit(self):
        self.events.put("init")

    def onAction(self, action):
        key = action.getId()
        if key in EXIT + OK + (LEFT, RIGHT, UP, DOWN):
            self.events.put(key)


class Dashboard:
    def __init__(self, window, config):
        self.window = window
        self.config = config
        self.ui = xbmcgui.Dialog()
        self.worker = self.result = None
        self.stopping = threading.Event()
        self.info = None
        self.day = self.roof = 0
        self.sequence = 0
        self.next_read = 0
        self.dirty = True
        self.exit = False
        self.views = os.path.join(config.profile, "dashboard")
        os.makedirs(self.views, mode=0o700, exist_ok=True)

    def update(self, info):
        now = time.time()
        self.info = info
        self.config.names = self.config.display_names(info)
        if self.roof > len(self.config.names) or len(self.config.names) < 2:
            self.roof = 0
        self.week = build(info["series"], now)
        self.next_read = now + (1 if info.get("busy") else 60 - now % 60)
        publish(info, self.week)
        self.dirty = True

    def request(self, mode):
        if self.worker or self.info.get("busy"):
            return
        response = queue.Queue()
        # Do not change chart labels on the GUI thread until their series arrives.
        config = copy.copy(self.config)
        self.pending_mode = mode

        def run():
            try:
                response.put(config.refresh(mode, stopping=self.stopping.is_set))
            except Exception:
                response.put(None)
        self.result = response
        self.worker = threading.Thread(target=run, name="SolcastHTTPS")
        self.worker.start()
        self.dirty = True

    def poll(self):
        now = time.time()
        if self.worker:
            if self.worker.is_alive():
                return
            self.worker.join()
            self.worker = None
            value = self.result.get_nowait()
            if value is None:
                value = self.config.refresh("read")
                value["error"] = "Abruf fehlgeschlagen. Einstellungen prüfen."
            self.update(value)
            if self.pending_mode == "scan":
                if value.get("scan_ok"):
                    self.ui.notification(TITLE, "Erkannt · " + " und ".join(value["detected"]))
                    self.next_read = 0
                else:
                    self.ui.ok(TITLE, value.get("error") or "Ein anderer Abruf läuft bereits.")
            refresh_panel()
        elif now >= self.next_read:
            self.update(self.config.refresh("read"))
            wake = self.info.get("next")
            if self.config.automatic and wake and wake <= time.time():
                self.request("auto")

    def draw(self):
        msg = ""
        if self.worker or self.info.get("busy"):
            if self.config.sites is None and (not self.info.get("detected") or
                    (self.worker and self.pending_mode == "scan")):
                msg = "Solcast-Anlagen werden gesucht …"
            else:
                msg = "Solcast-Daten werden abgerufen …"
        elif not self.config.ready():
            msg = "API-Schlüssel in den Einstellungen eintragen"
        elif self.info.get("error"):
            msg = self.info["error"]
        elif not self.config.limit:
            msg = "API-Abrufe pausiert · Tageslimit 0"
        elif not any(self.info["series"]):
            if self.info["used"] + len(self.config.names) > self.config.limit:
                msg = "Tagesbudget ausgeschöpft"
            elif not self.config.automatic:
                msg = "Mit OK eine Prognose abrufen"
            else:
                msg = "Noch keine Prognosedaten verfügbar"
        stamp = time.time()
        frame = render(self.week, self.config.names, self.day, self.roof, stamp, self.info, msg)
        # Reuse a small ring of files. Changing the path forces Kodi to reload
        # the transparent layer even if a different skin has caching enabled.
        self.sequence += 1
        dest = os.path.join(self.views, "view-{}.png".format(self.sequence % 4))
        with open(dest + ".new", "wb") as stream:
            stream.write(frame)
        os.replace(dest + ".new", dest)
        self.window.getControl(301).setImage(dest, False)
        self.dirty = False

    def manual(self):
        if not self.config.ready():
            self.settings()
            return
        total = len(self.config.names)
        available = max(0, self.info["limit"]-self.info["used"])
        if self.worker or self.info.get("busy"):
            self.ui.ok(TITLE, "Ein Abruf läuft bereits.")
        elif available < total:
            self.ui.ok(TITLE, "Für diese Prognose sind {} Anfragen nötig. "
                       "Heute noch verfügbar (UTC)   {}. Prüfe das Tageslimit.".format(total, available))
        elif self.config.sites is None and not self.info.get("detected"):
            if self.ui.yesno(TITLE, "Anlagen erkennen und Prognose abrufen? Eine Prognose "
                             "verbraucht je Anlage eine Anfrage. Es sind noch {} verfügbar.".format(available)):
                self.request("manual")
        elif self.ui.yesno(TITLE, "Prognose jetzt aktualisieren? Das verbraucht bis zu {} von "
                           "{} verbleibenden Anfragen in diesem Kodi-Profil. "
                           "Alle Apps teilen sich das Solcast-Kontolimit.".format(total, available)):
            self.request("manual")

    def scan(self):
        if self.worker or self.info.get("busy"):
            self.ui.ok(TITLE, "Ein Abruf läuft bereits.")
        elif not self.config.ready():
            self.settings()
        elif not self.config.limit:
            self.ui.ok(TITLE, "Das Tageslimit 0 pausiert auch die Anlagensuche.")
        elif self.config.sites is not None:
            self.ui.ok(TITLE, "Manuell eingetragene IDs haben Vorrang. Leere unter "
                       "„Manuelle Anlagen-IDs (optional)“ beide Felder für die automatische Erkennung.")
            self.settings()
        else:
            self.request("scan")

    def settings(self):
        if self.worker or self.info.get("busy"):
            self.ui.ok(TITLE, "Bitte warte, bis der laufende Abruf beendet ist.")
            return
        xbmcaddon.Addon().openSettings()
        refresh_panel(settings_changed=True)
        self.config = Config()
        self.day = self.roof = 0
        self.next_read = 0

    def menu(self):
        choice = self.ui.select(TITLE, [
            "Abrufe und Datenstand",
            "Prognose jetzt abrufen",
            "Einstellungen und API-Limit",
            "Anlagen neu einlesen",
            "Verbindungsdiagnose",
            "Heute anzeigen",
            "Dashboard schließen"])
        if choice == 0:
            self.ui.textviewer(TITLE, status_text(self.config, self.info))
        elif choice == 1:
            self.manual()
        elif choice == 2:
            self.settings()
        elif choice == 3:
            self.scan()
        elif choice == 4:
            settings_action("diagnosis")
        elif choice == 5:
            self.day = 0
            self.dirty = True
        elif choice == 6:
            self.exit = True

    def handle(self, key):
        if key == "init":
            self.window.getControl(300).setImage(self.config.background, False)
            self.dirty = True
        elif key in EXIT:
            self.exit = True
        elif key in (LEFT, RIGHT):
            self.day = (self.day + (1 if key == RIGHT else -1)) % 7
            self.dirty = True
        elif key in (UP, DOWN):
            n = len(self.config.names)
            self.roof = (self.roof + (1 if key == DOWN else -1)) % (n+1) if n > 1 else 0
            self.dirty = True
        elif key in OK:
            self.menu()

    def loop(self, monitor):
        self.window.show()
        initialized = False
        while not monitor.abortRequested() and not self.exit:
            if not self.window.events.empty():
                key = self.window.events.get()
                if key == "init":
                    initialized = True
                if initialized or key in EXIT:
                    self.handle(key)
            if self.exit:
                break
            if initialized:
                self.poll()
                if self.dirty:
                    self.draw()
            if monitor.waitForAbort(.05):
                break


def main():
    if sys.argv[1:] in (["edit_key"], ["sites"], ["diagnosis"], ["check"]):
        settings_action(sys.argv[1])
        return
    monitor = xbmc.Monitor()
    config = Config()
    if not config.ready():
        xbmcgui.Dialog().ok(TITLE, "Trage nur deinen API-Schlüssel aus dem Solcast Toolkit ein. "
                            "Kodi erkennt deine Dachflächen automatisch. Voreingestellt sind "
                            "10 Anfragen je UTC-Tag. Wenn andere Apps das Konto nutzen, "
                            "senke vor dem Speichern das API-Limit.")
        xbmcaddon.Addon().openSettings()
        refresh_panel(settings_changed=True)
        config = Config()
        if not config.ready():
            return
    window = SolarWindow("script-solcast.xml", config.path, "Default", "1080i")
    window.events = queue.Queue()
    dashboard = Dashboard(window, config)
    try:
        dashboard.loop(monitor)
    finally:
        dashboard.stopping.set()
        window.close()
        if dashboard.worker:
            dashboard.worker.join(timeout=3.75)
            refresh_panel()
        del dashboard
        del window


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        xbmc.log("Solcast: Dashboard konnte nicht starten ({})".format(type(exc).__name__),
                 xbmc.LOGERROR)
        xbmcgui.Dialog().ok(TITLE, "Das Dashboard konnte nicht geladen werden. "
                            "Bitte prüfe den freien Speicher und die Kodi-Version. "
                            "Fehlerklasse: " + type(exc).__name__)
