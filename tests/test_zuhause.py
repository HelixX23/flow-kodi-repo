"""Prüft die Installation, Navigation, Solarprognose und Bildauswahl von Zuhause."""
import datetime
import re
import unittest
import xml.etree.ElementTree as ET
from itertools import product
from pathlib import Path


ADDONS = Path(__file__).resolve().parents[1] / 'addons'
# Kodi erkennt das Update der ursprünglichen Zuhause-Installation an dieser ID.
SKIN = ADDONS / 'skin.zuhause'
XML = SKIN / 'xml'


class ZuhauseTest(unittest.TestCase):
    def setUp(self):
        self.includes = ET.parse(XML / 'Includes_Zuhause.xml')
        self.choices = self.includes.findall("variable[@name='NB_WeatherBackground']/value")

    def test_single_zuhause_skin(self):
        packages = []
        for path in ADDONS.glob('*/addon.xml'):
            addon = ET.parse(path).getroot()
            if addon.find("extension[@point='xbmc.gui.skin']") is None:
                continue
            if addon.get('id').startswith('skin.zuhause') or addon.get('name') == 'Zuhause':
                packages.append((path.parent, addon.get('id'), addon.get('name')))
        self.assertEqual(packages, [(SKIN, 'skin.zuhause', 'Zuhause')])

    def test_package(self):
        manifest = ET.parse(SKIN / 'addon.xml').getroot()
        self.assertEqual(manifest.get('id'), SKIN.name)
        self.assertIsNotNone(manifest.find("extension[@point='xbmc.gui.skin']"))
        for skin_id in ('skin.nachtblau', 'skin.zuhause.vorschau', 'skin.zuhause'):
            self.assertIsNone(manifest.find(f"requires/import[@addon='{skin_id}']"))
        self.assertIsNotNone(ET.parse(XML / 'Includes.xml').find("include[@file='Includes_Zuhause.xml']"))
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

    def test_widelist_is_first_video_list_and_poster_grid_can_still_be_selected(self):
        video = ET.parse(XML / 'MyVideoNav.xml')
        views = video.findtext('views').split(',')
        self.assertEqual(views[0], '55')
        self.assertEqual(len(views), len(set(views)))
        self.assertIn('50', views)
        for view_id, name in (('55', 'View_55_WideList'), ('56', 'View_56_Zuhause')):
            self.assertIn(view_id, views)
            self.assertIn(name, [node.text for node in video.iter('include')])
            layout = ET.parse(XML / (name + '.xml'))
            control = layout.find(f".//control[@id='{view_id}']")
            # Kodi speichert den Ansichtstyp zusammen mit der ID je Pfad.
            self.assertEqual(control.findtext('viewtype'), 'list')
            if view_id == '55':
                self.assertIsNone(control.find('visible'))
        self.assertNotIn('container.setviewmode', ET.tostring(video.getroot(), encoding='unicode').lower())

    def test_home_light_is_optional(self):
        home = ET.parse(XML / 'Home.xml')
        light = next(c for c in home.iter('control')
                     if c.findtext('texture') == 'colors/white.png'
                     and c.find('texture').get('colordiffuse') == '$VAR[ZH_Light]')
        self.assertIn('$EXP[zh_apply_light]', light.findtext('visible'))
        apply_light = self.includes.findtext("expression[@name='zh_apply_light']")
        self.assertIn('!Skin.HasSetting(zh_neutral)', apply_light)
        self.assertIn('nb_night', light.findtext('visible'))
        self.assertIn('nb_dusk', light.findtext('visible'))
        self.assertIn('Skin.ToggleSetting(zh_neutral)', [
            node.text for node in ET.parse(XML / 'SkinSettings.xml').iter('onclick')])

    def test_photo_selection(self):
        panorama, fixed = self.choices[4:6]
        self.assertEqual(panorama.text, 'zuhause/bg/horizont.jpg')
        self.assertEqual(panorama.get('condition'), 'Skin.HasSetting(zh_panorama)')
        self.assertEqual(fixed.text, 'zuhause/bg/garten.jpg')
        self.assertEqual(fixed.get('condition'), 'Skin.HasSetting(zh_fixed) | Skin.HasSetting(zh_neutral)')
        actions = {node.text for node in ET.parse(XML / 'SkinSettings.xml').iter('onclick')}
        self.assertIn('Skin.ToggleSetting(zh_panorama)', actions)
        self.assertIn('Skin.ToggleSetting(zh_fixed)', actions)
        calendar = {}
        for choice in self.choices[:4]:
            match = re.fullmatch(r'\$EXP\[zh_(\w+)_photo\]', choice.get('condition'))
            self.assertIsNotNone(match, choice.attrib)
            season = match[1]
            photo = self.includes.findtext(f"expression[@name='zh_{season}_photo']")
            self.assertEqual(photo, f'!Skin.HasSetting(zh_fixed) + $EXP[zh_{season}_active] '
                                    f'+ Skin.String(zh_{season})')
            self.assertIn(f'Skin.SetImage(zh_{season})', actions)
            self.assertIn(f'Skin.Reset(zh_{season})', actions)
            self.assertEqual(choice.text, f'$INFO[Skin.String(zh_{season})]')
            active = self.includes.findtext(f"expression[@name='zh_{season}_active']")
            dates = re.fullmatch(r'(!?)System\.Date\((\d\d-\d\d),(\d\d-\d\d)\)', active)
            self.assertIsNotNone(dates, active)
            inverse, start, end = dates.groups()
            calendar[season] = (bool(inverse), start, end)
        # Alle Tage eines Schaltjahrs, einschließlich des Jahreswechsels.
        for offset in range(366):
            day = datetime.date(2024, 1, 1) + datetime.timedelta(days=offset)
            key = day.strftime('%m-%d')
            matches = [name for name, (inv, a, b) in calendar.items() if (a <= key < b) != inv]
            expected = ('winter', 'spring', 'summer', 'autumn')[day.month % 12 // 3]
            self.assertEqual(matches, [expected], key)

    def test_home_and_fallback(self):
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

    def test_solar_panel_replaces_media_rows(self):
        manifest = ET.parse(SKIN / 'addon.xml')
        self.assertIsNone(manifest.find("requires/import[@addon='script.solcast']"))
        home = ET.parse(XML / 'Home.xml')
        panel = home.find(".//control[texture='$INFO[Window(home).Property(Solcast.Panel)]']")
        self.assertEqual(panel.get('type'), 'image')
        self.assertEqual([int(panel.findtext(k)) for k in ('left', 'top', 'width', 'height')],
                         [176, 792, 1680, 256])
        self.assertNotEqual(panel.find('texture').get('background'), 'true')
        self.assertEqual(panel.findtext('visible'), '$EXP[zh_solar_ready]')
        self.assertEqual(self.includes.findtext("expression[@name='zh_solar_ready']"),
                         'System.AddonIsEnabled(script.solcast) + !String.IsEmpty(Window(home).Property(Solcast.Panel))')
        for path in (XML / 'Home.xml', XML / 'Includes_Zuhause.xml'):
            self.assertNotRegex(path.read_text(encoding='utf-8').lower(),
                                r'weiterschauen|favourites://|recentlyaddedmovies|nb_wide|nb_full_|nb_continue')
        self.assertIsNotNone(home.find(".//param[@value='ActivateWindow(favouritesbrowser)']"))

    def test_solar_navigation_and_optional_addon(self):
        home = ET.parse(XML / 'Home.xml')
        button = home.find(".//control[@id='5000']")
        self.assertEqual(button.get('type'), 'button')
        self.assertEqual(button.findtext('onup'), '8500')
        self.assertEqual(button.findtext('onleft'), '9000')
        self.assertEqual(home.findtext(".//control[@id='8500']/ondown"), '5000')
        for rail in ('9100', '9200'):
            self.assertEqual(home.findtext(f".//control[@id='{rail}']/onright"), '5000')
        # Installation und Aktivierung dürfen erst nach dem Druck auf OK stattfinden.
        self.assertEqual([node for node in home.iter() if 'script.solcast' in (node.text or '')],
                         button.findall('onclick'))
        self.assertEqual({a.text: a.get('condition') for a in button.findall('onclick')}, {
            'RunScript(script.solcast)': 'System.AddonIsEnabled(script.solcast)',
            'EnableAddon(script.solcast)': 'System.HasAddon(script.solcast) + !System.AddonIsEnabled(script.solcast)',
            'InstallAddon(script.solcast)': '!System.HasAddon(script.solcast)',
        })

    def test_solar_fallback_is_localized(self):
        home = ET.parse(XML / 'Home.xml')
        fallback = home.find(".//control[visible='!$EXP[zh_solar_ready]']")
        self.assertIsNotNone(fallback.find("control[label='$VAR[ZH_SolarHint]']"))
        self.assertIsNotNone(fallback.find("control[label='$LOCALIZE[31732]']"))
        hints = self.includes.findall("variable[@name='ZH_SolarHint']/value")
        self.assertEqual([(h.get('condition'), h.text) for h in hints], [
            ('!System.HasAddon(script.solcast)', '$LOCALIZE[31733]'),
            ('!System.AddonIsEnabled(script.solcast)', '$LOCALIZE[31734]'),
            (None, '$LOCALIZE[31735]'),
        ])
        for lang in ('de_de', 'en_gb'):
            po = (SKIN / 'language' / f'resource.language.{lang}' / 'strings.po').read_text(encoding='utf-8')
            for number in range(31732, 31736):
                with self.subTest(lang=lang, label=number):
                    entry = re.search(fr'msgctxt "#{number}"\nmsgid "(.+)"\nmsgstr "(.*)"', po)
                    self.assertIsNotNone(entry)
                    self.assertIn('Solcast', entry[2] if lang == 'de_de' else entry[1])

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
