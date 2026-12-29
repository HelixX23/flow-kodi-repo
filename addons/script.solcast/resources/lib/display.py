"""Small RGBA drawing layer for Kodi's ControlImage. No PIL or skin fonts required."""
import base64
import functools
import gzip
import json
import math
import os
import struct
import zlib

W, H = 1920, 1080
STRIDE = W * 4 + 1  # PNG filter byte, then one RGBA scan line
WHITE = bytes.fromhex("f9fbffff")
GOLD = bytes.fromhex("ffbb48ff")
CYAN = bytes.fromhex("49dce8ff")
PALE = bytes.fromhex("c3cedbff")
DARK = bytes.fromhex("101d2bff")
ACCENTS = (WHITE, GOLD, CYAN)


def _chunk(tag, data):
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))


@functools.lru_cache(maxsize=1)
def _glyphs():
    with gzip.open(os.path.join(os.path.dirname(os.path.dirname(__file__)), "glyphs.json.gz"), "rt",
                   encoding="utf-8") as f:
        return json.load(f)


@functools.lru_cache(maxsize=768)
def _rgba(font, char, ink, bg):
    _, dx, dy, width, mask = _glyphs()[font][char]
    if not width:
        return 0, 0, ()
    alpha = base64.b64decode(mask)
    buf = bytearray(ink * len(alpha))
    if bg:
        for i in range(3):
            lut = bytes(round((a * ink[i] + (255 - a) * bg[i]) / 255) for a in range(256))
            buf[i::4] = alpha.translate(lut)
    else:
        buf[3::4] = alpha
    return dx, dy, tuple(bytes(buf[i:i+width*4]) for i in range(0, len(buf), width*4))


def _width(atlas, chars, spacing):
    return sum(atlas[char][0] for char in chars) + spacing * max(0, len(chars) - 1)


def measure(value, font, spacing=0):
    atlas = _glyphs()[font]
    return _width(atlas, [c if c in atlas else '?' for c in value], spacing)


class Surface:
    def __init__(self):
        self.pixels = bytearray(STRIDE * H)

    def png(self):
        if len(self.pixels) != H * STRIDE:
            raise ValueError("Invalid RGBA frame size")
        head = struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0)
        return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", head) +
                _chunk(b"IDAT", zlib.compress(self.pixels, 1)) + _chunk(b"IEND", b""))

    def box(self, x, y, w, h, color, radius=0):
        x, y, w, h = round(x), round(y), round(w), round(h)
        if w < 1 or h < 1:
            return
        r = min(radius, w / 2, h / 2)
        if len(color) != 4:
            raise ValueError("Expected RGBA color")
        bar = color * w
        for line in range(max(-y, 0), min(h, H-y)):
            edge = max(0, r-min(line, h-line-1)-.5)
            inset = round(r-math.sqrt(max(0, r*r-edge*edge))) if edge else 0
            left, right = max(0, x+inset), min(W, x+w-inset)
            if right > left:
                p = (line+y)*STRIDE + left*4 + 1
                n = (right-left)*4
                self.pixels[p:p+n] = bar[:n]

    def dot(self, x, y, radius, color):
        self.box(x-radius, y-radius, radius*2, radius*2, color, radius)

    def glyph(self, x, y, font, char, ink, bg=None):
        dx, dy, rows = _rgba(font, char, ink, bg)
        if not rows:
            return
        x, y = round(x) + dx, round(y) + dy
        n = len(rows[0])
        if x < 0 or y < 0 or x*4+n > W*4 or y+len(rows) > H:
            return
        offset = 1 + x * 4 + y * STRIDE
        for row in rows:
            self.pixels[offset:offset+n] = row
            offset += STRIDE

    def text(self, value, x, y, font, color=WHITE, align="left", spacing=0, maximum=None, bg=None):
        atlas = _glyphs()[font]
        chars = [c if c in atlas else "?" for c in str(value)]
        w = _width(atlas, chars, spacing)
        if maximum and w > maximum and "…" in atlas:
            while chars and _width(atlas, chars + ["…"], spacing) > maximum:
                chars.pop()
            chars.append("…")
            w = _width(atlas, chars, spacing)
        if align == "right":
            x -= w
        elif align == "center":
            x -= w/2
        for char in chars:
            self.glyph(x, y, font, char, color, bg)
            x += atlas[char][0] + spacing
        return w

    def shade(self, x, top, bottom, column):
        # Write one vertical span using four C-level strided assignments.
        n = bottom - top
        if n <= 0:
            return
        offset = 1 + x*4 + top*STRIDE
        for channel in range(4):
            p = offset + channel
            self.pixels[p:p+n*STRIDE:STRIDE] = column[channel][-n:]

    def stroke(self, x, y, thickness, ink):
        first, last = y-thickness/2, y+thickness/2
        a, b = math.ceil(first), math.floor(last)
        p = x*4+1+a*STRIDE
        pixels = self.pixels
        pixels[p-STRIDE:p-STRIDE+4] = ink[:3] + bytes([round((a-first)*255)])
        for _ in range(b-a):
            pixels[p:p+4] = ink
            p += STRIDE
        pixels[p:p+4] = ink[:3] + bytes([round((last-b)*255)])
