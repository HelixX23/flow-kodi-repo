"""Local settings views. No requests, profile paths, credentials or raw HTTP data."""
from datetime import datetime

from .solar_api import FORECAST, HISTORY


def stamp(timestamp):
    return datetime.fromtimestamp(timestamp).strftime("%d.%m. %H:%M") if timestamp else "–"


def _plain(text):
    return text.replace("[", "(").replace("]", ")")


def site_summary(info):
    """For the settings button. Never put user labels, IDs or site names on Home."""
    if "detected" not in info:
        if info.get("swapped"):
            return "Manuell · Zuordnung getauscht"
        return "Manuelle Auswahl" if info.get("suffixes") else ""
    if not info["detected"]:
        return "Noch keine Anlagen"
    if not info.get("site_details"):
        return "Zuordnung getauscht" if info.get("swapped") else "Details ansehen"
    directions = "  ·  ".join("{} {}".format(i, site.get("direction") or "–")
                              for i, site in enumerate(info["site_details"], 1))
    return ("Getauscht · " if info.get("swapped") else "") + directions


def _outcome(check):
    if not check.get("error"):
        return "Erfolgreich"
    prefix = "HTTP {} · ".format(check["status"]) if check.get("status") else ""
    return prefix + check["error"]


def _assignment(index, name, suffix, site, manual):
    label = "[B]Anlage {} · {}[/B]".format(index, _plain(name))
    lines = [label + ("   ·   ID " + suffix if suffix else "")]
    if site:
        if site["azimuth"] is None:
            direction = "Keine Winkelangabe von Solcast"
        else:
            angle = "{:+g}°".format(site["azimuth"]).replace(".", ",")
            direction = "{} · Azimut {}".format(site["direction"], angle)
        lines.append("Solcast   {}   ·   {}".format(_plain(site["name"]) or "ohne Namen", direction))
    elif manual and site == {}:
        lines.append("Diese ID fehlt in der zuletzt eingelesenen Anlagenliste. ID im Toolkit prüfen.")
    elif not manual:
        lines.append("Zu dieser Anlage sind noch keine Winkelangaben gespeichert.")
    return lines


def sites_text(config, info):
    manual = config.sites is not None
    scan = info.get("scan", {})
    details = info.get("site_details", [])
    suffixes = info.get("suffixes", [])
    lines = ["[B]{}[/B]".format("Manuelle Auswahl" if manual else "Automatische Erkennung")]
    if info.get("swapped"):
        lines.append("Zuordnung getauscht. Die Anzeigenamen bleiben an ihrem Platz. "
                     "Darunter stehen die Angaben von Solcast zur jeweils zugeordneten ID.")
    elif config.swap_sites:
        lines.append("Der Tausch wird erst bei zwei gültigen Anlagen wirksam.")
    if info.get("busy"):
        lines.append("Ein Abruf läuft bereits. Die Anzeige zeigt den letzten gespeicherten Stand.")
    if scan.get("error"):
        lines.append("Letzte Suche am {}   ·   {}".format(stamp(scan["at"]), _outcome(scan)))
    if scan.get("success"):
        lines.append("Gespeicherte Anlagenliste vom " + stamp(scan["success"]))
    if not suffixes:
        if info.get("error") and info["error"] != scan.get("error"):
            lines.append(info["error"])
        elif not scan.get("error") and not info.get("busy"):
            lines.append("Noch keine Anlagen eingelesen.")
    else:
        for index, name in enumerate(config.display_names(info)):
            site = details[index] if index < len(details) else None
            lines.append("")
            lines.extend(_assignment(index + 1, name, suffixes[index], site, manual))
            if not manual and not site and name != info["detected"][index]:
                lines.append("Bisher erkannter Name   " + _plain(info["detected"][index]))
    lines.append("")
    if manual:
        lines.append("Für die automatische Erkennung beide manuellen IDs leeren.")
    if any(d.get("direction") for d in details):
        lines.append("Solcast zählt von Nord aus nach Osten negativ und nach Westen positiv.")
    if not config.limit:
        lines.append("Tageslimit 0 pausiert auch die Anlagensuche.")
    elif config.ready():
        lines.append("Mit „Verbindung testen“ liest du die Anlagenliste neu ein.")
    lines.append("Änderungen an den Einstellungen zuerst mit OK speichern.")
    return "\n".join(lines)


def _report(title, check):
    if not check:
        return [title + "   ·   Noch kein Versuch gespeichert"]
    lines = [title + "   ·   " + stamp(check["at"]) + "   ·   " + _outcome(check)]
    if check.get("error") and check.get("success"):
        lines.append("Zuletzt erfolgreich am " + stamp(check["success"]))
    return lines


def diagnosis_text(config, info):
    lines = ["[B]Verbindungsdiagnose · gespeicherter Stand[/B]"]
    if info.get("swapped"):
        lines.append("Zuordnung getauscht. Die Ergebnisse folgen der Reihenfolge im Dashboard.")
    if info.get("busy"):
        lines.append("Ein Abruf läuft bereits.")
    if info.get("error"):
        lines.append(info["error"])
    if not config.limit:
        lines.append("Tageslimit 0 pausiert alle Abrufe.")
    elif not config.automatic:
        lines.append("Automatik ausgeschaltet. Prognosen im Dashboard mit OK abrufen.")
    elif info.get("invalid"):
        lines.append("Automatik angehalten. Einstellungen prüfen und die Prognose manuell abrufen.")
    elif info.get("next"):
        lines.append("Nächster geplanter Abruf   " + stamp(info["next"]))
    lines.append("Dieses Profil heute (UTC)   {} von {} Anfragen".format(info["used"], info["limit"]))
    if config.sites is None and not info.get("detected"):
        lines.append("Noch keine Anlagen automatisch erkannt.")
    elif info["limit"] and info["limit"] - info["used"] < len(config.names):
        lines.append("Das Restbudget reicht nicht für eine volle Runde. Neuer Zähltag um 00:00 UTC.")
    lines.append("")
    lines.extend(_report("[B]Anlagenliste[/B]", info.get("scan")))
    if info.get("updated"):
        lines.append("Letzte Prognose für alle Anlagen   " + stamp(info["updated"]))
    checks = info.get("checks", [])
    if info.get("suffixes"):
        for i, name in enumerate(config.display_names(info)):
            results = checks[i] if i < len(checks) else {}
            lines += ["", "[B]Anlage {} · {}[/B]".format(i + 1, _plain(name))]
            lines.extend(_report("Prognose", results.get(FORECAST)))
            if results.get(HISTORY) or (config.history and config.automatic):
                lines.extend(_report("Rückblick", results.get(HISTORY)))
    lines += ["", "Zeiten in Gerätezeit. „Verbindung testen“ prüft den Zugriff auf die "
              "Anlagenliste. Prognosen werden dabei nicht abgerufen."]
    return "\n".join(lines)
