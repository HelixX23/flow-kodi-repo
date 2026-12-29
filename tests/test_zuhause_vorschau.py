"""Prüft die getrennte Installation und die 84 Gartenmotive der Vorschau."""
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
