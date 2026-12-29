"""Prüft die unabhängige Installation und Bildauswahl von Zuhause."""
import datetime
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path


SKIN = Path(__file__).resolve().parents[1] / 'addons' / 'skin.zuhause'
XML = SKIN / 'xml'


class ZuhauseTest(unittest.TestCase):
    def test_package(self):
        manifest = ET.parse(SKIN / 'addon.xml').getroot()
        self.assertEqual(manifest.get('id'), SKIN.name)
        self.assertIsNotNone(manifest.find("extension[@point='xbmc.gui.skin']"))
        self.assertIsNone(manifest.find("requires/import[@addon='skin.nachtblau']"))
        for asset in manifest.findall('extension/assets/*'):
            self.assertTrue((SKIN / asset.text).is_file(), asset.text)
        for tag in ET.parse(XML / 'Font.xml').iter('filename'):
            if tag.text != 'arial.ttf':
                self.assertTrue((SKIN / 'fonts' / tag.text).is_file(), tag.text)

    def test_windows_and_assets(self):
        labels = set()
        for path in sorted(XML.glob('*.xml')):
            with self.subTest(path=path.name):
                for include in ET.parse(path).iter('include'):
                    if 'file' in include.attrib:
                        self.assertTrue((XML / include.get('file')).is_file(), include.get('file'))
                text = path.read_text(encoding='utf-8')
                self.assertNotIn('nachtblau/', text.lower())
                for image in re.findall(r'zuhause/[\w/.-]+\.(?:png|jpg)', text):
                    self.assertTrue((SKIN / 'media' / image).is_file(), image)
                for playlist in re.findall(r'special://skin/(playlists/[\w.-]+)', text):
                    ET.parse(SKIN / playlist)
                labels.update(re.findall(r'\$LOCALIZE\[(317\d\d)\]', text))
        self.assertIn('31718', labels)
        for lang in ('de_de', 'en_gb'):
            path = SKIN / 'language' / ('resource.language.' + lang) / 'strings.po'
            entries = re.findall(r'^msgctxt "#(317\d\d)"\nmsgid "(.+)"\nmsgstr "(.*)"',
                                 path.read_text(encoding='utf-8'), re.M)
            available = {n for n, en, de in entries if en and (de or lang == 'en_gb')}
            self.assertFalse(labels - available, (lang, labels - available))

    def test_home_light_is_optional(self):
        home = ET.parse(XML / 'Home.xml')
        light = next(c for c in home.iter('control')
                     if c.findtext('texture') == 'colors/white.png'
                     and c.find('texture').get('colordiffuse') == '$VAR[ZH_Light]')
        self.assertIn('!Skin.HasSetting(zh_neutral)', light.findtext('visible'))
        self.assertIn('nb_night', light.findtext('visible'))
        self.assertIn('nb_dusk', light.findtext('visible'))
        self.assertIn('Skin.ToggleSetting(zh_neutral)', [
            node.text for node in ET.parse(XML / 'SkinSettings.xml').iter('onclick')])

    def test_photo_selection(self):
        includes = ET.parse(XML / 'Includes_Zuhause.xml')
        choices = includes.findall("variable[@name='NB_WeatherBackground']/value")
        panorama, default = choices[-2:]
        self.assertEqual(default.text, 'zuhause/bg/garten.jpg')
        self.assertIsNone(default.get('condition'))
        self.assertEqual(panorama.text, 'zuhause/bg/horizont.jpg')
        self.assertEqual(panorama.get('condition'), 'Skin.HasSetting(zh_panorama)')
        actions = {node.text for node in ET.parse(XML / 'SkinSettings.xml').iter('onclick')}
        self.assertIn('Skin.ToggleSetting(zh_panorama)', actions)
        self.assertIn('Skin.ToggleSetting(zh_fixed)', actions)
        calendar = {}
        for choice in choices[:-2]:
            match = re.fullmatch(
                r'!Skin.HasSetting\(zh_fixed\) \+ (!?)System.Date\((\d\d-\d\d),(\d\d-\d\d)\)'
                r' \+ Skin.String\(zh_(\w+)\)', choice.get('condition'))
            self.assertIsNotNone(match, choice.attrib)
            inverse, start, end, season = match.groups()
            self.assertIn('Skin.SetImage(zh_' + season + ')', actions)
            self.assertIn('Skin.Reset(zh_' + season + ')', actions)
            self.assertEqual(choice.text, '$INFO[Skin.String(zh_' + season + ')]')
            calendar[season] = (bool(inverse), start, end)
        # Alle Tage eines Schaltjahrs, einschließlich des Jahreswechsels.
        for offset in range(366):
            day = datetime.date(2024, 1, 1) + datetime.timedelta(days=offset)
            key = day.strftime('%m-%d')
            matches = [name for name, (inv, a, b) in calendar.items() if (a <= key < b) != inv]
            expected = ('winter', 'spring', 'summer', 'autumn')[day.month % 12 // 3]
            self.assertEqual(matches, [expected], key)
