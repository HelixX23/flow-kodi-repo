# -*- coding: utf-8 -*-
"""Beschriftung eines Fotos, ohne Kodi."""
from .countries import GERMAN


def date_text(taken, pattern, month_name):
    """'2023-08-14T…' wird mit '{day}. {month} {year}' zu '14. August 2023'."""
    try:
        year, month, day = (int(part) for part in taken[:10].split('-'))
        if not (1 <= month <= 12 and 1 <= day <= 31):
            return ''
    except ValueError:
        return ''
    return pattern.format(day=day, month=month_name(month), year=year)


def place_text(photo, german=False):
    country = GERMAN.get(photo.country, photo.country) if german else photo.country
    return ', '.join(part for part in (photo.city, country) if part)
