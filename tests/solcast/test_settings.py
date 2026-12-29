"""Static checks for Kodi's settings and their German/English catalogues."""
import ast
import unittest
from xml.etree import ElementTree


from . import RESOURCES


def catalogue(locale):
    path = RESOURCES / 'language' / ('resource.language.' + locale) / 'strings.po'
    entries = {}
    blocks = path.read_text(encoding='utf-8').strip().split('\n\n')
    for block in blocks[1:]:
        entry = {}
        for line in block.splitlines():
            field, value = line.split(' ', 1)
            entry[field] = ast.literal_eval(value)
        label = entry['msgctxt'].lstrip('#')
        if label in entries:
            raise ValueError('Repeated message in {}: {}'.format(locale, label))
        entries[label] = (entry['msgid'], entry['msgstr'])
    return entries


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.xml = ElementTree.parse(RESOURCES / 'settings.xml').getroot()
        self.controls = {item.attrib['id']: item for item in self.xml.iter('setting')}

    def test_version_and_defaults(self):
        self.assertEqual(self.xml.get('version'), '1')
        self.assertEqual([s.get('id') for s in self.xml.findall('section')], ['script.solcast'])
        self.assertEqual({key: node.findtext('default') for key, node in self.controls.items()}, {
            'api_key': '', 'edit_key': None, 'site1': '', 'site2': '', 'name1': '', 'name2': '',
            'limit': '10', 'automatic': 'true', 'history': 'true',
            'sites_info': '$INFO[Window(Home).Property(Solcast.Sites)]',
            'swap_sites': 'false', 'diagnosis': None, 'check': None,
        })
        self.assertEqual(self.controls['api_key'].findtext('control/hidden'), 'true')
        for field in ('api_key', 'site1', 'site2', 'name1', 'name2'):
            self.assertEqual(self.controls[field].findtext('constraints/allowempty'), 'true')
        for node in self.controls.values():
            self.assertEqual(node.findtext('level'), '0')

    def test_key_only_setup_and_manual_override(self):
        account = self.xml.find('section/category')
        self.assertEqual(account.get('id'), 'account')
        self.assertEqual([x.get('id') for x in account.iter('setting')],
                         ['api_key', 'edit_key', 'sites_info', 'swap_sites', 'diagnosis', 'check', 'name1', 'name2'])
        manual = self.xml.find('section/category[@id="manual"]')
        self.assertEqual([x.get('id') for x in manual.iter('setting')], ['site1', 'site2'])
        german = catalogue('de_de')
        self.assertIn('genügt der API-Schlüssel', german[account.find('group').get('label')][1])
        self.assertIn('beide Felder', german[manual.get('help')][1])
        self.assertIn('Anlagenliste', german[self.xml.find('section/category[@id="requests"]').get('help')][1])

    def test_swap_is_local_toggle_and_credential_help_keeps_hyphens(self):
        switch = self.controls['swap_sites']
        self.assertEqual(switch.get('type'), 'boolean')
        self.assertEqual(switch.find('control').attrib, {'type': 'toggle'})
        self.assertIsNone(switch.find('.//data'))
        english, german = catalogue('en_gb'), catalogue('de_de')
        self.assertEqual(german[switch.get('label')][1], 'Anlage 1 und 2 tauschen')
        for field in ('api_key', 'site1', 'site2'):
            help_id = self.controls[field].get('help')
            self.assertIn('hyphens', english[help_id][0])
            self.assertIn('Bindestriche', german[help_id][1])

    def test_account_buttons_are_actions_without_credentials(self):
        for field, action in [('edit_key', 'edit_key'), ('sites_info', 'sites'),
                              ('diagnosis', 'diagnosis'), ('check', 'check')]:
            node = self.controls[field]
            self.assertEqual(node.find('control').attrib, {'type': 'button', 'format': 'action'})
            self.assertIsNone(node.find('control/close'))
            path = 'control/data' if field == 'sites_info' else 'data'
            self.assertEqual(node.findtext(path), 'RunScript(script.solcast,{})'.format(action))
            self.assertEqual(node.get('type'), 'string' if field == 'sites_info' else 'action')

    def test_api_key_stays_masked_and_editor_uses_only_saved_key(self):
        key, action = self.controls['api_key'], self.controls['edit_key']
        self.assertEqual(key.find('control').attrib, {'type': 'edit', 'format': 'string'})
        self.assertEqual(key.findtext('control/hidden'), 'true')
        self.assertIsNone(action.find('default'))
        self.assertIsNone(action.find('control/data'))
        for lang, idx, reveal in [('de_de', 1, 'Passwort anzeigen'), ('en_gb', 0, 'Show password')]:
            labels = catalogue(lang)
            self.assertIn(reveal, labels[key.get('help')][idx])
            self.assertIn('OK', labels[action.get('help')][idx])

    def test_quota(self):
        limit = self.controls['limit']
        self.assertEqual(limit.get('type'), 'integer')
        self.assertEqual(limit.find('control').get('format'), 'integer')
        bounds = limit.find('constraints')
        self.assertEqual([bounds.findtext(k) for k in ('minimum', 'step', 'maximum')], ['0', '1', '10'])
        for key in ('automatic', 'history'):
            self.assertEqual(self.controls[key].get('type'), 'boolean')
            self.assertEqual(self.controls[key].find('control').get('type'), 'toggle')
        for dependency in self.xml.iter('dependency'):
            self.assertIn(dependency.attrib['setting'], self.controls)

    def test_labels_and_help_are_translated(self):
        ids = {n.get(k) for n in self.xml.iter() for k in ('label', 'help') if n.get(k)}
        ids.update(h.text for h in self.xml.iter('heading'))
        english, german = catalogue('en_gb'), catalogue('de_de')
        for label in ids:
            with self.subTest(label=label):
                self.assertTrue(english[label][0])
                self.assertEqual(german[label][0], english[label][0])
                self.assertTrue(german[label][1])
        for locale, index in [(english, 0), (german, 1)]:
            group = self.xml.find('section/category[@id="requests"]/group')
            limit_notice = locale[group.get('label')][index]
            self.assertIn('10', limit_notice)
            self.assertIn('UTC', limit_notice)


if __name__ == '__main__':
    unittest.main()
