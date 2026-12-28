"""Tests des Addons „Fotorahmen für Immich“, soweit sie ohne Kodi laufen."""
import importlib.util
import random
import re
import struct
import sys
import threading
import time
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_immich as fake  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ADDON = ROOT / 'addons' / 'screensaver.immich.photos'

# Die Addons nennen ihr Paket alle „resources.lib“, deshalb hier ein eigener Name
_spec = importlib.util.spec_from_file_location(
    'immich_lib', str(ADDON / 'resources' / 'lib' / '__init__.py'),
    submodule_search_locations=[str(ADDON / 'resources' / 'lib')])
sys.modules['immich_lib'] = importlib.util.module_from_spec(_spec)

from immich_lib import captions, client as immich, deck, thumbhash  # noqa: E402

ERROR = immich.ImmichError


def photo(name, taken=''):
    return immich.Photo(name, taken, '', '', '')


class ClientTest(unittest.TestCase):
    def start(self, major=3):
        server = fake.FakeImmich(major)
        self.addCleanup(server.stop)
        return server

    def client(self, server, key=fake.KEY):
        return immich.Immich(server.url, key, timeout=5)

    def fails_with(self, reason, call, *arguments):
        with self.assertRaises(ERROR) as caught:
            call(*arguments)
        self.assertEqual(caught.exception.reason, reason)

    def test_addresses(self):
        for raw, expected in (
                ('192.168.1.10', 'http://192.168.1.10:2283'),
                ('nas:8080/', 'http://nas:8080'),
                ('https://fotos.example.com/albums', 'https://fotos.example.com'),
                ('', '')):
            self.assertEqual(immich.normalize_url(raw), expected)
        for raw in ('ftp://nas', 'nas:abc', 'http://'):
            with self.assertRaises(ValueError):
                immich.normalize_url(raw)

    def test_own_and_shared_albums(self):
        for major in (2, 3, 4):
            albums = self.client(self.start(major)).albums()
            self.assertEqual([album.name for album in albums], ['Familie', 'Fernseher', 'Leer'])

    def test_only_photos_of_the_album(self):
        for major in (2, 3, 4):
            client = self.client(self.start(major))
            self.assertEqual([item.id for item in client.photos(fake.OWN)], ['foto-1', 'foto-2'])
            self.assertEqual([item.id for item in client.photos(fake.SHARED)], ['foto-4'])
            self.assertEqual(client.photos(fake.EMPTY), [])
        self.assertEqual(client.photos(fake.OWN)[0][1:4],
                         ('2011-08-02T18:30:00.000Z', 'Rom', 'Italy'))

    def test_large_album_comes_in_pages(self):
        server = self.start()
        server.albums[fake.OWN] = ('Viele', [fake.asset(number) for number in range(2500)])
        self.assertEqual(len({item.id for item in self.client(server).photos(fake.OWN)}), 2500)

    def test_picture(self):
        server = self.start()
        self.assertEqual(self.client(server).picture('foto-1'), b'bild')
        self.assertEqual(server.requests[-1][1], '/api/assets/foto-1/thumbnail?size=preview')

    def test_picture_format(self):
        self.assertEqual(immich.picture_suffix(b'RIFF\x00\x00\x00\x00WEBPVP8 '), '.webp')
        self.assertEqual(immich.picture_suffix(b'\x89PNG\r\n'), '.png')
        self.assertEqual(immich.picture_suffix(b'\xff\xd8\xff\xe0'), '.jpg')

    def test_error_reasons(self):
        server = self.start()
        server.missing.add('foto-1')
        self.fails_with(ERROR.NOT_FOUND, self.client(server).picture, 'foto-1')
        self.fails_with(ERROR.NOT_FOUND, self.client(server).photos, 'weg')
        self.fails_with(ERROR.AUTH, self.client(server, 'falsch').albums)
        self.fails_with(ERROR.AUTH, self.client(server, 'mit\nUmbruch').albums)
        server.permissions.remove('album.read')
        self.fails_with(ERROR.PERMISSION, self.client(server).albums)
        self.fails_with(ERROR.TOO_OLD, self.client(self.start(1)).albums)
        self.fails_with(ERROR.UNREACHABLE, immich.Immich('http://127.0.0.1:1', 'x').albums)

    def test_sign_in_creates_a_key_that_can_only_read(self):
        server = self.start()
        client = self.client(server, '')
        self.assertEqual(client.create_key(fake.EMAIL, fake.PASSWORD, 'Kodi'), fake.KEY)
        paths = [path for _, path, _ in server.requests]
        self.assertEqual(paths, ['/api/server/version', '/api/auth/login', '/api/api-keys',
                                 '/api/auth/logout'])
        permissions = server.requests[2][2]['permissions']
        self.assertTrue(permissions)
        for permission in permissions:
            self.assertRegex(permission, r'\.(read|view)$')
        self.fails_with(ERROR.LOGIN, client.create_key, fake.EMAIL, 'falsch', 'Kodi')
        self.fails_with(ERROR.LOGIN, client.create_key, 'keine-adresse', 'x', 'Kodi')

    def test_abort_ends_a_running_download(self):
        server = self.start()
        server.hold = threading.Event()
        client = immich.Immich(server.url, fake.KEY, timeout=15)
        reasons = []

        def load():
            try:
                client.picture('foto-1')
            except ERROR as error:
                reasons.append(error.reason)

        thread = threading.Thread(target=load)
        thread.start()
        while not server.requests:
            time.sleep(0.01)
        client.abort()
        thread.join(3)
        self.assertEqual(reasons, [ERROR.UNREACHABLE])


