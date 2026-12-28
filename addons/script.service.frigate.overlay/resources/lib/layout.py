# -*- coding: utf-8 -*-
"""Größen und Positionen der Kacheln, ohne Kodi-Abhängigkeit."""
from collections import namedtuple

TOP_RIGHT, TOP_LEFT, BOTTOM_RIGHT, BOTTOM_LEFT, CENTER = range(5)
RIGHT_SIDE = (TOP_RIGHT, BOTTOM_RIGHT)
LEFT_SIDE = (TOP_LEFT, BOTTOM_LEFT)
BOTTOM_SIDE = (BOTTOM_RIGHT, BOTTOM_LEFT)
OPPOSITE = {TOP_RIGHT: BOTTOM_RIGHT, BOTTOM_RIGHT: TOP_RIGHT,
            TOP_LEFT: BOTTOM_LEFT, BOTTOM_LEFT: TOP_LEFT}
BESIDE = {TOP_RIGHT: TOP_LEFT, TOP_LEFT: TOP_RIGHT,
          BOTTOM_RIGHT: BOTTOM_LEFT, BOTTOM_LEFT: BOTTOM_RIGHT}

Box = namedtuple('Box', 'x y width height')
Wish = namedtuple('Wish', 'aspect position percent')
TileLayout = namedtuple('TileLayout', 'frame image caption clock')

# Hochkant-Kameras (Türklingeln) sollen nicht den halben Bildschirm füllen
MAX_IMAGE_HEIGHT = 0.5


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


def arrange(screen_width, screen_height, wishes, caption=True):
    """Berechnet die Kacheln in der Reihenfolge der Wünsche.

    Jede Ecke bekommt ihren eigenen Stapel. Sind mehrere Ecken belegt, teilen
    sie sich den Platz, damit sich nichts überdeckt. Nur die Mitte liegt
    bewusst über allem.
    """
    used = {wish.position for wish in wishes}
    result = [None] * len(wishes)
    for position in used:
        members = [index for index, wish in enumerate(wishes) if wish.position == position]
        share = 0.5 if OPPOSITE.get(position) in used else 1.0
        both_sides = used.intersection(RIGHT_SIDE) and used.intersection(LEFT_SIDE)
        widest = 0.5 if both_sides and position != CENTER else 1.0
        stack = _stack(screen_width, screen_height, [wishes[index] for index in members],
                       position, caption, share, widest)
        for index, tile in zip(members, stack):
            result[index] = tile
    return result


def _stack(screen_width, screen_height, wishes, position, caption, share, widest):
    unit = screen_height / 1080.0
    margin = round(36 * unit)
    gap = round(18 * unit)
    border = max(2, round(4 * unit))
    caption_height = round(46 * unit) if caption else 0

    sizes = []
    for wish in wishes:
        width = min(screen_width * wish.percent / 100.0,
                    screen_width * widest - 2 * margin - 2 * border)
        height = width / wish.aspect
        limit = screen_height * MAX_IMAGE_HEIGHT
        if height > limit and wish.aspect < 1.6:
            height = limit
            width = height * wish.aspect
        sizes.append((width, height))

    # Passt der Stapel nicht, werden alle Bilder gleich verkleinert
    room = screen_height * share - (2 if share == 1.0 else 1.5) * margin
    fixed = len(sizes) * (2 * border + caption_height) + (len(sizes) - 1) * gap
    scale = min(1.0, (room - fixed) / sum(height for _, height in sizes))
    sizes = [(int(width * scale), int(height * scale)) for width, height in sizes]

    bottom = position in BOTTOM_SIDE
    offset = screen_height - margin if bottom else margin
    if position == CENTER:
        offset = round((screen_height - fixed - sum(height for _, height in sizes)) / 2)

    tiles = []
    for width, height in sizes:
        total_width = width + 2 * border
        total_height = height + 2 * border + caption_height
        if position in RIGHT_SIDE:
            x = screen_width - margin - total_width
        elif position == CENTER:
            x = round((screen_width - total_width) / 2)
        else:
            x = margin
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
        tiles.append(TileLayout(frame, image, label, clock))
    return tiles


# -- Kameraübersicht -----------------------------------------------------------

