"""Verify the Solcast strip independently of Kodi and the network."""
from datetime import datetime
import struct
import unittest
import zlib

from solcast_resources.lib.display import Surface, WHITE, GOLD, CYAN
from solcast_resources.lib.home_chart import draw_chart, CARD, LEFT, RIGHT, TOP, BOTTOM
from solcast_resources.lib.solar_model import build


MID = (LEFT + RIGHT) // 2
DAY = datetime(2026, 4, 21)


def pixel(img, x, y):
    p = y * img.stride + 1 + x * 4
    return bytes(img.pixels[p:p+4])


def render(*roofs, hour=12):
    now = DAY.replace(hour=hour)
    start = int(DAY.timestamp())
    series = [[(start + 1800*(i+1), power) for i, power in enumerate(roof)]
              for roof in roofs]
    img = Surface(1680, 256)
    img.box(0, 0, img.width, img.height, CARD)
    draw_chart(img, build(series, now.timestamp())[0], now)
    return img


class SurfaceTests(unittest.TestCase):
    def test_sizes_and_clipping(self):
        self.assertEqual(struct.unpack(">II", Surface().png()[16:24]), (1920, 1080))
        img = Surface(4, 3)
        img.box(-1, -2, 8, 8, CARD)
        img.shade(3, -1, 5, tuple(bytes([c])*6 for c in GOLD))
        img.stroke(-1, 0, 4, WHITE)
        img.stroke(4, 0, 4, WHITE)
        img.stroke(0, 0, 4, CYAN)
        self.assertEqual(pixel(img, 0, 0), CYAN)
        self.assertEqual(pixel(img, 3, 2), GOLD)
        png = img.png()
        self.assertEqual(struct.unpack(">II", png[16:24]), (4, 3))
        size = struct.unpack(">I", png[33:37])[0]
        rows = zlib.decompress(png[41:41+size])
        self.assertEqual(len(rows), 3 * 17)
        self.assertEqual(rows[::17], bytes(3))


class HomeChartTests(unittest.TestCase):
    def test_both_roofs_and_active_marker(self):
        roof = [0]*18 + [1]*12 + [0]*18
        other = [3*p for p in roof]
        img = render(roof, other)
        self.assertEqual(pixel(img, MID, TOP-4), WHITE)
        for power, ink in ((1, GOLD), (3, CYAN), (4, WHITE)):
            self.assertEqual(pixel(img, MID, round(BOTTOM-(BOTTOM-TOP)*power/4)), ink)
        self.assertNotEqual(pixel(img, MID+20, BOTTOM-10), CARD)
        for y in range(img.height):
            self.assertEqual(img.pixels[y*img.stride+4:(y+1)*img.stride:4], b"\xff"*img.width)
        self.assertEqual(pixel(render(roof, other, hour=8), LEFT+68, TOP-4), CARD)

    def test_single_roof_and_gaps(self):
        roof = [0]*18 + [1]*4 + [None]*4 + [1]*4 + [0]*18
        img = render(roof)
        self.assertEqual(pixel(img, LEFT, BOTTOM), GOLD)
        self.assertEqual(pixel(img, MID-135, TOP), GOLD)
        for y in range(TOP-4, BOTTOM+2):
            self.assertNotIn(pixel(img, MID, y), (WHITE, GOLD, CYAN))
        self.assertEqual(pixel(img, MID, BOTTOM-10), CARD)

    def test_zero_is_distinct_from_unknown(self):
        empty = render([])
        self.assertNotIn(GOLD, empty.pixels)
        self.assertNotEqual(empty.pixels, render([0]*48).pixels)
        self.assertEqual(pixel(render([0]*48), MID, BOTTOM), GOLD)


if __name__ == "__main__":
    unittest.main()
