"""Prüft den Skin „Nachtblau“ auf Fehler, die Kodi erst beim Anzeigen bemerkt."""
import re
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path

SKIN = Path(__file__).resolve().parent.parent / 'addons' / 'skin.nachtblau'
WINDOWS = sorted((SKIN / 'xml').glob('*.xml'))


def strings(language):
    path = SKIN / 'language' / 'resource.language.{}'.format(language) / 'strings.po'
    text = path.read_text(encoding='utf-8')
    return dict(re.findall(r'^msgctxt "#(\d+)"\nmsgid "(?:.*)"\nmsgstr "(.*)"', text, re.M))


class SkinTest(unittest.TestCase):
    def test_every_file_is_valid_xml(self):
        self.assertTrue(WINDOWS)
        for path in WINDOWS + sorted((SKIN / 'playlists').glob('*.xsp')):
            with self.subTest(path.name):
                ElementTree.parse(path)

    def test_own_images_exist(self):
        for path in WINDOWS:
            for name in re.findall(r'nachtblau/[\w/.-]+\.(?:png|jpg)', path.read_text(encoding='utf-8')):
                with self.subTest(file=path.name, image=name):
                    self.assertTrue((SKIN / 'media' / name).is_file())

    def test_playlists_exist(self):
        for path in WINDOWS:
            for name in re.findall(r'special://skin/(playlists/[\w.-]+)', path.read_text(encoding='utf-8')):
                with self.subTest(file=path.name, playlist=name):
                    self.assertTrue((SKIN / name).is_file())

    def test_own_texts_exist_in_both_languages(self):
        german, english = strings('de_de'), strings('en_gb')
        used = set()
        for path in WINDOWS:
            used.update(re.findall(r'\b(317\d\d)\b', path.read_text(encoding='utf-8')))
        self.assertTrue(used)
        for number in sorted(used):
            with self.subTest(number):
                self.assertIn(number, english)
                self.assertTrue(german.get(number))

    def test_fonts_exist(self):
        root = ElementTree.parse(SKIN / 'xml' / 'Font.xml').getroot()
        for name in {element.text for element in root.iter('filename')} - {'arial.ttf'}:
            with self.subTest(name):
                self.assertTrue((SKIN / 'fonts' / name).is_file())


if __name__ == '__main__':
    unittest.main()
