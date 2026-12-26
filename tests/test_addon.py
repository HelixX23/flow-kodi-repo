"""Tests der Teile, die ohne Kodi laufen."""
import shutil
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'addons' / 'script.service.frigate.overlay'))
sys.path.insert(0, str(ROOT / 'tests'))

from fake_frigate import PLAIN_JPEG, FakeFrigate  # noqa: E402
from resources.lib import client as frigate  # noqa: E402
from resources.lib import layout  # noqa: E402
from resources.lib.tracker import EventFilter, EventTracker  # noqa: E402


class AddressTest(unittest.TestCase):
    def test_completes_short_forms(self):
        for given, expected in {
                '': '',
                '192.168.1.10': 'http://192.168.1.10:5000',
                ' frigate.local/ ': 'http://frigate.local:5000',
                '192.168.1.10:5000': 'http://192.168.1.10:5000',
                '192.168.1.10:8971': 'https://192.168.1.10:8971',
                'http://192.168.1.10:8971': 'http://192.168.1.10:8971',
                'https://nvr.example.org': 'https://nvr.example.org',
                'https://nvr.example.org/frigate/api/': 'https://nvr.example.org/frigate',
                '[fd00::5]:5000': 'http://[fd00::5]:5000'}.items():
            self.assertEqual(frigate.normalize_url(given), expected, given)

    def test_rejects_nonsense(self):
        for given in ('ftp://host', 'http://', 'host:abc'):
            with self.assertRaises(ValueError, msg=given):
                frigate.normalize_url(given)


class ServerTest(unittest.TestCase):
    def serve(self, **options):
        server = FakeFrigate(**options)
        self.addCleanup(server.stop)
        return server

    def fails_with(self, reason, call, *arguments):
        with self.assertRaises(frigate.FrigateError) as caught:
            call(*arguments)
        self.assertEqual(caught.exception.reason, reason)

    def test_new_event_is_not_delayed_by_the_server_cache(self):
        server = self.serve()
        client = frigate.FrigateClient(server.url)
        self.addCleanup(client.close)
        self.assertEqual(client.reviews()[1], [])
        server.start_event('a', 'einfahrt')
        self.assertEqual([r['id'] for r in client.reviews()[1]], ['a'])

    def test_server_time_comes_from_the_date_header(self):
        client = frigate.FrigateClient(self.serve().url)
        self.addCleanup(client.close)
        self.assertAlmostEqual(client.reviews()[0], time.time(), delta=3)

    def test_filters_are_sent(self):
        server = self.serve()
        client = frigate.FrigateClient(server.url)
        self.addCleanup(client.close)
        client.reviews(('einfahrt', 'haustuer'), alerts_only=True)
        query = server.requests[-1][2]
        self.assertEqual(query['cameras'], 'einfahrt,haustuer')
        self.assertEqual(query['severity'], 'alert')

    def test_login_and_expired_session(self):
        server = self.serve(credentials=('kodi', 'geheim'), cookie_name='eigener_name')
        client = frigate.FrigateClient(server.url, 'kodi', 'geheim')
        self.addCleanup(client.close)
        client.reviews()
        client.reviews()
        self.assertEqual(server.logins, 1)
        server.sessions.clear()
        client.reviews()
        self.assertEqual(server.logins, 2)

    def test_wrong_or_missing_password(self):
        server = self.serve(credentials=('kodi', 'geheim'))
        for name, password in (('kodi', 'falsch'), ('', '')):
            client = frigate.FrigateClient(server.url, name, password)
            self.addCleanup(client.close)
            self.fails_with('auth', client.reviews)

    def test_dropped_connection_is_reopened(self):
        server = self.serve()
        client = frigate.FrigateClient(server.url)
        self.addCleanup(client.close)
        server.close_after_each = True
        for _ in range(4):
            client.version()

    def test_error_reasons(self):
        self.fails_with('unreachable', frigate.FrigateClient('http://127.0.0.1:9').version)
        self.fails_with('too_old', frigate.FrigateClient(self.serve(has_review=False).url).reviews)
        plain = self.serve()
        self.fails_with('needs_http', frigate.FrigateClient(
            plain.url.replace('http:', 'https:')).version)

    def test_https_address_for_a_http_port(self):
        # Je nach TLS-Bibliothek kommt ein anderer Fehler, der Hinweis muss
        # trotzdem immer derselbe sein.
        server = self.serve(credentials=('kodi', 'geheim'))
        address = server.url.replace('http:', 'https:')
        for error in (ssl.SSLError(1, '[SSL: WRONG_VERSION_NUMBER] wrong version number'),
                      ssl.SSLError(1, '[SSL: RECORD_LAYER_FAILURE] record layer failure'),
                      ssl.SSLEOFError(8, 'EOF occurred in violation of protocol'),
                      ConnectionResetError(104, 'Connection reset by peer')):
            with mock.patch('http.client.HTTPSConnection.connect', side_effect=error):
                self.fails_with('needs_http', frigate.FrigateClient(
                    address, 'kodi', 'geheim').version)
        self.assertEqual(server.logins, 0)
        self.assertFalse([r for r in server.requests if 'Cookie' in r[3]])

    def test_self_signed_certificate(self):
        if not shutil.which('openssl'):
            self.skipTest('openssl fehlt')
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(folder))
        subprocess.run(
            ['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2',
             '-subj', '/CN=frigate', '-keyout', str(folder / 'k'), '-out', str(folder / 'c')],
            check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(folder / 'c'), str(folder / 'k'))
        server = self.serve(tls=context, credentials=('kodi', 'geheim'))
        self.fails_with('certificate', frigate.FrigateClient(
            server.url, 'kodi', 'geheim', True).version)
        self.assertFalse(server.logins, 'Passwort darf vorher nicht gesendet werden')
        trusting = frigate.FrigateClient(server.url, 'kodi', 'geheim', False)
        self.addCleanup(trusting.close)
        self.assertEqual(trusting.version(), '0.18.4-fake')

    def test_image_for_old_and_new_versions(self):
        for old_style in (False, True):
            heights = []
            server = self.serve(old_style=old_style, picture=lambda c, h, b: (
                heights.append(h) or PLAIN_JPEG))
            client = frigate.FrigateClient(server.url)
            self.addCleanup(client.close)
            client.latest_jpeg('einfahrt', 324)
            self.assertEqual(heights, [324])

    def test_names_from_configuration(self):
        config = frigate.FrigateClient(self.serve().url).config()
        self.assertEqual(list(frigate.camera_names(config).items()), [
            ('haustuer', 'Haustür'), ('einfahrt', 'Einfahrt'),
            ('garten_hinten', 'Garten hinten')])
        self.assertEqual(frigate.object_labels(config),
                         ['bark', 'car', 'dog', 'package', 'person'])
        self.assertEqual(frigate.zone_names(config), {'vor_dem_haus': 'Vor dem haus'})


