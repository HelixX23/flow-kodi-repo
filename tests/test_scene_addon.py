"""Tests des Addons „Home Assistant Szenen“, soweit sie ohne Kodi laufen."""
import importlib.util
import json
import re
import sys
import threading
import unittest
import xml.etree.ElementTree as ElementTree
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ADDON = ROOT / 'addons' / 'script.homeassistant.scene'

# Beide Addons nennen ihr Paket „resources.lib“, deshalb hier ein eigener Name
_spec = importlib.util.spec_from_file_location(
    'scene_lib', str(ADDON / 'resources' / 'lib' / '__init__.py'),
    submodule_search_locations=[str(ADDON / 'resources' / 'lib')])
sys.modules['scene_lib'] = importlib.util.module_from_spec(_spec)

from scene_lib import client as ha, keymaps, scenes  # noqa: E402

TOKEN = 'geheimer-token'
NOW = datetime(2026, 1, 1, 22, 0, tzinfo=timezone.utc).timestamp()


def activated(seconds_ago):
    moment = datetime.fromtimestamp(NOW - seconds_ago, timezone.utc)
    return {'state': moment.isoformat()}


class FakeHomeAssistant(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        self.requests = []
        self.delay = threading.Event()
        self.slow = False
        super().__init__(('127.0.0.1', 0), _Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return 'http://127.0.0.1:{}'.format(self.server_port)

    def stop(self):
        self.delay.set()
        self.shutdown()
        self.server_close()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    states = [
        {'entity_id': 'scene.normal', 'state': 'unknown',
         'attributes': {'friendly_name': 'Normales Licht'}},
        {'entity_id': 'light.sofa', 'state': 'on', 'attributes': {}},
        {'entity_id': 'scene.cinema', 'state': 'unknown', 'attributes': {}}]

    def log_message(self, *arguments):  # pylint: disable=arguments-differ
        pass

    def answer(self, status, data):
        body = json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # pylint: disable=invalid-name
        self.server.requests.append((self.path, None))
        if self.headers.get('Authorization') != 'Bearer ' + TOKEN:
            self.answer(401, {})
        elif self.path == '/api/states':
            self.answer(200, self.states)
        elif self.path == '/api/states/scene.cinema':
            self.answer(200, self.states[2])
        else:
            self.answer(404, {})

    def do_POST(self):  # pylint: disable=invalid-name
        body = self.rfile.read(int(self.headers['Content-Length']))
        data = json.loads(body.decode('utf-8'))
        self.server.requests.append((self.path, data))
        if self.path == '/auth/login_flow':
            self.answer(200, {'type': 'form', 'flow_id': 'f', 'step_id': 'init', 'errors': {}})
        elif self.path == '/auth/login_flow/f':
            if data.get('code') == '123456':
                self.answer(200, {'type': 'create_entry', 'result': 'fertig'})
            elif data.get('password') == 'richtig':
                self.answer(200, {'type': 'form', 'flow_id': 'f', 'step_id': 'mfa', 'errors': {}})
            elif 'code' in data:
                self.answer(200, {'type': 'form', 'flow_id': 'f', 'step_id': 'mfa',
                                  'errors': {'base': 'invalid_code'}})
            else:
                self.answer(200, {'type': 'form', 'flow_id': 'f', 'step_id': 'init',
                                  'errors': {'base': 'invalid_auth'}})
        else:
            if self.server.slow:
                self.server.delay.wait(5)
                self.close_connection = True
                return      # der Client hat längst aufgelegt
            self.answer(200, [])


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeHomeAssistant()
        self.addCleanup(self.server.stop)

    def client(self, token=TOKEN, timeout=5):
        client = ha.HomeAssistant(self.server.url, token, timeout=timeout)
        self.addCleanup(client.close)
        return client

    def fails_with(self, reason, call, *arguments):
        with self.assertRaises(ha.HomeAssistantError) as caught:
            call(*arguments)
        self.assertEqual(caught.exception.reason, reason)

    def test_addresses(self):
        for given, expected in {
                '': '',
                '192.168.1.10': 'http://192.168.1.10:8123',
                ' homeassistant.local/ ': 'http://homeassistant.local:8123',
                '192.168.1.10:80': 'http://192.168.1.10:80',
                'http://192.168.1.10:8123/lovelace/0': 'http://192.168.1.10:8123',
                'https://ha.example.org': 'https://ha.example.org',
                '[fd00::5]': 'http://[fd00::5]:8123'}.items():
            self.assertEqual(ha.normalize_url(given), expected, given)
        for given in ('ftp://host', 'http://', 'host:abc'):
            with self.assertRaises(ValueError, msg=given):
                ha.normalize_url(given)

    def test_only_scenes_are_listed(self):
        self.assertEqual(self.client().scenes(), [
            ('scene.cinema', 'Cinema'), ('scene.normal', 'Normales Licht')])

    def test_transition_is_only_sent_when_set(self):
        client = self.client()
        client.activate('scene.cinema')
        client.activate('scene.normal', 600)
        self.assertEqual(self.server.requests, [
            ('/api/services/scene/turn_on', {'entity_id': 'scene.cinema'}),
            ('/api/services/scene/turn_on', {'entity_id': 'scene.normal', 'transition': 600})])

    def test_slow_lights_are_no_error(self):
        self.server.slow = True
        self.client(timeout=0.2).activate('scene.cinema')

    def test_error_reasons(self):
        self.fails_with('auth', self.client('falsch').scenes)
        self.fails_with('not_found', self.client().scene, 'scene.weg')
        self.fails_with('unreachable', ha.HomeAssistant('http://127.0.0.1:9').scenes)

    def test_login_with_second_factor(self):
        codes = iter(['000000', '123456'])
        client = self.client('')
        # pylint: disable=protected-access
        self.assertEqual(client._authorize('http://x/', 'kodi', 'richtig',
                                           lambda: next(codes)), 'fertig')
        self.assertEqual(client._authorize('http://x/', 'kodi', 'richtig', lambda: ''), '')
        self.fails_with('login', client._authorize, 'http://x/', 'kodi', 'falsch', str)


class SceneTest(unittest.TestCase):
    never = {'state': 'unknown'}

    def test_key_alternates(self):
        self.assertFalse(scenes.cinema_is_on(self.never, self.never, NOW))
        self.assertTrue(scenes.cinema_is_on(activated(60), self.never, NOW))
        self.assertTrue(scenes.cinema_is_on(activated(60), activated(90), NOW))
        self.assertFalse(scenes.cinema_is_on(activated(60), activated(30), NOW))

    def test_next_evening_starts_with_cinema(self):
        self.assertFalse(scenes.cinema_is_on(activated(20 * 3600), self.never, NOW))

    def test_film_end(self):
        film = scenes.FilmEnd(15)
        steps = [(0, False), (2, True), (4, False), (10, True),     # Folge oder Livebild
                 (12, False), (26, False)]
        self.assertFalse(any(film.update(playing, now) for now, playing in steps))
        self.assertTrue(film.update(False, 27))
        self.assertFalse(film.update(False, 60))


class SceneKeymapTest(unittest.TestCase):
    def keys(self, choice, code=0):
        root = ElementTree.fromstring(keymaps.build(choice, code).encode('utf-8'))
        for key in root.findall('./*/keyboard/*'):
            self.assertEqual(key.text, 'RunScript(script.homeassistant.scene)')
        return {(section.tag, key.tag, key.get('id'), key.get('mod'))
                for section in root for key in section.find('keyboard')}

    def test_presets_only_use_long_presses(self):
        for choice in keymaps.PRESETS:
            self.assertEqual({mod for _, _, _, mod in self.keys(choice)}, {'longpress'})

    def test_ok_stays_free_in_menus(self):
        self.assertEqual({section for section, _, _, _ in self.keys(keymaps.OK)},
                         set(keymaps.FILM))

    def test_learned_long_press(self):
        # Nummern über 0xFFFFFF verwirft Kodi, der lange Druck gehört in „mod“
        self.assertIn(('global', 'key', str(0xF0BD), 'longpress'),
                      self.keys(keymaps.LEARNED, 0x0100F0BD))
        self.assertIn(('global', 'key', str(0xF0BD), None),
                      self.keys(keymaps.LEARNED, 0xF0BD))

    def test_finds_keys_in_other_files(self):
        template = '<keymap><global><keyboard>{}</keyboard></global></keymap>'
        by_name = template.format('<play_pause mod="longpress">Info</play_pause>')
        by_code = template.format('<key id="0xF0BD" mod="longpress">Info</key>')
        short = template.format('<play_pause>PlayPause</play_pause>')
        for choice, code in ((keymaps.PLAY_PAUSE, 0), (keymaps.LEARNED, 0x0100F0BD)):
            self.assertTrue(keymaps.uses_same_key(by_name, choice, code))
            self.assertTrue(keymaps.uses_same_key(by_code, choice, code))
            self.assertFalse(keymaps.uses_same_key(short, choice, code))
        self.assertFalse(keymaps.uses_same_key(by_name, keymaps.MENU))
        self.assertFalse(keymaps.uses_same_key('kaputt', keymaps.MENU))

    def test_no_clash_with_the_camera_tile(self):
        folder = ROOT / 'addons' / 'script.service.frigate.overlay' / 'resources' / 'lib'
        spec = importlib.util.spec_from_file_location('tile_keys', str(folder / 'keymaps.py'))
        frigate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(frigate)
        for mode in (frigate.TILE, frigate.LARGE):
            for choice in keymaps.PRESETS:
                self.assertFalse(keymaps.uses_same_key(
                    frigate.for_tile(mode).encode('utf-8'), choice))


class TextTest(unittest.TestCase):
    def test_every_text_exists_in_both_languages(self):
        used = set(re.findall(r'(?:label|help)="(\d{5})"',
                              (ADDON / 'resources' / 'settings.xml').read_text('utf-8')))
        for path in (ADDON / 'resources' / 'lib').glob('*.py'):
            used.update(re.findall(r'\b30\d{3}\b', path.read_text('utf-8')))
        for language in ('de_de', 'en_gb'):
            text = (ADDON / 'resources' / 'language' / ('resource.language.' + language)
                    / 'strings.po').read_text('utf-8')
            self.assertEqual(used - set(re.findall(r'msgctxt "#(\d+)"', text)), set())


if __name__ == '__main__':
    unittest.main()
