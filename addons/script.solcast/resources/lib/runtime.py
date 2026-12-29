"""Small boundary between Kodi, the local profile and the Solcast client."""
import os
from datetime import datetime

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from . import solar_api
from .diagnostics import site_summary, stamp as _stamp
from .home_day import panel_day

TITLE = "Solcast · Solarprognose"
PANEL = "Solcast.Panel"
PANEL_REFRESH = "Solcast.RefreshPanel"


class Config:
    def __init__(self):
        addon = xbmcaddon.Addon()
        self.path = xbmcvfs.translatePath(addon.getAddonInfo("path"))
        self.profile = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
        settings = addon.getSettings() if hasattr(addon, "getSettings") else None
        read = settings.getString if settings is not None else addon.getSetting
        boolean = settings.getBool if settings is not None else addon.getSettingBool
        integer = settings.getInt if settings is not None else addon.getSettingInt
        self.key = read("api_key").strip()
        first, second = read("site1").strip(), read("site2").strip()
        # Empty IDs enable discovery. Keep existing manual configurations intact.
        self.sites = [first, second] if second else ([first] if first else None)
        self.labels = [" ".join(read("name{}".format(i)).split())[:36] for i in (1, 2)]
        self.swap_sites = boolean("swap_sites")
        self.names = self.display_names({})
        self.limit = max(0, min(integer("limit"), 10))
        self.automatic = boolean("automatic")
        self.history = boolean("history")

    def ready(self):
        return bool(self.key)

    def display_names(self, status):
        if self.sites is None:
            defaults = status.get("slot_labels") or status.get("detected") or ["Anlage"]
        else:
            defaults = ("Südost", "Südwest")[:len(self.sites)]
        return [self.labels[i] or name for i, name in enumerate(defaults)]

    def refresh(self, mode, stopping=None):
        status = solar_api.refresh(self.profile, self.key, self.sites, self.limit,
                                   self.automatic, self.history, mode=mode, stopping=stopping)
        status["automatic"] = self.automatic
        # Swap only the two validated sources in this view. The original ID
        # order still keys the cache, quota and any interrupted forecast round.
        if self.swap_sites and len(status.get("suffixes", [])) == 2:
            status["swapped"] = True
            if "detected" in status:
                status["slot_labels"] = status["detected"]
            for field in ("series", "checks", "suffixes", "site_details", "detected"):
                if field in status:
                    status[field] = status[field][::-1]
        self.names = self.display_names(status)
        return status

    @property
    def background(self):
        return os.path.join(self.path, "resources", "skins", "Default", "media", "solar-base.jpg")