def review(identifier, camera='einfahrt', severity='alert', end=None, objects=('person',),
           zones=(), start=1000.0, audio=()):
    return {'id': identifier, 'camera': camera, 'severity': severity,
            'start_time': start, 'end_time': end,
            'data': {'objects': list(objects), 'zones': list(zones), 'audio': list(audio)}}


class TrackerTest(unittest.TestCase):
    def tracker(self, **options):
        tracker = EventTracker(EventFilter(**options))
        tracker.update([])
        return tracker

    def ids(self, result):
        return [segment.id for segment in result[0]]

    def test_existing_events_stay_quiet_at_startup(self):
        tracker = EventTracker(EventFilter())
        self.assertEqual(self.ids(tracker.update([review('a')])), [])
        self.assertEqual(self.ids(tracker.update([review('b'), review('a')])), ['b'])

    def test_each_event_appears_once(self):
        tracker = self.tracker()
        self.assertEqual(self.ids(tracker.update([review('a')])), ['a'])
        self.assertEqual(self.ids(tracker.update([review('a')])), [])
        self.assertEqual(self.ids(tracker.update([review('a', end=1010.0)], 1011)), [])

    def test_detection_that_becomes_an_alert(self):
        both = self.tracker(alerts_only=False)
        self.assertEqual(self.ids(both.update([review('a', severity='detection')])), ['a'])
        self.assertEqual(self.ids(both.update([review('a')])), ['a'])
        alerts = self.tracker()
        self.assertEqual(self.ids(alerts.update([review('a', severity='detection')])), [])
        self.assertEqual(self.ids(alerts.update([review('a')])), ['a'])

    def test_short_event_between_two_polls(self):
        self.assertEqual(self.ids(self.tracker().update([review('a', end=1005.0)], 1006)), ['a'])

    def test_nothing_piles_up_after_an_outage(self):
        items = [review('neu', end=5000.0), review('alt', end=1005.0)]
        self.assertEqual(self.ids(self.tracker().update(items, 5010)), ['neu'])

    def test_filters(self):
        for options, item, expected in (
                ({'cameras': ['haustuer']}, review('a'), []),
                ({'cameras': ['einfahrt']}, review('a'), ['a']),
                ({'labels': ['car']}, review('a'), []),
                ({'labels': ['person']}, review('a', objects=['person-verified']), ['a']),
                ({'labels': ['bark']}, review('a', objects=[], audio=['bark']), ['a']),
                ({'zones': ['hof']}, review('a'), []),
                ({'zones': ['hof']}, review('a', zones=['hof']), ['a'])):
            self.assertEqual(self.ids(self.tracker(**options).update([item])), expected, options)

    def test_zone_entered_later(self):
        tracker = self.tracker(zones=['hof'])
        tracker.update([review('a')])
        self.assertEqual(self.ids(tracker.update([review('a', zones=['hof'])])), ['a'])

    def test_running_events_per_camera(self):
        tracker = self.tracker()
        _, running = tracker.update([review('b'), review('c', 'haustuer', end=1001.0)], 1002)
        self.assertEqual(list(running), ['einfahrt'])

    def test_newest_event_comes_last(self):
        self.assertEqual(self.ids(self.tracker().update([
            review('spaeter', 'haustuer', start=2000), review('frueher')])),
            ['frueher', 'spaeter'])

    def test_broken_entries_are_skipped(self):
        self.assertEqual(self.ids(self.tracker().update([{}, {'id': 1}, review('a')])), ['a'])


