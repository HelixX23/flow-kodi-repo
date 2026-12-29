"""Prüft die unabhängige Installation, Navigation und Gartenmotive der Vorschau."""
import re
import unittest
import xml.etree.ElementTree as ET
from itertools import product
from pathlib import Path


SKIN = Path(__file__).resolve().parents[1] / 'addons' / 'skin.zuhause.vorschau'
XML = SKIN / 'xml'


class ZuhauseVorschauTest(unittest.TestCase):
    def setUp(self):
        self.includes = ET.parse(XML / 'Includes_Zuhause.xml')
        self.choices = self.includes.findall("variable[@name='NB_WeatherBackground']/value")

    def test_home_and_fallback(self):
        addon = ET.parse(SKIN / 'addon.xml').getroot()
        self.assertEqual(addon.get('id'), SKIN.name)
        self.assertIsNotNone(addon.find("extension[@point='xbmc.gui.skin']"))
        self.assertIsNone(addon.find("requires/import[@addon='skin.zuhause']"))
        self.assertIsNotNone(ET.parse(XML / 'Includes.xml').find("include[@file='Includes_Zuhause.xml']"))
        home = ET.parse(XML / 'Home.xml')
        texture = next(t for t in home.iter('texture') if t.text == '$VAR[NB_WeatherBackground]')
        fallback = self.choices[-1]
        self.assertIsNone(fallback.get('condition'))
        self.assertEqual(fallback.text, 'zuhause/bg/garten.jpg')
        self.assertEqual(texture.get('fallback'), fallback.text)
        self.assertTrue((SKIN / 'media' / fallback.text).is_file())

    def test_no_frigate_or_home_assistant(self):
        manifest = ET.parse(SKIN / 'addon.xml')
        for dependency in manifest.findall('requires/import'):
            self.assertNotRegex(dependency.get('addon').lower(), r'frigate|homeassistant')
        # Kodi kann auch den Inhalt einer ausgeblendeten Liste abrufen.
        paths = list(XML.glob('*.xml')) + list(SKIN.glob('language/*/strings.po'))
        for path in paths:
            with self.subTest(file=path):
                text = path.read_text(encoding='utf-8').lower()
                self.assertIsNone(re.search(r'frigate|home ?assistant|nb_(?:no_)?(?:cameras|light)\b', text))

    def test_window_references(self):
        defined = {e.get('name') for path in XML.glob('*.xml')
                   for e in ET.parse(path).iter('expression')}
        directions = {'onleft', 'onright', 'onup', 'ondown'}
        for name in ('Home.xml', 'VideoOSD.xml', 'SkinSettings.xml', 'Includes_Zuhause.xml'):
            with self.subTest(window=name):
                text = (XML / name).read_text(encoding='utf-8')
                self.assertFalse(set(re.findall(r'\$EXP\[([^\]]+)\]', text)) - defined)
                root = ET.fromstring(text)
                if root.tag != 'window':
                    continue
                ids = {e.get('id') for e in root.iter('control')}
                ids.update(e.get('value') for e in root.findall(".//param[@name='id']"))
                if name == 'Home.xml':
                    # Auch die Ausdrücke für Favoriten und neue Filme verwenden Listen-IDs.
                    expressions = '\n'.join(e.text or '' for e in self.includes.iter('expression'))
                    containers = set(re.findall(r'Container\((\d+)\)', text + '\n' + expressions))
                    self.assertFalse(containers - ids)
                for node in root.iter():
                    action = node.get('name') if node.tag == 'param' else node.tag
                    if action in directions:
                        target = node.get('value', node.text)
                        if target and target.isdigit():
                            self.assertIn(target, ids)

    def test_first_matching_scene(self):
        seasons = {'fruehling': 'spring', 'sommer': 'summer', 'herbst': 'autumn', 'winter': 'winter'}
        # Bei starker Bewölkung treffen beide Wolkenbedingungen zu.
        weather = {'klar': (), 'leicht': ('nb_cloudy',), 'stark': ('nb_cloudy', 'nb_overcast'),
                   'regen': ('nb_rain',), 'schnee': ('nb_snow',), 'nebel': ('nb_fog',),
                   'gewitter': ('nb_storm',)}
        # Die Dämmerung kann vor oder nach dem Sonnenuntergang liegen.
        times = [('tag', ()), ('abend', ('nb_dusk',)), ('abend', ('nb_dusk', 'nb_night')),
                 ('nacht', ('nb_night',))]
        defined = {'$EXP[' + e.get('name') + ']' for e in self.includes.iter('expression')}
        # Vor der Automatik kommen vier eigene Fotos, Panorama und festes Gartenbild.
        scenes = self.choices[6:-1]
        self.assertEqual(len(scenes), 84)
        rules = []
        for scene in scenes:
            terms = {term.strip() for term in scene.get('condition').split('+')}
            self.assertFalse(terms - defined, scene.text)
            rules.append((terms, scene.text))

        for season, sky, (time, light) in product(seasons, weather, times):
            expected = f'zuhause/bg/{season}/{sky}-{time}.jpg'
            with self.subTest(image=expected, light=light):
                active = {'$EXP[zh_' + seasons[season] + '_active]'}
                active.update('$EXP[' + name + ']' for name in weather[sky] + light)
                actual = next((path for terms, path in rules if terms <= active), None)
                self.assertEqual(actual, expected)
                self.assertTrue((SKIN / 'media' / expected).is_file())
