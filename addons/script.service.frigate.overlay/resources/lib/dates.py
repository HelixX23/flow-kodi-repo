# -*- coding: utf-8 -*-
"""Tage und Uhrzeiten in der Schreibweise, die in Kodi eingestellt ist."""
import re
import time
from datetime import date, datetime, timedelta

import xbmc

from . import kodi

MONDAY = 11     # Kodis Textnummern der Wochentage, ab Montag


def day_of(timestamp):
    return date.fromtimestamp(timestamp)


def bounds(day):
    """Anfang und Ende eines Tages als Zeitstempel, auch bei Zeitumstellung."""
    start = datetime(day.year, day.month, day.day)
    following = day + timedelta(days=1)
    end = datetime(following.year, following.month, following.day)
    return time.mktime(start.timetuple()), time.mktime(end.timetuple())


def _short(day):
    """Tag und Monat, etwa „24.12.“ oder „12/24“."""
    pattern = xbmc.getRegion('dateshort')
    pattern = re.sub(r'[-/ ]?%[Yy](?=[-/. ]?$)|^%[Yy][-/. ]', '', pattern)
    try:
        text = day.strftime(pattern)
    except ValueError:
        text = ''
    return text if re.search(r'\d', text) else day.strftime('%d.%m.')


def day_name(day, today=None):
    """„Heute“, „Gestern“ oder „Donnerstag, 24.12.“"""
    today = today or date.today()
    if day == today:
        return kodi.text(30620)
    if day == today - timedelta(days=1):
        return kodi.text(30621)
    return '{}, {}'.format(xbmc.getLocalizedString(MONDAY + day.weekday()), _short(day))


def clock(timestamp):
    return time.strftime('%H:%M', time.localtime(timestamp))


def moment(timestamp, today=None):
    """Uhrzeit, bei früheren Tagen mit dem Tag davor."""
    today = today or date.today()
    day = day_of(timestamp)
    if day == today:
        return clock(timestamp)
    if day == today - timedelta(days=1):
        return '{} {}'.format(kodi.text(30621), clock(timestamp))
    return '{} {}'.format(_short(day), clock(timestamp))


def full(timestamp):
    """Datum und Uhrzeit, die auch in einem Jahr noch stimmen."""
    return '{} {}'.format(day_of(timestamp).strftime(xbmc.getRegion('dateshort')),
                          clock(timestamp))


def length(seconds):
    seconds = int(round(seconds))
    if seconds < 60:
        return kodi.text(30470).format(seconds)
    return kodi.text(30622).format('{}:{:02d}'.format(seconds // 60, seconds % 60))