class LayoutTest(unittest.TestCase):
    def test_jpeg_size(self):
        self.assertEqual(layout.jpeg_size(PLAIN_JPEG), (64, 36))
        self.assertIsNone(layout.jpeg_size(b'\xff\xd8\xff'))

    def test_everything_stays_on_screen(self):
        wide, portrait = 16 / 9, 9 / 16
        for screen in ((1920, 1080), (1280, 720)):
            for position in range(4):
                for percent in (15, 30, 60):
                    for aspects in ([wide], [portrait], [wide] * 4, [wide, portrait, 4 / 3]):
                        tiles = layout.arrange(*screen, aspects, position, percent, True)
                        previous = None
                        for tile in tiles:
                            frame, image = tile.frame, tile.image
                            label = (screen, position, percent, aspects)
                            self.assertGreaterEqual(frame.x, 0, label)
                            self.assertGreaterEqual(frame.y, 0, label)
                            self.assertLessEqual(frame.x + frame.width, screen[0], label)
                            self.assertLessEqual(frame.y + frame.height, screen[1], label)
                            self.assertGreater(tile.caption.width, 0, label)
                            if previous:
                                self.assertTrue(
                                    frame.y >= previous.y + previous.height
                                    or previous.y >= frame.y + frame.height, label)
                            previous = frame
                            self.assertGreater(image.width, 0)

    def test_picture_is_not_distorted(self):
        for aspect in (16 / 9, 4 / 3, 9 / 16, 32 / 9):
            image = layout.arrange(1920, 1080, [aspect])[0].image
            self.assertAlmostEqual(image.width / image.height, aspect, delta=0.03)


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(self.folder))
        shutil.copytree(ROOT / 'addons', self.folder / 'addons')
        shutil.copytree(ROOT / 'tools', self.folder / 'tools')
        self.addon = self.folder / 'addons' / 'script.service.frigate.overlay'

    def build(self):
        return subprocess.run([sys.executable, str(self.folder / 'tools' / 'build_repo.py')],
                              capture_output=True, text=True, check=False)

    def test_change_needs_a_new_version(self):
        self.assertEqual(self.build().returncode, 0)
        self.assertEqual(self.build().returncode, 0)
        with open(self.addon / 'service.py', 'a', encoding='utf-8') as handle:
            handle.write('# geändert\n')
        refused = self.build()
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn('Versionsnummer erhöhen', refused.stderr)
        manifest = self.addon / 'addon.xml'
        text = manifest.read_text(encoding='utf-8')
        version = text.split('name="Frigate Events Overlay" version="')[1].split('"')[0]
        manifest.write_text(text.replace(
            'version="{}"'.format(version), 'version="99.0.0"', 1), encoding='utf-8')
        self.assertEqual(self.build().returncode, 0)
        folder = self.folder / 'zips' / 'script.service.frigate.overlay'
        self.assertEqual(len(list(folder.glob('*.zip'))), 2)


if __name__ == '__main__':
    unittest.main()