def status_text(config, info):
    count = len(config.names)
    free = max(0, info["limit"]-info["used"])
    estimate = config.automatic and config.history and config.limit >= 2*count
    mode = "automatisch" if config.automatic else "nur manuell"
    if not config.limit:
        mode = "pausiert"
    lines = ["[B]Abrufe in diesem Kodi-Profil[/B]",
             "Heute (UTC)   {} von {} Anfragen · {} vollständige Runden übrig".format(
                 info["used"], info["limit"], free//count),
             "Pro Runde   {} {} · {}".format(count, "Anfrage" if count == 1 else "Anfragen", mode),
             "Letzte Prognose für alle Anlagen   " + _stamp(info["updated"]),
             "Nächster geplanter Abruf   " + _stamp(info.get("next")),
             "Rückblick   " + ("bis zu eine Runde am Tag" if estimate else "nicht eingeplant")]
    if config.sites is None and not info.get("detected"):
        lines = [lines[0], "Heute (UTC)   {} von {} Anfragen · {}".format(
            info["used"], info["limit"], mode), "Anlagen noch nicht erkannt · OK → Anlagen neu einlesen"]
    else:
        source = "Manuell ausgewählt" if config.sites else "Automatisch erkannt"
        if info.get("swapped"):
            source = "Dashboard · Zuordnung getauscht"
        labels = " und ".join(config.names).replace("[", "(").replace("]", ")")
        lines.append(source + "   " + labels)
    if info.get("error"):
        lines += ["", "[B]Hinweis[/B]", info["error"], "Details unter OK → Verbindungsdiagnose."]
    if info.get("busy"):
        lines += ["Ein Abruf läuft bereits."]
    lines += ["", "[B]Solcast-Hobbykonto[/B]",
              "Bis zu 10 Anfragen pro UTC-Tag für alle Apps und Geräte zusammen. "
              "Um 00:00 UTC beginnt ein neuer Tag. Der Zähler erfasst nur dieses Kodi-Profil. "
              "Manuelle und fehlgeschlagene Prognose- und Rückblickabrufe zählen mit. "
              "Die separate Anlagensuche wird lokal gespeichert. "
              "Senke das Tageslimit in den Einstellungen, wenn du das Konto anderswo verwendest.",
              "", "[B]Angezeigte Daten[/B]",
              "Solcast schätzt die mittlere Leistung je halber Stunde. Die Werte stammen "
              "aus Prognosen und, falls aktiviert, rückblickenden Schätzungen. "
              "Das sind keine Wechselrichter-Messwerte. Die Uhrzeiten folgen der lokalen Gerätezeit.",
              "Ein Strich bedeutet fehlende Daten, etwa vor dem ersten Abruf. "
              "Ein Tagesertrag erfordert alle Intervalle. Die Spitze bezieht sich auf die "
              "vorhandenen Werte. Summen werden vor dem Runden berechnet."]
    return "\n".join(lines)


def publish_sites(info=None):
    """Keep the live settings label independent of edits to the settings file."""
    home = xbmcgui.Window(10000)
    if info is not None:
        home.setProperty("Solcast.Sites", site_summary(info))
    else:
        home.clearProperty("Solcast.Sites")


def publish(info=None, week=None):
    """Publish aggregate numbers, timestamps and directions, never credentials."""
    publish_sites(info)
    values = {}
    if info and week:
        today = week[0][0]
        values = {"NowKW": today["current"], "TodayKWh": today["kwh"],
                  "RemainingKWh": today["remaining"], "TomorrowKWh": week[1][0]["kwh"],
                  "Updated": info["updated"] or None, "Used": info["used"], "Limit": info["limit"]}
    home = xbmcgui.Window(10000)
    for name in ("NowKW", "TodayKWh", "RemainingKWh", "TomorrowKWh", "Updated", "Used", "Limit"):
        value = values.get(name)
        key = "Solcast." + name
        if value is None:
            home.clearProperty(key)
        elif name == "Updated":
            home.setProperty(key, _stamp(value))
        else:
            home.setProperty(key, "{:.2f}".format(value).replace(".", ",") if isinstance(value, float) else str(value))


def refresh_panel(settings_changed=False):
    """Ask the service to reread the local cache after a dashboard action."""
    home = xbmcgui.Window(10000)
    if settings_changed:
        # Do not keep showing the previous installation while switching sites.
        home.clearProperty(PANEL)
        publish_sites()
    home.setProperty(PANEL_REFRESH, "1")


class HomePanel:
    """Only the background service writes the strip, never the foreground UI."""

    def __init__(self):
        self.home = xbmcgui.Window(10000)
        self.sequence = 0
        self.clear()

    def clear(self):
        self.signature = None
        self.home.clearProperty(PANEL)

    def update(self, config, info, week, stamp):
        if not any(site["peak"] is not None for day in week[:2] for site in day[1:]):
            self.clear()
            return
        # Read the same local weather property as Zuhause. These lookups only
        # inspect the weather window, they do not start a provider refresh.
        try:
            sunset = xbmc.getInfoLabel("Window(weather).Property(Today.Sunset)")
            updated = xbmc.getInfoLabel("Window(weather).Property(Forecast.Updated)")
        except RuntimeError:
            sunset = updated = ""
        now = datetime.fromtimestamp(stamp)
        day = panel_day(now, week[0][0], sunset, updated)
        # Repaint on the first minute of sunset, even inside a five-minute
        # marker interval. The next day's total also belongs to this frame.
        signature = (config.profile, tuple(config.names), now.date(), day, int(stamp // 300),
                     info["updated"], info.get("error"), info["limit"],
                     tuple(site["points"] for site in week[day]), week[day+1][0]["kwh"])
        if signature == self.signature and os.path.isfile(self.path):
            if self.home.getProperty(PANEL) != self.path:
                self.home.setProperty(PANEL, self.path)
            return

        from .home_panel import render
        frame = render(week, config.names, stamp, info, day=day)
        directory = os.path.join(config.profile, "home")
        os.makedirs(directory, mode=0o700, exist_ok=True)
        # Rotate names to invalidate Kodi's texture without accumulating files.
        dest = os.path.join(directory, "panel-{}.png".format(self.sequence % 4))
        with open(dest + ".new", "wb") as stream:
            stream.write(frame)
        os.replace(dest + ".new", dest)
        self.sequence += 1
        self.path = dest
        self.signature = signature
        self.home.setProperty(PANEL, dest)
