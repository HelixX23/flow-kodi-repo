# -*- coding: utf-8 -*-
"""Wertet /api/stats aus, ohne Kodi."""
from collections import namedtuple

RECORDINGS = '/media/frigate/recordings'

Status = namedtuple(
    'Status', 'version latest uptime storage cameras detectors cpu memory')
Storage = namedtuple('Storage', 'total used free')      # in MB
Camera = namedtuple('Camera', 'name fps detecting')


def read(stats, cameras):
    """cameras: Namen der eingeschalteten Kameras, in der gewünschten Reihenfolge."""
    service = stats.get('service') or {}
    space = (service.get('storage') or {}).get(RECORDINGS) or {}
    storage = None
    if _number(space.get('total')):
        storage = Storage(*(_number(space.get(key)) or 0 for key in Storage._fields))
    measured = stats.get('cameras') or {}
    system = (stats.get('cpu_usages') or {}).get('frigate.full_system') or {}
    return Status(
        version=str(service.get('version') or ''),
        latest=str(service.get('latest_version') or ''),
        uptime=_number(service.get('uptime')),
        storage=storage,
        cameras=[Camera(name, _number((measured.get(name) or {}).get('camera_fps')),
                        bool((measured.get(name) or {}).get('detection_enabled', True)))
                 for name in cameras],
        detectors=[(str(name), _number((details or {}).get('inference_speed')))
                   for name, details in (stats.get('detectors') or {}).items()],
        cpu=_number(system.get('cpu')), memory=_number(system.get('mem')))


def newer(version, latest):
    """Ob eine neuere Version bereitsteht. Frigate hängt seiner eigenen eine
    Kennung an, etwa „0.18.0-ab12cd3“."""
    here, there = _parts(version), _parts(latest)
    return bool(here and there and there > here)


def _parts(version):
    pieces = version.split('-')[0].split('.')
    return tuple(int(piece) for piece in pieces) if all(
        piece.isdigit() for piece in pieces) else ()


def _number(value):
    """Zahl oder None. Manche Werte liefert Frigate als Text."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