GridCell = namedtuple('GridCell', 'frame image caption')
GRID = Box(90, 128, 1740, 800)      # Fläche bei 1920 x 1080
GRID_GAP, GRID_CAPTION, GRID_BORDER = 22, 46, 5
PER_PAGE = 12


def grid_shape(count):
    """Spalten und Zeilen, bei denen die Bilder möglichst groß werden."""
    for limit, shape in ((1, (1, 1)), (2, (2, 1)), (4, (2, 2)), (6, (3, 2)), (9, (3, 3))):
        if count <= limit:
            return shape
    return 4, 3


def grid(count):
    """Felder einer Seite, in der Mitte der Fläche ausgerichtet."""
    columns, rows = grid_shape(count)
    width = (GRID.width - GRID_GAP * (columns - 1)) // columns
    height = (GRID.height - GRID_GAP * (rows - 1)) // rows
    border = 2 * GRID_BORDER
    picture = min(height - GRID_CAPTION - border, int((width - border) * 9 / 16.0))
    width = int(picture * 16 / 9.0) + border
    height = picture + GRID_CAPTION + border
    left = GRID.x + (GRID.width - columns * width - (columns - 1) * GRID_GAP) // 2
    top = GRID.y + (GRID.height - rows * height - (rows - 1) * GRID_GAP) // 2
    cells = []
    for number in range(min(count, columns * rows)):
        x = left + number % columns * (width + GRID_GAP)
        y = top + number // columns * (height + GRID_GAP)
        cells.append(GridCell(
            Box(x, y, width, height),
            Box(x + GRID_BORDER, y + GRID_BORDER, width - border, picture),
            Box(x + GRID_BORDER + 14, y + GRID_BORDER + picture,
                width - border - 28, GRID_CAPTION)))
    return cells


def grid_step(index, direction, count, columns, extras):
    """Nächstes Feld. Ab „count“ folgen die Knöpfe unter dem Raster."""
    if index >= count:
        if direction == 'up' and count:
            return min(count - 1, (count - 1) // columns * columns + index - count)
        step = {'left': -1, 'right': 1}.get(direction, 0)
        return max(count, min(count + extras - 1, index + step))
    if direction in ('left', 'right'):
        return max(0, min(count - 1, index + (1 if direction == 'right' else -1)))
    if direction == 'up':
        return index - columns if index >= columns else index
    if index + columns < count:
        return index + columns
    if index // columns < (count - 1) // columns:
        return count - 1        # darunter ist die Zeile kürzer
    return count + min(extras - 1, index % columns) if extras else index


# -- Kamera-Knopf in der Playerleiste ---------------------------------------------

BUTTON_SIZE = 76    # Kantenlänge bei 1080 Zeilen, so groß wie die Nachbarn in Estuary

# Mittelpunkt als Anteil der Fläche, längster passender Name zählt
BUTTON_PLACES = {
    'skin.estuary': (0.353, 0.952),
    'skin.estuary.modv2': (0.611, 0.966),
    'skin.embuary': (0.375, 0.958),
}
BUTTON_ANYWHERE = (0.5, 0.78)   # über der Leiste, da ist meistens Platz
# Diese Oberflächen haben in ihrer Leiste schon einen Knopf für die Kameras. Er
# ruft RunScript(script.service.frigate.overlay,bar) auf.
OWN_BUTTON = ('skin.nachtblau',)


def button_place(skin, saved):
    """Mittelpunkt des Knopfs: selbst gewählt, bekannt oder irgendwo."""
    own = saved.get(skin)
    if isinstance(own, (list, tuple)) and len(own) == 2:
        try:
            return tuple(max(0.0, min(1.0, float(value))) for value in own)
        except (TypeError, ValueError):
            pass
    known = [name for name in BUTTON_PLACES
             if skin == name or skin.startswith((name + '.', name + '-'))]
    return BUTTON_PLACES[max(known, key=len)] if known else BUTTON_ANYWHERE


def button_box(place, percent, width, height):
    """(x, y, Kantenlänge) in den Einheiten eines Fensters."""
    size = int(round(BUTTON_SIZE * percent / 100.0 * height / 1080.0))
    return (int(round(place[0] * width - size / 2.0)),
            int(round(place[1] * height - size / 2.0)), size)
