# -*- coding: utf-8 -*-
"""Macht aus dem „ThumbHash“ eines Fotos einen weichgezeichneten Hintergrund.

Kodi kann nicht weichzeichnen. Immich liefert zu jedem Foto aber eine winzige
Beschreibung aus wenigen Schwingungen mit, die ausgerechnet schon wie ein stark
unscharfes Foto aussieht. Verfahren: https://evanw.github.io/thumbhash/
"""
import base64
import binascii
import math
import struct
import zlib

LONG_SIDE = 96


def _read(text):
    """Kopfdaten: (Bytes, Querformat, Alpha, waagerechte und senkrechte Stufen)."""
    try:
        data = base64.b64decode(text)
        header = data[0] | data[1] << 8 | data[2] << 16
        header2 = data[3] | data[4] << 8
    except (binascii.Error, IndexError, ValueError):
        raise ValueError('thumbhash')
    alpha, landscape = header >> 23, header2 >> 15
    steps = header2 & 7
    long_side = 5 if alpha else 7
    lx, ly = (long_side, steps) if landscape else (steps, long_side)
    if not lx or not ly:
        raise ValueError('thumbhash')
    return data, header, header2, alpha, lx, ly


def ratio(text):
    """Ungefähres Seitenverhältnis, Breite durch Höhe. 0 heißt unbekannt."""
    try:
        _, _, _, _, lx, ly = _read(text)
    except ValueError:
        return 0
    return lx / ly


def to_png(text, long_side=LONG_SIDE):
    """Unscharfes Bild als PNG. ValueError, wenn der Hash nicht stimmt."""
    data, header, header2, alpha, lx, ly = _read(text)
    l_dc = (header & 63) / 63.0
    p_dc = (header >> 6 & 63) / 31.5 - 1
    q_dc = (header >> 12 & 63) / 31.5 - 1
    l_scale = (header >> 18 & 31) / 31.0
    p_scale = (header2 >> 3 & 63) / 63.0
    q_scale = (header2 >> 9 & 63) / 63.0
    start, position = 6 if alpha else 5, [0]

    def channel(nx, ny, scale):
        """[(cx, cy, Stärke)], je Wert ein halbes Byte."""
        values = []
        for cy in range(ny):
            for cx in range(0 if cy else 1, nx):
                if cx * ny >= nx * (ny - cy):
                    break
                index = start + (position[0] >> 1)
                if index >= len(data):
                    raise ValueError('thumbhash')
                nibble = data[index] >> ((position[0] & 1) << 2) & 15
                position[0] += 1
                values.append((cx, cy, (nibble / 7.5 - 1) * scale))
        return values

    channels = [(l_dc, channel(max(3, lx), max(3, ly), l_scale)),
                (p_dc, channel(3, 3, p_scale * 1.25)),
                (q_dc, channel(3, 3, q_scale * 1.25))]
    if lx >= ly:
        width, height = long_side, max(1, int(round(long_side * ly / lx)))
    else:
        width, height = max(1, int(round(long_side * lx / ly))), long_side

    def waves(count):
        return [[math.cos(math.pi / count * (place + 0.5) * step) for step in range(8)]
                for place in range(count)]

    columns, rows = waves(width), waves(height)
    picture = bytearray()
    for row in rows:
        # Erst über die Zeile zusammenfassen, das spart den Großteil der Rechnung
        merged = []
        for base, values in channels:
            strengths = [0.0] * 8
            strengths[0] = base
            for cx, cy, value in values:
                strengths[cx] += value * row[cy] * 2
            merged.append([(cx, value) for cx, value in enumerate(strengths) if value])
        picture.append(0)       # PNG: Zeile ohne Filter
        for column in columns:
            light, p, q = [sum(value * column[cx] for cx, value in strengths)
                           for strengths in merged]
            blue = light - 2.0 / 3.0 * p
            red = (3 * light - blue + q) / 2.0
            for value in (red, red - q, blue):
                picture.append(0 if value <= 0 else 255 if value >= 1 else int(value * 255))
    return _png(width, height, bytes(picture))


def _png(width, height, rows):
    def chunk(kind, content):
        return (struct.pack('>I', len(content)) + kind + content
                + struct.pack('>I', zlib.crc32(kind + content) & 0xFFFFFFFF))
    return (b'\x89PNG\r\n\x1a\n'
            + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(rows, 1)) + chunk(b'IEND', b''))
