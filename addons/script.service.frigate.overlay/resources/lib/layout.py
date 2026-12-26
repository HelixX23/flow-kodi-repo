# -*- coding: utf-8 -*-
"""Größen und Positionen der Kacheln, ohne Kodi-Abhängigkeit."""
from collections import namedtuple

TOP_RIGHT, TOP_LEFT, BOTTOM_RIGHT, BOTTOM_LEFT = range(4)

Box = namedtuple('Box', 'x y width height')
TileLayout = namedtuple('TileLayout', 'frame image caption clock')

# Hochkant-Kameras (Türklingeln) sollen nicht den halben Bildschirm füllen
MAX_IMAGE_HEIGHT = 0.5
MAX_STACK_HEIGHT = 0.94


def jpeg_size(data):
    """Breite und Höhe aus dem JPEG-Kopf oder None."""
    position = 2
    while position + 9 < len(data):
        if data[position] != 0xFF:
            return None
        marker = data[position + 1]
        if marker == 0xFF:
            position += 1
            continue
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height = int.from_bytes(data[position + 5:position + 7], 'big')
            width = int.from_bytes(data[position + 7:position + 9], 'big')
            return (width, height) if width and height else None
        position += 2 + int.from_bytes(data[position + 2:position + 4], 'big')
    return None


def request_height(screen_width, width_percent, aspect):
    """Bildhöhe, die bei Frigate angefragt wird, passend zur Kachelgröße.

    Vielfache von 36 ergeben bei 16:9 glatte Bildbreiten.
    """
    wanted = screen_width * width_percent / 100.0 / aspect
    return int(min(1080, max(180, -(-wanted // 36) * 36)))


def arrange(screen_width, screen_height, aspects, position=TOP_RIGHT,
            width_percent=30, caption=True):
    """Berechnet die Kacheln. aspects: Seitenverhältnis je Kachel."""
    if not aspects:
        return []
    unit = screen_height / 1080.0
    margin = round(36 * unit)
    gap = round(18 * unit)
    border = max(2, round(4 * unit))
    caption_height = round(46 * unit) if caption else 0

    sizes = []
    for aspect in aspects:
        width = screen_width * width_percent / 100.0
        height = width / aspect
        limit = screen_height * MAX_IMAGE_HEIGHT
        if height > limit and aspect < 1.6:
            height = limit
            width = height * aspect
        sizes.append((width, height))

    # Passt der Stapel nicht auf den Schirm, werden alle Bilder gleich
    # verkleinert.
    fixed = len(sizes) * (2 * border + caption_height) + (len(sizes) - 1) * gap
    pictures = sum(height for _, height in sizes)
    available = screen_height * MAX_STACK_HEIGHT - fixed
    scale = min(1.0, available / pictures)
    sizes = [(round(width * scale), round(height * scale)) for width, height in sizes]

    right = position in (TOP_RIGHT, BOTTOM_RIGHT)
    bottom = position in (BOTTOM_RIGHT, BOTTOM_LEFT)
    result = []
    offset = margin if not bottom else screen_height - margin
    if len(sizes) > 1 and pictures * scale + fixed + 2 * margin > screen_height:
        spare = max(0, round((screen_height - pictures * scale - fixed) / 2))
        offset = spare if not bottom else screen_height - spare

    for width, height in sizes:
        total_width = width + 2 * border
        total_height = height + 2 * border + caption_height
        x = screen_width - margin - total_width if right else margin
        y = offset - total_height if bottom else offset
        offset = y - gap if bottom else y + total_height + gap
        frame = Box(x, y, total_width, total_height)
        image = Box(x + border, y + border, width, height)
        label = clock = None
        if caption:
            pad = round(12 * unit)
            clock_width = round(96 * unit)
            top = y + border + height
            text_width = width - 2 * pad
            if width >= 420 * unit:
                text_width -= pad + clock_width
                clock = Box(x + border + width - pad - clock_width, top,
                            clock_width, caption_height)
            # sonst zu schmal: Kameraname und Objekt sind wichtiger als die Uhr
            label = Box(x + border + pad, top, text_width, caption_height)
        result.append(TileLayout(frame, image, label, clock))
    return result
