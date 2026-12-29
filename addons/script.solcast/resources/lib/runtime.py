"""Small boundary between Kodi, the local profile and the Solcast client."""
import os
from datetime import datetime

import xbmcaddon
import xbmcgui
import xbmcvfs

from . import solar_api

TITLE = "Solcast · Solarprognose"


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
        self.sites = [first, second] if second else [first]
        self.names = []
        for i, default in enumerate(("Südost", "Südwest")[:len(self.sites)], 1):
            self.names.append(" ".join(read("name{}".format(i)).split())[:36] or default)
        self.limit = max(0, min(integer("limit"), 10))
        self.automatic = boolean("automatic")
        self.history = boolean("history")

    def ready(self):
        return bool(self.key and self.sites[0])

    def refresh(self, mode, stopping=None):
        status = solar_api.refresh(self.profile, self.key, self.sites, self.limit,
                                   self.automatic, self.history, mode=mode, stopping=stopping)
        status["automatic"] = self.automatic
        return status

    @property
    def background(self):
        return os.path.join(self.path, "resources", "skins", "Default", "media", "solar-base.jpg")


def _stamp(timestamp):
    return datetime.fromtimestamp(timestamp).strftime("%d.%m. %H:%M") if timestamp else "–"


def status_text(config, info):
    count = len(config.sites)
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
    if info.get("error"):
        lines += ["", "[B]Hinweis[/B]", info["error"]]
    if info.get("busy"):
        lines += ["Ein Abruf läuft bereits."]
    lines += ["", "[B]Solcast-Hobbykonto[/B]",
              "Bis zu 10 Anfragen pro UTC-Tag für alle Apps und Geräte zusammen. "
              "Um 00:00 UTC beginnt ein neuer Tag. Der Zähler erfasst nur dieses Kodi-Profil. "
              "Auch manuelle und fehlgeschlagene Versuche zählen. "
              "Senke das Tageslimit in den Einstellungen, wenn du das Konto anderswo verwendest.",
              "", "[B]Angezeigte Daten[/B]",
              "Solcast schätzt die mittlere Leistung je halber Stunde. Die Werte stammen "
              "aus Prognosen und, falls aktiviert, rückblickenden Schätzungen. "
              "Das sind keine Wechselrichter-Messwerte. Die Uhrzeiten folgen der lokalen Gerätezeit.",
              "Ein Strich bedeutet fehlende Daten, etwa vor dem ersten Abruf. "
              "Ein Tagesertrag erfordert alle Intervalle. Die Spitze bezieht sich auf die "
              "vorhandenen Werte. Summen werden vor dem Runden berechnet."]
    return "\n".join(lines)


def publish(info=None, week=None):
    """Skin properties contain only aggregate numbers or timestamps, never credentials."""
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
