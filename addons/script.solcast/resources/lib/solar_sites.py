"""Read Solcast's private rooftop list without retaining coordinates or raw data."""
import json
import math
import re


_INVALID = "Solcast hat keine gültige Anlagenliste geliefert."
_MANUAL = "Mehrere Anlagen gefunden. Bitte die gewünschten IDs manuell eintragen."
_SAMPLE_TAGS = {"-solcast-sample-site", "-solcast-fallback-site"}
_SAMPLE_FLAGS = ("is_sample", "is_sample_site", "sample", "is_fallback", "is_fallback_site", "fallback")
_DIRECTIONS = ("Nord", "Nordost", "Ost", "Südost", "Süd", "Südwest", "West", "Nordwest")


def _sample(site):
    tags = site.get("tags")
    if tags is None:
        tags = []
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError(_INVALID)
    if any(t.strip().lower() in _SAMPLE_TAGS for t in tags):
        return True
    for flag in _SAMPLE_FLAGS:
        value = site.get(flag)
        if value is not None:
            marker = str(value).strip().lower()
            if marker in ("true", "1", "yes"):
                return True
            if marker not in ("false", "0", "no", ""):
                raise ValueError(_INVALID)
    return False


def _label(site):
    name = site.get("name")
    if name is None:
        name = ""
    if not isinstance(name, str):
        raise ValueError(_INVALID)
    # Keep names short and strip Kodi markup, control characters and line breaks.
    name = re.sub(r"\[[^\]]*\]", "", name[:160])
    name = " ".join(re.sub(r"[^\w .()\-]", " ", name).split())[:36].strip()
    azimuth = site.get("azimuth")
    if azimuth is None or azimuth == "":
        # No direction supplied. Prefer the actual site name to a guessed label.
        label = name or "Anlage"
        normal = re.sub(r"[ ._\-]", "", label).lower()
        order = next((i for i, d in enumerate(_DIRECTIONS) if d.lower() == normal), 8)
        return order, label, name, None
    try:
        angle = float(azimuth)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(_INVALID) from None
    if isinstance(azimuth, bool) or not math.isfinite(angle) or not -180 <= angle <= 180:
        raise ValueError(_INVALID)
    # Solcast counts positive degrees towards the west, counter to a compass.
    order = int((22.5 - angle) // 45) % 8
    return order, _DIRECTIONS[order], name, angle


def parse_site_details(raw):
    """Return only the metadata needed to check the dashboard's site assignment."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError, RecursionError):
        raise ValueError(_INVALID) from None
    if not isinstance(data, dict) or not isinstance(data.get("sites"), list):
        raise ValueError(_INVALID)
    rows = data["sites"]
    if (data.get("page_count", 1) != 1 or data.get("current_page", 1) != 1
            or data.get("total_records", len(rows)) != len(rows)):
        raise ValueError("Anlagenliste unvollständig. Bitte die IDs manuell eintragen.")

    found = {}
    for site in rows:
        if not isinstance(site, dict):
            raise ValueError(_INVALID)
        if _sample(site):
            continue
        rid = site.get("resource_id")
        if not isinstance(rid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", rid):
            raise ValueError(_INVALID)
        key = rid.lower()
        order, label, name, angle = _label(site)
        record = (order, rid, label, name, angle)
        if key in found and found[key] != record:
            raise ValueError(_INVALID)
        found[key] = record
    if not found:
        raise ValueError("Keine eigene PV-Anlage im Solcast-Konto gefunden.")
    if len(found) > 2:
        raise ValueError(_MANUAL)
    sites = [dict(id=rid, label=label, name=name, azimuth=angle,
                  direction=label if angle is not None else "")
             for _, rid, label, name, angle in sorted(found.values())]
    if len(sites) == 2 and sites[0]["label"].casefold() == sites[1]["label"].casefold():
        # Two arrays facing the same way must still be distinguishable.
        names = [site["name"] for site in sites]
        distinct = all(names) and names[0].casefold() != names[1].casefold()
        for i, site in enumerate(sites, 1):
            site["label"] = site["name"] if distinct else "{} {}".format(site["label"][:34], i)
    return sites


def parse_sites(raw):
    """Return one or two (resource ID, display name) pairs in stable compass order."""
    return [(site["id"], site["label"]) for site in parse_site_details(raw)]