class DeckTest(unittest.TestCase):
    photos = [photo(name, '20{}'.format(year)) for name, year in
              (('a', 12), ('b', 10), ('c', 11), ('d', 13))]

    def draw(self, pile, count):
        return ''.join(pile.next().id for _ in range(count))

    def test_random_shows_everything_before_repeating(self):
        for seed in range(50):
            pile = deck.Deck(chance=random.Random(seed))
            pile.update(self.photos)
            drawn = self.draw(pile, 12)
            for start in (0, 4, 8):
                self.assertEqual(sorted(drawn[start:start + 4]), list('abcd'))
            self.assertNotRegex(drawn, r'(.)\1')

    def test_by_date_continues_where_it_ended(self):
        pile = deck.Deck(deck.OLDEST_FIRST)
        pile.update(self.photos)
        self.assertEqual(self.draw(pile, 5), 'bcadb')
        pile = deck.Deck(deck.OLDEST_FIRST, 'c')
        pile.update(self.photos)
        self.assertEqual(self.draw(pile, 3), 'adb')
        pile = deck.Deck(deck.NEWEST_FIRST, 'unbekannt')
        pile.update(self.photos)
        self.assertEqual(self.draw(pile, 5), 'dacbd')

    def test_changes_in_the_album(self):
        for order in (deck.RANDOM, deck.OLDEST_FIRST, deck.NEWEST_FIRST):
            pile = deck.Deck(order)
            pile.update(self.photos)
            pile.next()
            pile.next()
            pile.update([self.photos[0], self.photos[3], photo('neu', '2009')])
            self.assertEqual(set(self.draw(pile, 6)) - set('neu'), {'a', 'd'})
            pile.update([])
            self.assertIsNone(pile.next())

    def test_removed_photo_keeps_the_place(self):
        pile = deck.Deck(deck.OLDEST_FIRST)
        pile.update(self.photos)
        self.assertEqual(self.draw(pile, 2), 'bc')
        pile.update([item for item in self.photos if item.id != 'c'])
        self.assertEqual(self.draw(pile, 2), 'ad')


class ThumbhashTest(unittest.TestCase):
    # Vergleichswerte aus dem Original in JavaScript (npm-Paket thumbhash 0.1.1)
    HASH = 'mTgKHYZpd4d7iIdwiJd6hnmEkGcI'
    SIZE = (32, 23)
    PIXELS = {0: (85, 87, 104),
              31: (37, 55, 80),
              245: (154, 118, 112),
              384: (177, 115, 91),
              735: (43, 44, 45)}

    @staticmethod
    def pixels(png):
        width, height = struct.unpack('>II', png[16:24])
        length = struct.unpack('>I', png[33:37])[0]
        rows = zlib.decompress(png[41:41 + length])
        return width, height, [
            tuple(rows[y * (width * 3 + 1) + 1 + x * 3:][:3])
            for y in range(height) for x in range(width)]

    def test_same_colors_as_the_original(self):
        width, height, pixels = self.pixels(thumbhash.to_png(self.HASH, 32))
        self.assertEqual((width, height), self.SIZE)
        for place, expected in self.PIXELS.items():
            for mine, original in zip(pixels[place], expected):
                self.assertAlmostEqual(mine, original, delta=1)

    def test_ratio(self):
        self.assertGreater(thumbhash.ratio(self.HASH), 1.2)
        self.assertEqual(thumbhash.ratio(''), 0)

    def test_broken_hash(self):
        for text in ('', 'abc', '!!!!', self.HASH[:12]):
            with self.assertRaises(ValueError):
                thumbhash.to_png(text)


class CaptionTest(unittest.TestCase):
    def test_date(self):
        def german(number):
            return {8: 'August'}[number]
        pattern = '{day}. {month} {year}'
        self.assertEqual(captions.date_text('2023-08-04T10:00:00Z', pattern, german),
                         '4. August 2023')
        for broken in ('', '2023', '2023-13-01', 'abcd-ef-gh'):
            self.assertEqual(captions.date_text(broken, pattern, german), '')

    def test_place(self):
        self.assertEqual(captions.place_text(immich.Photo('x', '', 'Rom', 'Italy', '')),
                         'Rom, Italy')
        self.assertEqual(captions.place_text(immich.Photo('x', '', '', 'Italy', '')), 'Italy')

    def test_german_country(self):
        for country, expected in (('Italy', 'Rom, Italien'), ('Atlantis', 'Rom, Atlantis'),
                                  ('', 'Rom')):
            self.assertEqual(
                captions.place_text(immich.Photo('x', '', 'Rom', country, ''), True), expected)


class TextTest(unittest.TestCase):
    def test_every_text_exists_in_both_languages(self):
        used = set(re.findall(r'(?:label|help|heading)[=>]"?(\d{5})',
                              (ADDON / 'resources' / 'settings.xml').read_text('utf-8')))
        for path in (ADDON / 'resources' / 'lib').glob('*.py'):
            used.update(re.findall(r'\b30\d{3}\b', path.read_text('utf-8')))
        for language in ('de_de', 'en_gb'):
            text = (ADDON / 'resources' / 'language' / ('resource.language.' + language)
                    / 'strings.po').read_text('utf-8')
            self.assertEqual(used, set(re.findall(r'msgctxt "#(\d+)"', text)))


if __name__ == '__main__':
    unittest.main()
