"""Tests der Teile, die ohne Kodi laufen."""
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import xml.etree.ElementTree as ElementTree
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'addons' / 'script.service.frigate.overlay'))
sys.path.insert(0, str(ROOT / 'tests'))

from fake_frigate import PLAIN_JPEG, FakeFrigate, FakeStreams, frame  # noqa: E402
from resources.lib import client as frigate  # noqa: E402
from resources.lib import (archive, diagnosis, keymaps, layout, ptzmotor,  # noqa: E402
                           rules, status, streamwatch, switches, timeline)
from resources.lib.push import PushChannel  # noqa: E402
from resources.lib.tracker import EventFilter, EventTracker, parse_segment  # noqa: E402
from resources.lib.websocket import WebSocket, WebSocketClosed  # noqa: E402


def certificate(test):
    """Selbst ausgestelltes Zertifikat, wie Frigate es mitbringt."""
    if not shutil.which('openssl'):
        test.skipTest('openssl fehlt')
    folder = Path(tempfile.mkdtemp())
    test.addCleanup(shutil.rmtree, str(folder))
    subprocess.run(
        ['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2',
         '-subj', '/CN=frigate', '-keyout', str(folder / 'k'), '-out', str(folder / 'c')],
        check=True, capture_output=True)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(folder / 'c'), str(folder / 'k'))
    return context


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
        server = self.serve(tls=certificate(self), credentials=('kodi', 'geheim'))
        self.fails_with('certificate', frigate.FrigateClient(
            server.url, 'kodi', 'geheim', True).version)
        self.assertFalse(server.logins, 'Passwort darf vorher nicht gesendet werden')
        trusting = frigate.FrigateClient(server.url, 'kodi', 'geheim', False)
        self.addCleanup(trusting.close)
        self.assertEqual(trusting.version(), '0.18.4-fake')
        # Sofortmeldungen laufen über dieselbe verschlüsselte Verbindung
        channel = trusting.open_websocket('/ws')
        self.addCleanup(channel.close)
        self.assertIn(b'stats', channel.receive(3))
        server.start_event('a', 'einfahrt')
        self.assertIn(b'"reviews"', channel.receive(3))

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

    def test_live_stream_names(self):
        config = frigate.FrigateClient(self.serve().url).config()
        self.assertEqual(frigate.live_stream(config, 'einfahrt'), 'einfahrt_hd')
        self.assertEqual(frigate.live_stream(config, 'haustuer'), 'haustuer')
        self.assertEqual(frigate.live_stream(config, 'garten_hinten'), '')
        # bis Frigate 0.15 hieß die Einstellung anders
        config['cameras']['garten_hinten']['live'] = {'stream_name': 'einfahrt_hd'}
        self.assertEqual(frigate.live_stream(config, 'garten_hinten'), 'einfahrt_hd')

    def test_single_event(self):
        server = self.serve()
        client = frigate.FrigateClient(server.url)
        self.addCleanup(client.close)
        server.start_event('a', 'einfahrt', start=100.0)
        self.assertEqual(client.event('a-objekt')['start_time'], 100.0)
        self.assertIsNone(client.event('gibt-es-nicht'))


class DiagnosisTest(unittest.TestCase):
    def serve(self, **options):
        server = FakeFrigate(**options)
        self.addCleanup(server.stop)
        return server

    def setUp(self):
        self.elsewhere = {}         # Port -> Adresse, unter der dort Frigate antwortet
        self.find = diagnosis._frigate_at
        patch = mock.patch.object(
            diagnosis, '_frigate_at', lambda host, port: self.elsewhere.get(port, ''))
        patch.start()
        self.addCleanup(patch.stop)

    def check(self, url, announce=lambda topic: True, **changes):
        """{Thema: Schritt} und was nicht mehr geprüft wurde."""
        settings = types.SimpleNamespace(**dict(dict(
            url=url, username='', password='', verify_tls=True, push=True,
            live_as_picture=True, live_address='', live_username='', live_password=''),
            **changes))
        inquiry = diagnosis.Diagnosis(settings, announce)
        steps = inquiry.run()
        for step in steps:
            for key, *_ in step.findings + step.tips + [(step.topic,)]:
                self.assertIn(key, diagnosis.TEXTS)
        self.assertEqual(diagnosis.verdict(steps), max(
            (step.state for step in steps), key=('ok', 'warn', 'fail').index))
        self.left = inquiry.left
        return {step.topic: step for step in steps}

    def fails(self, topic, finding, *tips, url, **changes):
        """Die Prüfung endet beim Thema mit genau diesem Befund."""
        steps = self.check(url, **changes)
        last = list(steps.values())[-1]
        self.assertEqual((last.topic, last.state), (topic, 'fail'), last)
        self.assertEqual((last.findings, last.tips), ([finding], list(tips)))
        self.assertTrue(all(step.state == 'ok' for step in list(steps.values())[:-1]))
        self.assertNotIn(topic, self.left)
        return steps

    def ports(self, address='', **reactions):
        """Ersetzt die Verbindungsversuche: Port -> Reaktion."""
        def reach(host, port, seconds):
            return diagnosis.Reach(
                reactions.get('p{}'.format(port), reactions['rest']), address or host, '')
        patch = mock.patch.object(diagnosis, 'reach', reach)
        patch.start()
        self.addCleanup(patch.stop)

    def test_everything_works(self):
        server = self.serve()
        streams = FakeStreams(('einfahrt_hd', 'haustuer'))
        self.addCleanup(streams.stop)
        announced = []
        steps = self.check(server.url, lambda topic: announced.append(topic) or True,
                           live_as_picture=False, live_address=streams.address)
        self.assertEqual(announced, list(steps))
        self.assertEqual(announced, [
            'port', 'answer', 'login', 'cameras', 'events', 'push', 'live'])
        self.assertEqual({step.state for step in steps.values()}, {'ok'})
        self.assertEqual(self.left, [])
        self.assertEqual(steps['answer'].findings, [('version', '0.18.4-fake')])
        self.assertEqual(steps['login'].findings, [('login_none',)])
        self.assertEqual(steps['cameras'].findings, [
            ('cameras_ok', 3, 'Haustür, Einfahrt, Garten hinten')])
        self.assertEqual(steps['live'].findings, [
            ('live_ok', 'Haustür, Einfahrt'), ('live_missing', 'Garten hinten')])

    def test_canceled(self):
        steps = self.check(self.serve().url, lambda topic: topic != 'answer')
        self.assertEqual(list(steps), ['port'])

    def test_name(self):
        steps = self.check(self.serve().url.replace('127.0.0.1', 'localhost'))
        self.assertEqual(steps['name'].findings[0][:2], ('name_ok', 'localhost'))
        with mock.patch('socket.getaddrinfo', side_effect=socket.gaierror(-2, 'unknown')):
            for own, finding, tip in (('192.168.1.5', ('name_unknown', 'frigat'), 'tip_ip'),
                                      ('', ('no_network',), 'tip_network')):
                with mock.patch.object(diagnosis, 'own_address', return_value=own):
                    self.fails('name', finding, (tip,), url='http://frigat:5000')
        self.assertEqual(self.left, ['port', 'answer', 'login', 'cameras', 'events', 'push'])

    def test_nothing_runs_on_the_port(self):
        self.ports(rest='refused')
        self.fails('port', ('refused', '10.0.0.9', 5000), ('tip_docker', 5000),
                   url='http://10.0.0.9:5000')

    def test_other_port_of_frigate_is_open(self):
        self.ports(p5000='refused', p8971='open', rest='refused')
        self.elsewhere = {8971: 'https://10.0.0.9:8971'}
        self.fails('port', ('refused', '10.0.0.9', 5000),
                   ('tip_login_port', 8971, 'https://10.0.0.9:8971'),
                   url='http://10.0.0.9:5000')
        self.ports(p5000='open', rest='silent')
        self.elsewhere = {5000: 'http://10.0.0.9:5000'}
        self.fails('port', ('blocked', '10.0.0.9', 8971),
                   ('tip_other_port', 5000, 'http://10.0.0.9:5000'), ('tip_firewall', 8971),
                   url='https://10.0.0.9:8971')
        # Dort läuft etwas anderes, zum Beispiel die Verwaltung von Synology
        self.elsewhere = {}
        self.fails('port', ('blocked', '10.0.0.9', 8971), ('tip_firewall', 8971),
                   url='https://10.0.0.9:8971')

    def test_frigate_is_recognized_on_its_other_port(self):
        server = self.serve()
        self.assertEqual(self.find('127.0.0.1', server.port), server.url)
        server.canned['/api/version'] = 200, b'<title>Synology</title>', {}
        self.assertEqual(self.find('127.0.0.1', server.port), '')
        for tls in (None, certificate(self)):
            server = self.serve(credentials=('tv', 'geheim'), tls=tls)
            with mock.patch.object(diagnosis, 'AUTH_PORT', server.port):
                self.assertEqual(self.find('127.0.0.1', server.port), server.url)
            self.assertEqual(server.logins, 0)

    def test_only_this_port_is_blocked(self):
        self.ports(p5000='silent', rest='refused')
        self.fails('port', ('blocked', '10.0.0.9', 5000), ('tip_firewall', 5000),
                   url='http://10.0.0.9:5000')

    def test_computer_is_off_or_in_another_network(self):
        for kind in ('silent', 'no_host'):
            self.ports(rest=kind)
            with mock.patch.object(diagnosis, 'own_address', return_value='192.168.1.5'):
                self.fails('port', (kind, '192.168.1.9'), ('tip_power',),
                           url='http://192.168.1.9:5000')
                self.fails('port', (kind, '192.168.7.9'), ('tip_power',),
                           ('tip_subnet', '192.168.1.5', '192.168.7.9'),
                           url='http://192.168.7.9:5000')

    def test_how_a_connection_attempt_is_read(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
            self.assertEqual(diagnosis.reach('127.0.0.1', port, 2).kind, 'refused')
            listener.listen()
            self.assertEqual(diagnosis.reach('127.0.0.1', port, 2).kind, 'open')
        for error, kind in ((socket.timeout('timed out'), 'silent'),
                            (OSError(113, 'No route to host'), 'no_host'),
                            (OSError(101, 'Network is unreachable'), 'no_network'),
                            (OSError(10065, 'WSAEHOSTUNREACH'), 'no_host'),
                            (PermissionError(1, 'verboten'), 'odd')):
            with mock.patch('socket.create_connection', side_effect=error):
                self.assertEqual(diagnosis.reach('127.0.0.1', 5000, 2).kind, kind)

    def test_best_address_of_a_name_counts(self):
        def connect(address, seconds):
            if ':' in address[0]:
                raise OSError(101, 'Network is unreachable')
            raise ConnectionRefusedError(111, 'refused')
        found = [(10, 1, 6, '', ('fd00::9', 5000, 0, 0)), (2, 1, 6, '', ('10.0.0.9', 5000))]
        with mock.patch('socket.getaddrinfo', return_value=found), \
                mock.patch('socket.create_connection', side_effect=connect):
            result = diagnosis.reach('frigate', 5000, 2)
        self.assertEqual((result.kind, result.address), ('refused', '10.0.0.9'))

    def test_http_and_https_mixed_up(self):
        url = self.serve().url
        self.fails('tls', ('needs_http', int(url.split(':')[-1])), ('tip_use', url),
                   url=url.replace('http:', 'https:'))
        server = self.serve(tls=certificate(self))
        self.fails('answer', ('needs_https', server.port), ('tip_use', server.url),
                   url=server.url.replace('https:', 'http:'))
        # nginx nimmt die Verbindung an und erklärt den Fehler
        server = self.serve()
        server.canned['/api/version'] = (
            400, b'The plain HTTP request was sent to HTTPS port', {})
        self.fails('answer', ('needs_https', server.port),
                   ('tip_use', server.url.replace('http:', 'https:')), url=server.url)

    def test_certificates(self):
        server = self.serve(tls=certificate(self), credentials=('tv', 'geheim'))
        login = {'username': 'tv', 'password': 'geheim'}
        self.fails('tls', ('cert_self',), ('tip_cert_off',), url=server.url, **login)
        self.assertEqual(server.logins, 0)
        steps = self.check(server.url, verify_tls=False, **login)
        self.assertEqual(steps['tls'].findings, [('tls_unchecked',)])
        self.assertEqual(steps['login'].findings, [('login_ok', 'tv')])
        self.assertEqual({step.state for step in steps.values()}, {'ok'})
        for code, finding, tips in (
                (9, ('cert_early',), ['tip_clock', 'tip_cert_off']),
                (10, ('cert_expired',), ['tip_cert_off']),
                (62, ('cert_name', '127.0.0.1'), ['tip_cert_off']),
                (64, ('cert_name', '127.0.0.1'), ['tip_cert_off']),
                (23, ('cert_other', 'certificate revoked'), ['tip_cert_off'])):
            error = ssl.SSLCertVerificationError(1, 'failed')
            error.verify_code, error.verify_message = code, 'certificate revoked'
            with mock.patch.object(diagnosis, '_shake_hands', side_effect=error):
                self.fails('tls', finding, *((tip,) for tip in tips), url=server.url)

    def test_something_else_answers(self):
        server = self.serve()
        for answer, finding, tip in (
                ((502, b'<html>Bad Gateway', {}), ('gateway', 502), ('tip_wait',)),
                ((404, b'<html>', {}), ('stranger', 404), ('tip_address',)),
                ((200, b'<!DOCTYPE html><title>NAS</title>', {}), ('stranger', 200),
                 ('tip_address',)),
                ((403, b'', {}), ('denied', 403), ('tip_proxy',)),
                ((401, b'', {'WWW-Authenticate': 'Basic realm="x"'}), ('denied', 401),
                 ('tip_proxy',)),
                ((301, b'', {'Location': 'https://nvr.example.org/api/version'}),
                 ('redirect', 'https://nvr.example.org'),
                 ('tip_use', 'https://nvr.example.org')),
                ((302, b'', {'Location': 'https://auth.example.org/login?rd=x'}),
                 ('redirect', 'auth.example.org/login'), ('tip_proxy',))):
            server.canned['/api/version'] = answer
            self.fails('answer', finding, tip, url=server.url)
        self.elsewhere = {8971: 'https://127.0.0.1:8971'}
        server.canned['/api/version'] = 404, b'<html>', {}
        self.fails('answer', ('stranger', 404),
                   ('tip_login_port', 8971, 'https://127.0.0.1:8971'), url=server.url)

    def test_no_answer(self):
        with socket.socket() as listener, mock.patch.object(diagnosis, 'ANSWER_SECONDS', 0.3), \
                mock.patch.object(diagnosis, 'CONNECT_SECONDS', 0.3):
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            self.fails('answer', ('mute',), ('tip_wait',),
                       url='http://127.0.0.1:{}'.format(listener.getsockname()[1]))

    def test_login(self):
        server = self.serve(credentials=('tv', 'geheim'))
        self.fails('login', ('login_missing',), ('tip_password',), url=server.url)
        self.assertEqual(server.logins, 0)
        wrong = {'url': server.url, 'username': 'tv', 'password': 'falsch'}
        self.fails('login', ('login_wrong',), ('tip_password',), **wrong)
        self.assertEqual(server.logins, 1, 'Fehlversuche führen zur Sperre')
        server.canned['/api/login'] = 429, b'', {}
        self.fails('login', ('login_locked',), ('tip_later',), **wrong)
        server.canned['/api/login'] = 500, b'', {}
        self.fails('login', ('odd_answer', 'login 500'), ('tip_address',), **wrong)

    def test_version_asks_for_login_too(self):
        server = self.serve(credentials=('tv', 'geheim'))
        steps = self.check(server.url, username='tv', password='geheim')
        self.assertEqual(steps['answer'].findings, [('answers',)])
        self.assertEqual(steps['login'].findings, [('login_ok', 'tv')])

    def test_cameras(self):
        server = self.serve()
        server.stats = {'cameras': {'einfahrt': {'camera_fps': 0.0},
                                    'haustuer': {'camera_fps': 5.0}}}
        step = self.check(server.url)['cameras']
        self.assertEqual((step.state, step.findings[1], step.tips), (
            'warn', ('cameras_dark', 'Einfahrt'), [('tip_camera',)]))
        server.config['cameras'] = {}
        step = self.check(server.url)['cameras']
        self.assertEqual((step.state, step.findings), ('warn', [('cameras_none',)]))

    def test_frigate_is_too_old(self):
        self.fails('events', ('events_old',), url=self.serve(has_review=False).url)

    def test_instant_messages_are_optional(self):
        server = self.serve()
        server.push_enabled = False
        steps = self.check(server.url)
        self.assertEqual((steps['push'].state, steps['push'].findings), (
            'warn', [('push_failed',)]))
        self.assertNotIn('push', self.check(server.url, push=False))

    def test_live_view(self):
        server = self.serve()
        with socket.socket() as unused:
            unused.bind(('127.0.0.1', 0))
            port = unused.getsockname()[1]
            step = self.check(server.url, live_as_picture=False,
                              live_address='127.0.0.1:{}'.format(port))['live']
        self.assertEqual((step.state, step.findings, step.tips), (
            'warn', [('refused', '127.0.0.1', port)], [('tip_live_port', port)]))

        streams = FakeStreams(('haustuer',))
        self.addCleanup(streams.stop)
        step = self.check(server.url, live_as_picture=False,
                          live_address=streams.address)['live']
        self.assertEqual((step.state, step.findings), ('warn', [
            ('live_ok', 'Haustür'), ('live_broken', 'Einfahrt'),
            ('live_missing', 'Garten hinten')]))

        locked = FakeStreams(('haustuer', 'einfahrt_hd'), ('live', 'streng geheim'))
        self.addCleanup(locked.stop)
        for name, password, state, finding in (
                ('', '', 'warn', ('live_login',)),
                ('live', 'falsch', 'warn', ('live_login_wrong',)),
                ('live', 'streng geheim', 'ok', ('live_ok', 'Haustür, Einfahrt'))):
            step = self.check(server.url, live_as_picture=False, live_address=locked.address,
                              live_username=name, live_password=password)['live']
            self.assertEqual((step.state, step.findings[0]), (state, finding))

        server.config['go2rtc'] = {}
        step = self.check(server.url, live_as_picture=False,
                          live_address=streams.address)['live']
        self.assertEqual((step.state, step.findings), ('warn', [('live_none',)]))

    def test_every_text_exists_in_both_languages(self):
        folder = ROOT / 'addons' / 'script.service.frigate.overlay' / 'resources' / 'language'
        texts = [{int(number): (english, translated) for number, english, translated in re.findall(
            r'msgctxt "#(\d+)"\nmsgid "(.*)"\nmsgstr "(.*)"',
            (folder / 'resource.language.{}'.format(language) / 'strings.po').read_text(
                encoding='utf-8'))} for language in ('en_gb', 'de_de')]
        for key, number in diagnosis.TEXTS.items():
            english, german = texts[0][number][0], texts[1][number][1]
            self.assertTrue(english and german, key)
            self.assertEqual(texts[1][number][0], english, key)
            self.assertEqual(sorted(re.findall(r'{\d}', english)),
                             sorted(re.findall(r'{\d}', german)), key)


class PushTest(unittest.TestCase):
    def channel(self, server, *login):
        self.addCleanup(server.stop)
        messages = []
        channel = PushChannel(frigate.FrigateClient(server.url, *login), messages.append)
        channel.messages = messages
        channel.start()
        self.addCleanup(channel.join, 3)
        self.addCleanup(channel.stop)
        return channel

    def wait(self, condition, seconds=5):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            if condition():
                return True
            time.sleep(0.02)
        return False

    def test_event_arrives_immediately(self):
        server = FakeFrigate()
        channel = self.channel(server)
        self.assertTrue(self.wait(lambda: channel.connected and server.sockets))
        begun, items = time.monotonic(), []
        server.start_event('a', 'einfahrt')
        self.assertTrue(self.wait(lambda: items.extend(channel.take()) or items))
        self.assertLess(time.monotonic() - begun, 0.5)
        self.assertEqual(parse_segment(items[0]).camera, 'einfahrt')
        server.end_event('a')
        items = []
        self.assertTrue(self.wait(lambda: items.extend(channel.take()) or items))
        self.assertIsNotNone(parse_segment(items[0]).end)

    def test_login_is_used(self):
        server = FakeFrigate(credentials=('kodi', 'geheim'))
        channel = self.channel(server, 'kodi', 'geheim')
        self.assertTrue(self.wait(lambda: channel.connected))
        self.assertEqual(server.logins, 1)

    def test_blocked_channel_reports_once_and_recovers(self):
        server = FakeFrigate()
        server.push_enabled = False
        with mock.patch('resources.lib.push.FIRST_RETRY', 0.05):
            channel = self.channel(server)
            self.assertTrue(self.wait(lambda: channel.messages))
            time.sleep(0.4)
            self.assertEqual(len(channel.messages), 1)
            self.assertFalse(channel.connected)
            server.push_enabled = True
            self.assertTrue(self.wait(lambda: channel.connected and channel.resync))

    def test_stops_quickly(self):
        server = FakeFrigate()
        channel = self.channel(server)
        self.wait(lambda: channel.connected)
        begun = time.monotonic()
        channel.stop()
        channel.join(3)
        self.assertFalse(channel.is_alive())
        self.assertLess(time.monotonic() - begun, 1.5)


class PtzTest(unittest.TestCase):
    def motor(self, server):
        self.addCleanup(server.stop)
        motor = ptzmotor.PtzMotor(frigate.FrigateClient(server.url), 'einfahrt', print)
        motor.start()
        self.addCleanup(motor.join, 3)
        self.addCleanup(motor.stop)
        until = time.monotonic() + 3
        while time.monotonic() < until and not server.sockets:
            time.sleep(0.02)
        return motor

    def commands(self, server):
        return [command for _, _, command in server.ptz_log]

    def test_tap_is_a_short_nudge(self):
        server = FakeFrigate()
        self.motor(server).press(ptzmotor.LEFT)
        time.sleep(0.8)
        self.assertEqual(self.commands(server), ['MOVE_LEFT', 'STOP'])
        self.assertAlmostEqual(server.ptz_log[1][0] - server.ptz_log[0][0],
                               ptzmotor.STEP_SECONDS, delta=0.05)

    def test_holding_and_changing_direction(self):
        server = FakeFrigate()
        motor = self.motor(server)
        for command in (ptzmotor.UP, ptzmotor.ZOOM_IN):
            motor.press(command)
            time.sleep(0.2)
            for _ in range(12):
                motor.press(command)
                time.sleep(0.08)
        time.sleep(0.8)
        self.assertEqual(self.commands(server), ['MOVE_UP', 'STOP', 'ZOOM_IN', 'STOP'])
        self.assertGreater(server.ptz_log[3][0] - server.ptz_log[2][0], 1.0)

    def test_stops_when_the_live_view_closes(self):
        server = FakeFrigate()
        motor = self.motor(server)
        motor.press(ptzmotor.RIGHT)
        time.sleep(0.15)
        motor.stop()
        motor.join(3)
        time.sleep(0.1)
        self.assertEqual(self.commands(server), ['MOVE_RIGHT', 'STOP'])

    def test_stops_after_a_lost_connection(self):
        server = FakeFrigate()
        motor = self.motor(server)
        motor.press(ptzmotor.DOWN)
        time.sleep(0.15)
        with mock.patch.object(motor, '_log'):
            server.cut_push()
            server.allow_push()
            time.sleep(1)
        self.assertEqual(self.commands(server), ['MOVE_DOWN', 'STOP'])

    def test_leaving_while_disconnected_still_stops(self):
        server = FakeFrigate()
        motor = self.motor(server)
        motor.press(ptzmotor.DOWN)
        time.sleep(0.15)
        with mock.patch.object(motor, '_log'):
            server.cut_push()
            motor.stop()
            server.allow_push()
            motor.join(4)
        self.assertFalse(motor.is_alive())
        time.sleep(0.1)
        self.assertEqual(self.commands(server)[-1], 'STOP')

    def test_every_move_is_followed_by_a_stop(self):
        # viele Abrisse zu zufälligen Zeitpunkten
        server = FakeFrigate()
        motor = self.motor(server)
        with mock.patch.object(motor, '_log'):
            for round_ in range(12):
                motor.press(ptzmotor.LEFT if round_ % 2 else ptzmotor.UP)
                time.sleep(0.03 + 0.037 * (round_ % 9))
                server.cut_push()
                server.allow_push()
                time.sleep(0.9)
            motor.stop()
            motor.join(4)
        time.sleep(0.2)
        commands = self.commands(server)
        for index, command in enumerate(commands):
            if command != 'STOP':
                self.assertIn('STOP', commands[index + 1:index + 2], commands)

    def test_preset_with_long_name(self):
        server = FakeFrigate()
        self.motor(server).go_to('x' * 200)
        time.sleep(0.4)
        self.assertEqual(self.commands(server), ['preset_' + 'x' * 200])

    def ask(self, camera, delays=(), timeout=5):
        server = FakeFrigate()
        self.addCleanup(server.stop)
        server.ptz_delays = list(delays)
        inquiry = ptzmotor.Inquiry(
            frigate.FrigateClient(server.url, timeout=timeout), camera, lambda text: None)
        inquiry.start()
        inquiry.join(5)
        self.assertFalse(inquiry.is_alive())
        return inquiry.abilities

    def test_inquiry(self):
        movable = (True, True, ('tor', 'haus_eingang'))
        self.assertEqual(self.ask('einfahrt'), movable)
        self.assertEqual(self.ask('haustuer'), ptzmotor.NOTHING)
        # Frigate meldet sich beim ersten Mal erst bei der Kamera an
        self.assertEqual(self.ask('einfahrt', [1.2], timeout=0.5), movable)

    def test_abilities(self):
        read = ptzmotor.read_abilities
        self.assertEqual(read({'features': ['zoom'], 'presets': None}), (False, True, ()))
        for nothing in ({}, None, [], {'name': 'x'}):
            self.assertEqual(read(nothing), ptzmotor.NOTHING)

    def test_a_stuck_key_does_not_turn_forever(self):
        pressure = ptzmotor.Pressure()
        now = 0.0
        while now < 60:
            pressure.press(ptzmotor.LEFT, now)
            moving = pressure.next_command(now)
            self.assertEqual(moving is not None, now < ptzmotor.LONGEST_MOVE - 0.01, now)
            now += 0.1
        pressure.press(ptzmotor.LEFT, now + 1)
        self.assertEqual(pressure.next_command(now + 1.1), ptzmotor.LEFT)

    def moves(self, presses, step=0.3, command=ptzmotor.LEFT):
        """Spielt Tastendrücke (Sekunden) durch, Rückgabe: Dauer je Bewegung."""
        pressure = ptzmotor.Pressure(step, step)
        presses, spans, begun = list(presses), [], None
        for tick in range(6000):
            now = tick / 1000.0
            while presses and presses[0] <= now:
                pressure.press(command, presses.pop(0))
            moving = pressure.next_command(now) is not None
            if moving and begun is None:
                begun = now
            elif not moving and begun is not None:
                spans.append(round(now - begun, 2))
                begun = None
        return spans

    def test_steps_keep_their_size_when_tapping_fast(self):
        for step in (0.05, 0.1, 0.2):
            self.assertEqual(self.moves([0, 0.35, 0.7, 1.1], step), [step] * 4)
        self.assertEqual(self.moves([0], 1.5), [1.5])
        # Tippen während der Bewegung verlängert sie, statt sie abzukürzen
        self.assertEqual(self.moves([0, 0.5], 1.0), [1.5])

    def test_holding_does_not_depend_on_the_step(self):
        held = [0, 0.5] + [0.5 + 0.05 * count for count in range(1, 31)]   # bis 2,0 s
        self.assertEqual(self.moves(held, 0.1), [0.1, 1.9])
        self.assertEqual(self.moves(held, 1.0), [2.4])

    def test_step_sizes_reach_the_camera(self):
        server = FakeFrigate()
        motor = self.motor(server)
        for move, zoom in ((0.1, 0.6), (0.7, 0.05)):
            motor.set_steps(move, zoom)
            for command, step in ((ptzmotor.LEFT, move), (ptzmotor.ZOOM_IN, zoom)):
                del server.ptz_log[:]
                motor.press(command)
                time.sleep(step + 0.3)
                self.assertEqual(self.commands(server), [command, 'STOP'])
                self.assertAlmostEqual(server.ptz_log[1][0] - server.ptz_log[0][0],
                                       step, delta=0.04)

    def test_old_key_presses_are_dropped(self):
        pressure = ptzmotor.Pressure()
        pressure.press(ptzmotor.LEFT, 10)
        self.assertIsNone(pressure.next_command(12))
        pressure.press(ptzmotor.LEFT, 12.1)
        self.assertEqual(pressure.next_command(12.2), ptzmotor.LEFT)


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)

    def server(self, **options):
        server = FakeFrigate(**options)
        self.addCleanup(server.stop)
        return server, frigate.FrigateClient(server.url, 'tv', 'geheim')

    @staticmethod
    def review(number, age, severity='alert', camera='einfahrt', length=20, **more):
        start = time.time() - age
        return dict({'id': str(number), 'camera': camera, 'severity': severity,
                     'start_time': start, 'end_time': start + length if length else None,
                     'thumb_path': '/media/frigate/clips/review/thumb-{}.webp'.format(number),
                     'data': {'objects': ['person'], 'detections': ['o{}'.format(number)]}},
                    **more)

    def test_list_is_mixed_and_complete(self):
        for old_style in (False, True):
            server, client = self.server(old_style=old_style)
            server.reviews = [
                self.review(number, 3600 * number, 'alert' if number % 3 else 'detection',
                            ('einfahrt', 'haustuer')[number % 2], has_been_reviewed=number % 2 == 0)
                for number in range(1, 200)]
            entries, more = archive.load(client, limit=30)
            self.assertTrue(more)
            self.assertEqual({entry.segment.severity for entry in entries}, {'alert'})
            both, more = archive.load(client, severities=('alert', 'detection'), limit=30)
            # Genau die 30 neuesten, ohne Lücke zwischen den beiden Stufen
            self.assertEqual([entry.segment.id for entry in both],
                             [str(number) for number in range(1, 31)])
            seen = list(both)
            while more:
                page, more = archive.load(
                    client, severities=('alert', 'detection'), limit=60,
                    before=seen[-1].segment.start + 300)
                known = {entry.segment.id for entry in seen}
                fresh = [entry for entry in page if entry.segment.id not in known]
                more = more and bool(fresh)
                seen += fresh
            self.assertEqual([entry.segment.id for entry in seen],
                             [str(number) for number in range(1, 200)])
            only, _ = archive.load(client, cameras=('haustuer',), limit=500)
            self.assertEqual({entry.segment.camera for entry in only}, {'haustuer'})

    def test_parts_cover_everything(self):
        now = time.time()
        for length in (1, 30, 200, 226, 1000):
            segment = archive.parse_segment(self.review(1, 5000, length=length))
            parts = archive.parts(segment, now)
            self.assertAlmostEqual(parts[0][0], segment.start - 5, places=2)
            self.assertAlmostEqual(parts[-1][1], segment.end + 5, places=2)
            self.assertTrue(all(a[1] == b[0] for a, b in zip(parts, parts[1:])))
            self.assertTrue(all(5 < end - start <= 225 for start, end in parts), parts)
        running = archive.parse_segment(self.review(1, 60, length=None))
        self.assertEqual(archive.parts(running, now)[-1][1], now)

    def get(self, pictures, entry):
        until = time.monotonic() + 5
        pictures.want([entry])
        while pictures.get(entry) is None and time.monotonic() < until:
            time.sleep(0.01)
        return pictures.get(entry)

    def test_pictures(self):
        server, client = self.server(credentials=('tv', 'geheim'))
        server.reviews = [self.review(1, 60)]
        entry = archive.load(client)[0][0]
        thumbs = archive.Pictures(client, self.folder, archive.fetch_thumb, workers=2)
        self.addCleanup(thumbs.stop)
        path = self.get(thumbs, entry)
        self.assertTrue(path.endswith('.webp') and os.path.getsize(path) > 20)
        thumbs.forget(entry)
        time.sleep(0.01)
        server.thumb = lambda name: None
        self.assertTrue(self.get(thumbs, entry).endswith('.jpg'))    # Ersatz
        moving = archive.Pictures(
            client, self.folder,
            lambda client, entry: archive.fetch_preview(client, entry, time.time()))
        self.addCleanup(moving.stop)
        self.assertTrue(self.get(moving, entry).endswith('.gif'))
        moving.forget(entry)
        server.preview = lambda camera, start, end: None
        self.assertEqual(self.get(moving, entry), '')

    def test_latest_wish_comes_first(self):
        order, gate = [], threading.Event()

        def fetch(_, entry):
            gate.wait(5)
            order.append(entry.segment.id)
        entries = [archive.Entry(archive.parse_segment(self.review(n, n)), '') for n in range(6)]
        pictures = archive.Pictures(mock.Mock(), self.folder, fetch)
        self.addCleanup(pictures.stop)
        pictures.want(entries[:1])
        time.sleep(0.05)
        pictures.want(entries[1:4])
        pictures.want(entries[4:])
        gate.set()
        time.sleep(0.2)
        self.assertEqual(order, ['0', '4', '5', '1', '2', '3'])

    def download(self, server, client, start=1000):
        path = os.path.join(self.folder, 'a', 'clip.mp4')
        download = archive.Download(client, 'einfahrt', start, start + 10, path)
        download.run()
        return download, os.path.exists(path)

    def test_download(self):
        server, client = self.server(credentials=('tv', 'geheim'))
        download, exists = self.download(server, client)
        self.assertTrue(download.done and exists)
        self.assertEqual(download.bytes, os.path.getsize(download.path))
        server.clip = lambda camera, start, end: None
        for status in (400, 404, 500, 0):
            server.no_clip = status
            download, exists = self.download(server, client)
            self.assertEqual((download.error, exists), (archive.Download.MISSING, False), status)
        server.stop()
        download, exists = self.download(server, client)
        self.assertEqual(download.error.reason, frigate.FrigateError.UNREACHABLE)

    def test_download_can_be_cancelled(self):
        server, client = self.server()
        server.credentials, server.clip_pace = None, 0.1
        path = os.path.join(self.folder, 'clip.mp4')
        download = archive.Download(client, 'einfahrt', 1, 2, path)
        download.start()
        time.sleep(0.3)
        download.stop()
        download.join(2)
        self.assertFalse(download.is_alive() or download.done or os.path.exists(path))

    def test_no_space(self):
        server, client = self.server()
        with mock.patch.object(archive.shutil, 'disk_usage', return_value=mock.Mock(free=1000)):
            download, exists = self.download(server, client)
        self.assertEqual((download.error, exists), (archive.Download.SPACE, False))

    def test_sweep(self):
        for name, age in (('alt.mp4', 7200), ('neu.mp4', 60)):
            path = os.path.join(self.folder, name)
            Path(path).write_bytes(b'x')
            os.utime(path, (time.time() - age,) * 2)
        archive.sweep(self.folder, 3600)
        self.assertEqual(os.listdir(self.folder), ['neu.mp4'])


class SeenTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeFrigate(credentials=('tv', 'geheim'))
        self.addCleanup(self.server.stop)
        self.client = frigate.FrigateClient(self.server.url, 'tv', 'geheim')
        self.addCleanup(self.client.close)

    def seen(self, **query):
        return {entry.segment.id: entry.seen for entry in archive.load(self.client, **query)[0]}

    def test_seen_and_new(self):
        for old_style in (False, True):
            self.server.old_style = old_style
            self.server.forget()
            for name in 'abc':
                self.server.start_event(name, 'einfahrt')
            self.assertEqual(self.seen(), {'a': False, 'b': False, 'c': False})
            self.client.mark_seen(['a', 'b'])
            self.assertEqual(self.seen(), {'a': True, 'b': True, 'c': False})
            self.assertEqual(self.seen(new_only=True), {'c': False})
            self.client.mark_new('b')
            self.assertEqual(self.seen(new_only=True), {'b': False, 'c': False})

    def test_login_expires_before_a_change(self):
        self.server.start_event('a', 'einfahrt')
        self.client.version()
        self.server.sessions.clear()
        self.client.mark_seen(['a'])
        self.assertEqual(self.seen(), {'a': True})

    def test_refused_change(self):
        with mock.patch.object(self.client, '_send', return_value=(403, {}, b'{}')):
            with self.assertRaises(frigate.FrigateError) as caught:
                self.client.mark_seen(['a'])
        self.assertEqual(caught.exception.reason, frigate.FrigateError.FORBIDDEN)

    def test_ai_summary(self):
        self.server.start_event('a', 'einfahrt')
        self.server.start_event('b', 'einfahrt')
        self.server.reviews[0]['data']['metadata'] = {
            'title': 'Paket abgelegt', 'scene': 'Eine Person stellt ein Paket ab.',
            'potential_threat_level': 1, 'other_concerns': ['Paket liegt im Regen'],
            'confidence': 0.9}
        entries = {entry.segment.id: entry for entry in archive.load(self.client)[0]}
        self.assertEqual(entries['b'].summary, archive.Summary(
            'Paket abgelegt', 'Eine Person stellt ein Paket ab.', 1, ('Paket liegt im Regen',)))
        self.assertIsNone(entries['a'].summary)
        for strange in ({}, 'x', {'title': None}, None):
            self.assertIsNone(archive.parse_summary({'data': {'metadata': strange}}))
        self.assertEqual(archive.parse_summary({'data': {'metadata': {
            'title': 'x', 'potential_threat_level': '7', 'other_concerns': None}}}).level, 2)


class ExportTest(unittest.TestCase):
    def test_save_and_play(self):
        server = FakeFrigate(credentials=('tv', 'geheim'))
        self.addCleanup(server.stop)
        server.recorded = {'einfahrt': [(1000, 2000)]}
        client = frigate.FrigateClient(server.url, 'tv', 'geheim')
        self.addCleanup(client.close)
        client.start_export('einfahrt', 1100, 1200.5, 'Einfahrt · Person')
        item, = client.exports()
        self.assertEqual((item['name'], item['span']), ('Einfahrt · Person', [1100, 1200.5]))
        self.assertEqual(archive.export_path(item), '/exports/export0.mp4')
        kind, data = archive.fetch_thumb(client, archive.export_entry(item))
        self.assertTrue(kind == '.webp' and data)
        address, _, options = client.media_address(archive.export_path(item)).partition('|')
        self.assertEqual(address, server.url + '/exports/export0.mp4')
        self.assertIn('Cookie=frigate_token%3Dtoken-1', options)
        with self.assertRaises(frigate.FrigateError):
            client.start_export('einfahrt', 5000, 5100, 'nichts')

    def test_plain_address_without_login(self):
        client = frigate.FrigateClient('http://nvr:5000')
        self.assertEqual(client.media_address('/exports/a.mp4'),
                         'http://nvr:5000/exports/a.mp4')


class StreamWatchTest(unittest.TestCase):
    """Kommen im Livebild noch Bilder an?"""

    def play(self, seconds, fps=15.0, step=0.23, watch=None, start=0.0, position=0.0,
             look=0.1, sight=True):
        """Kodi rückt die Abspielzeit alle step Sekunden vor, gefragt wird alle look.
        sight: ob das Addon sieht, dass sich das Bild ändert"""
        watch = watch or streamwatch.StreamWatch()
        for number in range(int(seconds / look) + 1):
            now = number * look
            rate = fps or 15.0
            picture = sight and int(now * rate + 1e-6) > int((now - look) * rate + 1e-6)
            watch.note(start + now, position + int(now / step + 1e-6) * step, fps, picture)
        return watch

    def test_running_stream_shows_its_frame_rate(self):
        for fps in (5.0, 15.0, 25.0, 30.0):
            for sight in (True, False):
                watch = self.play(8, fps, sight=sight)
                self.assertEqual((streamwatch.RUNNING, fps), watch.state(8.0, fps))

    def test_picture_counts_more_than_a_clock_that_waits_for_data(self):
        # So gemessen: 8 Bilder pro Sekunde, deren Daten alle 3 Sekunden ankommen. Das
        # Bild läuft aus dem Vorrat weiter, Kodis Uhr springt nur alle 3 Sekunden.
        for sight in (True, False):
            watch, shown = streamwatch.StreamWatch(), set()
            for number in range(300):
                now = number / 10
                watch.note(now, now // 3 * 3, 8.0,
                           sight and int(now * 8) > int((now - 0.1) * 8))
                if now > 4:
                    shown.add(watch.state(now, 8.0))
            self.assertEqual({(streamwatch.RUNNING, 8)}, shown, sight)

    def test_blind_freeze_takes_longer_to_notice(self):
        watch = self.play(8, sight=False)
        self.assertEqual((streamwatch.RUNNING, 15), watch.state(16.0, 15.0))
        self.assertEqual((streamwatch.SILENT, 0), watch.state(18.1, 15.0))

    def test_motionless_scene_is_not_frozen(self):
        watch = self.play(8)
        self.play(20, watch=watch, start=8.1, position=8.1, sight=False)
        self.assertEqual((streamwatch.RUNNING, 15), watch.state(28.1, 15.0))
        self.assertEqual((streamwatch.RUNNING, 15), watch.state(33.0, 15.0))

    def test_kodi_reports_missing_data(self):
        watch = self.play(8, sight=False)
        watch.note(8.1, 7.9, 15.0, starved=True)
        watch.note(11.2, 7.9, 15.0, starved=True)
        self.assertEqual((streamwatch.SILENT, 0), watch.state(11.2, 15.0))
        watch.note(11.3, 7.9, 15.0)     # Daten sind da, ein Bild noch nicht
        self.assertEqual((streamwatch.SILENT, 0), watch.state(11.3, 15.0))
        watch.note(11.4, 11.2, 15.0)    # die Uhr holt auf, gezeigt wurde nichts
        self.assertEqual((streamwatch.SILENT, 0), watch.state(11.4, 15.0))
        watch.note(11.6, 11.4, 15.0)
        self.assertEqual(streamwatch.STUTTERING, watch.state(11.6, 15.0)[0])

    def test_nothing_is_claimed_before_the_first_picture(self):
        watch = self.play(1, step=100, sight=False)
        self.assertEqual((streamwatch.WAITING, 0), watch.state(1.0, 15.0))

    def test_frozen_stream_is_noticed_although_kodi_keeps_the_rate(self):
        watch = self.play(8)
        for number in range(1, 60):
            watch.note(8 + number / 10, 7.82, 15.0)
        state, rate = watch.state(9.8, 15.0)
        self.assertLess(rate, 11)
        self.assertEqual((streamwatch.SILENT, 0), watch.state(13.9, 15.0))
        self.assertAlmostEqual(5.9, watch.silence(13.9), delta=0.3)

    def test_stream_that_never_starts_is_noticed(self):
        watch = self.play(11, step=100, sight=False)
        self.assertEqual(streamwatch.SILENT, watch.state(11.0, 0)[0])

    def test_recovers_after_a_freeze_even_if_time_jumps(self):
        watch = self.play(8)
        watch.note(20.0, 19.9, 15.0)
        watch.note(20.1, 20.0, 15.0)
        self.assertEqual(streamwatch.STUTTERING, watch.state(20.1, 15.0)[0])
        self.play(4, watch=watch, start=20.1, position=20.0)
        self.assertEqual((streamwatch.RUNNING, 15), watch.state(24.1, 15.0))

    def test_clock_correction_without_a_picture_does_not_count(self):
        # So gemessen: 20 Sekunden nach dem Stillstand springt die Uhr einmal
        for sight in (True, False):
            watch = self.play(8, sight=sight)
            watch.note(28.0, 27.9, 15.0)
            self.assertEqual((streamwatch.SILENT, 0), watch.state(28.0, 15.0))
            watch.note(35.0, 27.9, 15.0)
            self.assertAlmostEqual(27.0, watch.silence(35.0), delta=0.3)

    def test_stutter_lowers_the_rate(self):
        # je 1,5 Sekunden Stillstand, dann zwei kurze Schübe
        watch, now, position = streamwatch.StreamWatch(), 0.0, 0.0
        for _ in range(6):
            for gap in (1.5, 0.2, 0.2):
                now, position = now + gap, position + 0.6
                watch.note(now, position, 15.0)
        state, rate = watch.state(now, 15.0)
        self.assertEqual(streamwatch.STUTTERING, state)
        self.assertTrue(4 <= rate <= 9, rate)

    def test_very_slow_stream_is_not_frozen(self):
        # Birdseye schickt ohne Bewegung zum Beispiel nur ein Bild pro Sekunde
        watch = self.play(12, fps=1.0, step=1.0)
        self.assertEqual((streamwatch.RUNNING, 1), watch.state(12.0, 1.0))
        self.assertEqual(streamwatch.RUNNING, watch.state(12.9, 1.0)[0])

    def test_unknown_rate_still_tells_running_from_frozen(self):
        watch = self.play(8, fps=0.0)
        self.assertEqual((streamwatch.RUNNING, 0), watch.state(8.0, 0.0))
        self.assertEqual((streamwatch.SILENT, 0), watch.state(12.0, 0.0))

    def test_pause_starts_over(self):
        watch = self.play(8)
        watch.reset()
        watch.note(60.0, 7.8, 15.0)
        self.assertEqual(streamwatch.WAITING, watch.state(60.0, 15.0)[0])

    def test_kodis_frame_rate_text(self):
        for text, fps in (('15.000', 15), ('12,500', 12.5), ('', 0), ('0.000', 0),
                          ('90000.000', 0), ('-1', 0), ('nan', 0)):
            self.assertEqual(fps, streamwatch.read_fps(text), text)


class TimelineTest(unittest.TestCase):
    DAY = 1766620800        # 25.12.2025, 0 Uhr UTC

    def setUp(self):
        self.server = FakeFrigate()
        self.addCleanup(self.server.stop)
        self.client = frigate.FrigateClient(self.server.url)
        self.addCleanup(self.client.close)

    def test_hours_are_real_moments(self):
        start = self.DAY + 22 * 3600
        self.server.recorded = {'einfahrt': [(start + 1800, start + 3 * 3600)]}
        self.assertEqual([hour.start for hour in timeline.hours(self.client, 'einfahrt')],
                         [start, start + 3600, start + 7200])
        self.assertEqual(self.server.requests[-1][2], {'timezone': 'utc'})
        self.assertEqual(timeline.hours(self.client, 'haustuer'), [])

    def test_strange_answers_are_skipped(self):
        client = mock.Mock()
        client.recording_summary.return_value = [
            {'day': '2025-12-25', 'hours': [{'hour': '05'}, {'hour': 7, 'duration': 0},
                                            {'hour': 'x'}, {}]}, {}]
        self.assertEqual(timeline.hours(client, 'a'), [(self.DAY + 5 * 3600, 0)])

    def load(self, begin, now):
        hours = timeline.hours(self.client, 'einfahrt')
        return timeline.load(self.client, 'einfahrt', hours, begin, now)

    def test_pages_cover_everything_once(self):
        begin, end = self.DAY + 130, self.DAY + 10 * 3600 + 40
        self.server.recorded = {'einfahrt': [(begin, end)]}
        entries, follows = self.load(self.DAY, end)
        self.assertEqual(len(entries), 36)
        while follows is not None:
            page, follows = self.load(follows, end)
            entries += page
        self.assertEqual(entries[0].segment.start, begin)
        self.assertEqual(entries[-1].segment.end, end)
        self.assertTrue(all(a.segment.end == b.segment.start
                            for a, b in zip(entries, entries[1:])))
        self.assertEqual(len({entry.segment.id for entry in entries}), len(entries))

    def test_starts_at_the_chosen_time(self):
        self.server.recorded = {'einfahrt': [(self.DAY, self.DAY + 36000)]}
        entries, _ = self.load(self.DAY + 3 * 3600, self.DAY + 36000)
        self.assertEqual(entries[0].segment.start, self.DAY + 3 * 3600)

    def test_gap_leads_to_the_next_recording(self):
        late = self.DAY + 20 * 3600
        self.server.recorded = {'einfahrt': [(self.DAY, self.DAY + 60), (late, late + 60)]}
        entries, follows = self.load(self.DAY + 7200, late + 100)
        self.assertEqual([entry.segment.start for entry in entries], [late])
        self.assertIsNone(follows)
        self.assertEqual(self.load(late + 7200, late + 7300), ([], None))

    def test_events_show_in_their_block(self):
        self.server.recorded = {'einfahrt': [(self.DAY, self.DAY + 1200)]}
        self.server.start_event('a', 'einfahrt', 'detection', ('car',), start=self.DAY + 290)
        self.server.end_event('a', self.DAY + 310)
        self.server.start_event('b', 'einfahrt', 'alert', ('person',), start=self.DAY + 400)
        self.server.end_event('b', self.DAY + 420)
        self.server.start_event('c', 'haustuer', start=self.DAY + 700)
        entries, _ = self.load(self.DAY, self.DAY + 1200)
        self.assertEqual([(entry.segment.severity, entry.segment.labels) for entry in entries], [
            ('detection', ('car',)), ('alert', ('car', 'person')), ('', ()), ('', ())])

    def test_pictures_from_recordings(self):
        self.server.recorded = {'einfahrt': [(self.DAY, self.DAY + 300)]}
        entry = self.load(self.DAY, self.DAY + 300)[0][0]
        for self.server.old_style in (False, True):
            self.assertEqual(archive.fetch_thumb(self.client, entry), ('.jpg', PLAIN_JPEG))

    def test_playback_stops_at_a_gap(self):
        self.server.recorded = {'einfahrt': [
            (self.DAY, self.DAY + 900), (self.DAY + 1500, self.DAY + 1800)]}
        entries, _ = self.load(self.DAY, self.DAY + 1800)
        parts = timeline.parts(entries, 150)
        self.assertEqual(parts[0], (self.DAY, self.DAY + 150))
        self.assertEqual(parts[-1][1], self.DAY + 900)
        self.assertEqual(len(parts), 6)


class SwitchTest(unittest.TestCase):
    def setUp(self):
        self.server = FakeFrigate()
        self.addCleanup(self.server.stop)
        self.client = frigate.FrigateClient(self.server.url)
        self.addCleanup(self.client.close)
        self.camera = self.server.config['cameras']['einfahrt']
        self.camera.update(
            enabled_in_config=True, detect={'enabled': True},
            record={'enabled': True, 'enabled_in_config': True},
            audio={'enabled': False, 'enabled_in_config': False})

    def test_states(self):
        self.camera['record']['enabled'] = False
        found = switches.states(self.server.config, switches.read_activity(self.client))
        self.assertEqual(found['einfahrt'], {
            'enabled': True, 'detect': True, 'recordings': False, 'snapshots': False})
        # Ohne Auskunft zählt die Konfiguration. Was dort fehlt, wird nicht geraten.
        self.assertEqual(switches.states(self.server.config)['einfahrt'], {
            'enabled': True, 'detect': True, 'recordings': False})

    def test_camera_that_is_off_can_be_switched_on(self):
        self.camera['enabled'] = False
        self.assertNotIn('einfahrt', frigate.camera_names(self.server.config))
        self.assertIn('einfahrt', switches.cameras(self.server.config))
        self.assertNotIn('alt', switches.cameras(self.server.config))
        self.assertTrue(switches.switch(self.client, 'einfahrt', 'enabled', True))
        self.assertTrue(self.camera['enabled'])

    def test_switch(self):
        self.assertTrue(switches.switch(self.client, 'einfahrt', 'recordings', False))
        self.assertFalse(self.camera['record']['enabled'])
        self.assertEqual(self.server.switched, [('einfahrt/recordings/set', 'OFF')])

    def test_refusal_is_noticed(self):
        self.assertFalse(switches.switch(self.client, 'einfahrt', 'audio', True, 0.3))
        self.server.role = 'viewer'
        self.assertFalse(switches.switch(self.client, 'einfahrt', 'detect', False, 0.3))
        self.assertTrue(self.camera['detect']['enabled'])

    def test_role(self):
        self.assertTrue(switches.may_switch(self.client.optional('/api/profile')))
        self.server.role = 'viewer'
        self.assertFalse(switches.may_switch(self.client.optional('/api/profile')))
        self.server.role = None     # ältere Version
        self.assertTrue(switches.may_switch(self.client.optional('/api/profile')))

    def test_profiles(self):
        self.assertEqual(switches.profiles(self.server.config), {})
        self.server.config['profiles'] = {'away': {'friendly_name': 'Unterwegs'}, 'zu_hause': {}}
        self.assertEqual(switches.profiles(self.server.config),
                         {'away': 'Unterwegs', 'zu_hause': 'Zu hause'})

        def active():
            return switches.active_profile(self.client.optional('/api/profiles'))
        self.assertEqual(active(), 'none')
        self.assertTrue(switches.choose_profile(self.client, 'away'))
        self.assertEqual(active(), 'away')
        self.assertTrue(switches.choose_profile(self.client, switches.NO_PROFILE))
        self.assertFalse(switches.choose_profile(self.client, 'fehlt', 0.3))
        self.assertIsNone(switches.active_profile(None))


class StatusTest(unittest.TestCase):
    def test_read(self):
        state = status.read({
            'cameras': {'einfahrt': {'camera_fps': 5.1, 'detection_enabled': False},
                        'haustuer': {'camera_fps': 0.0}},
            'detectors': {'coral': {'inference_speed': 8.5}},
            'cpu_usages': {'frigate.full_system': {'cpu': '12.3', 'mem': '40.0'}},
            'service': {'version': '0.17.1-abc', 'latest_version': '0.18.0', 'uptime': 7200,
                        'storage': {'/media/frigate/recordings': {
                            'total': 1000.0, 'used': 250.0, 'free': 750.0}}}},
            ['einfahrt', 'haustuer', 'neu'])
        self.assertEqual(state.cameras, [
            ('einfahrt', 5.1, False), ('haustuer', 0.0, True), ('neu', None, True)])
        self.assertEqual(state.storage, (1000, 250, 750))
        self.assertEqual((state.cpu, state.detectors), (12.3, [('coral', 8.5)]))
        self.assertTrue(status.newer(state.version, state.latest))

    def test_missing_values(self):
        state = status.read({}, ['einfahrt'])
        self.assertEqual((state.storage, state.cpu, state.uptime), (None, None, None))
        for version, latest in (('0.18.0-x', '0.18.0'), ('0.18.1', '0.18.0'),
                                ('', '0.18.0'), ('0.18.0', 'unknown'), ('dev-abc', '0.18.0')):
            self.assertFalse(status.newer(version, latest), (version, latest))


class AbilitiesTest(unittest.TestCase):
    def test_only_what_is_set_up(self):
        config = {'cameras': {'a': {'record': {'enabled': True}}, 'b': {},
                              'c': {'enabled': False, 'record': {'enabled': True}}}}
        self.assertEqual(frigate.abilities(config), {'recording': ['a'], 'search': False})
        config['semantic_search'] = {'enabled': True}
        self.assertTrue(frigate.abilities(config)['search'])


class WebSocketTest(unittest.TestCase):
    def setUp(self):
        self.server, client = socket.socketpair()
        self.addCleanup(self.server.close)
        with mock.patch.object(WebSocket, '_handshake'):
            self.client = WebSocket(client, 'x', '/')
        self.addCleanup(self.client.close)

    def test_sizes(self):
        for size in (0, 1, 125, 126, 65535, 65536, 300000):
            data = b'x' * size
            thread = threading.Thread(target=self.server.sendall, args=(frame(1, data),))
            thread.start()
            self.assertEqual(self.client.receive(3), data, size)
            thread.join()

    def test_fragments_with_ping_in_between(self):
        self.server.sendall(frame(1, b'Hal', final=False) + frame(9, b'p')
                            + frame(0, b'lo') + frame(1, b'zwei'))
        self.assertEqual(self.client.receive(1), b'Hallo')
        self.assertEqual(self.client.receive(1), b'zwei')
        pong = self.server.recv(64)
        self.assertEqual(pong[0], 0x8A)
        self.assertTrue(pong[1] & 0x80, 'Client muss maskieren')

    def test_split_delivery_and_silence(self):
        self.assertIsNone(self.client.receive(0.05))
        data = frame(1, b'y' * 200)
        self.server.sendall(data[:3])
        self.assertIsNone(self.client.receive(0.05))
        self.server.sendall(data[3:])
        self.assertEqual(self.client.receive(1), b'y' * 200)

    def test_close(self):
        self.server.sendall(frame(8, b''))
        with self.assertRaises(WebSocketClosed):
            self.client.receive(1)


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

    def test_push_and_poll_do_not_double(self):
        tracker = self.tracker()
        self.assertEqual(self.ids(tracker.push(review('a'))), ['a'])
        self.assertEqual(self.ids(tracker.push(review('a'))), [])
        fresh, running = tracker.update([review('a')])
        self.assertEqual((fresh, list(running)), ([], ['einfahrt']))
        _, running = tracker.push(review('a', end=1010.0), 1011)
        self.assertEqual(running, {})

    def test_push_before_first_poll_stays_quiet(self):
        tracker = EventTracker(EventFilter())
        self.assertEqual(self.ids(tracker.push(review('a'))), [])
        self.assertEqual(self.ids(tracker.update([review('a')])), [])

    def test_push_respects_filters(self):
        tracker = self.tracker(cameras=['haustuer'])
        self.assertEqual(tracker.push(review('a')), ([], {}))
        self.assertEqual(tracker.push('Unsinn'), ([], {}))

    def test_broken_entries_are_skipped(self):
        self.assertEqual(self.ids(self.tracker().update([{}, {'id': 1}, review('a')])), ['a'])


class LayoutTest(unittest.TestCase):
    def test_jpeg_size(self):
        self.assertEqual(layout.jpeg_size(PLAIN_JPEG), (64, 36))
        self.assertIsNone(layout.jpeg_size(b'\xff\xd8\xff'))

    def test_everything_stays_on_screen(self):
        wide, portrait = 16 / 9, 9 / 16
        corners = (layout.TOP_RIGHT, layout.TOP_LEFT, layout.BOTTOM_RIGHT, layout.BOTTOM_LEFT)
        mixes = [[position] * 4 for position in corners + (layout.CENTER,)]
        mixes += [[a, b, c, d] for a in corners for b in corners for c in corners[:2]
                  for d in corners[2:]]
        for screen in ((1920, 1080), (1280, 720)):
            for percent in (15, 30, 60, 88):
                for aspects in ([wide], [portrait], [wide] * 4, [wide, portrait, 4 / 3, wide]):
                    for mix in mixes:
                        self.check(screen, [
                            layout.Wish(aspect, position, percent)
                            for aspect, position in zip(aspects, mix)])

    def check(self, screen, wishes):
        label = (screen, wishes)
        tiles = layout.arrange(screen[0], screen[1], wishes, True)
        frames = [tile.frame for tile in tiles]
        for frame_, tile in zip(frames, tiles):
            self.assertGreaterEqual(min(frame_.x, frame_.y), 0, label)
            self.assertLessEqual(frame_.x + frame_.width, screen[0], label)
            self.assertLessEqual(frame_.y + frame_.height, screen[1], label)
            self.assertGreater(min(tile.image.width, tile.image.height,
                                   tile.caption.width), 0, label)
        for index, one in enumerate(frames):
            for two in frames[index + 1:]:
                self.assertTrue(
                    one.x + one.width <= two.x or two.x + two.width <= one.x
                    or one.y + one.height <= two.y or two.y + two.height <= one.y, label)

    def test_picture_is_not_distorted(self):
        for aspect in (16 / 9, 4 / 3, 9 / 16, 32 / 9):
            image = layout.arrange(1920, 1080, [layout.Wish(aspect, 0, 30)])[0].image
            self.assertAlmostEqual(image.width / image.height, aspect, delta=0.03)

    def test_center(self):
        frame_ = layout.arrange(1920, 1080, [layout.Wish(16 / 9, layout.CENTER, 50)])[0].frame
        self.assertAlmostEqual(frame_.x + frame_.width / 2, 960, delta=1)
        self.assertAlmostEqual(frame_.y + frame_.height / 2, 540, delta=1)


class OverviewTest(unittest.TestCase):
    def test_cells_stay_inside_and_apart(self):
        for count in range(1, layout.PER_PAGE + 1):
            cells = layout.grid(count)
            self.assertEqual(len(cells), count)
            for cell in cells:
                frame = cell.frame
                self.assertGreaterEqual(frame.x, layout.GRID.x)
                self.assertGreaterEqual(frame.y, layout.GRID.y)
                self.assertLessEqual(frame.x + frame.width, layout.GRID.x + layout.GRID.width)
                self.assertLessEqual(frame.y + frame.height, layout.GRID.y + layout.GRID.height)
                self.assertAlmostEqual(cell.image.width / cell.image.height, 16 / 9, delta=.02)
            for first in cells:
                for second in cells:
                    if first is not second:
                        self.assertTrue(
                            first.frame.x + first.frame.width <= second.frame.x
                            or second.frame.x + second.frame.width <= first.frame.x
                            or first.frame.y + first.frame.height <= second.frame.y
                            or second.frame.y + second.frame.height <= first.frame.y)

    def test_every_field_can_be_reached(self):
        for count in range(0, layout.PER_PAGE + 1):
            for extras in (1, 2):
                columns = layout.grid_shape(count)[0]
                reached, waiting = {0}, [0]
                while waiting:
                    index = waiting.pop()
                    for direction in ('left', 'right', 'up', 'down'):
                        step = layout.grid_step(index, direction, count, columns, extras)
                        self.assertTrue(0 <= step < count + extras, (count, index, direction))
                        if step not in reached:
                            reached.add(step)
                            waiting.append(step)
                self.assertEqual(len(reached), count + extras, count)

    def test_way_down_and_back(self):
        # 5 Kameras in 3 Spalten: unter dem dritten Bild ist keines mehr
        self.assertEqual(layout.grid_step(2, 'down', 5, 3, 1), 4)
        self.assertEqual(layout.grid_step(4, 'down', 5, 3, 1), 5)
        self.assertEqual(layout.grid_step(5, 'up', 5, 3, 1), 3)
        self.assertEqual(layout.grid_step(0, 'up', 5, 3, 1), 0)

    def test_birdseye(self):
        self.assertTrue(frigate.birdseye_shared({'birdseye': {'enabled': True, 'restream': True}}))
        for config in ({}, {'birdseye': None}, {'birdseye': {'enabled': True}},
                       {'birdseye': {'enabled': False, 'restream': True}},
                       {'birdseye': {'enabled': True, 'restream': False}}):
            self.assertFalse(frigate.birdseye_shared(config))


class ButtonTest(unittest.TestCase):
    def test_known_and_unknown_skins(self):
        place = layout.button_place
        self.assertEqual(place('skin.estuary', {}), layout.BUTTON_PLACES['skin.estuary'])
        self.assertEqual(place('skin.estuary.modv2', {}),
                         layout.BUTTON_PLACES['skin.estuary.modv2'])
        self.assertEqual(place('skin.embuary-matrix', {}), layout.BUTTON_PLACES['skin.embuary'])
        self.assertEqual(place('skin.estuarial', {}), layout.BUTTON_ANYWHERE)

    def test_own_place_counts_for_one_skin_only(self):
        saved = {'skin.estuary': [0.25, 1.7], 'skin.kaputt': ['a', None], 'skin.kurz': [1]}
        self.assertEqual(layout.button_place('skin.estuary', saved), (0.25, 1.0))
        self.assertEqual(layout.button_place('skin.anders', saved), layout.BUTTON_ANYWHERE)
        self.assertEqual(layout.button_place('skin.kaputt', saved), layout.BUTTON_ANYWHERE)
        self.assertEqual(layout.button_place('skin.kurz', saved), layout.BUTTON_ANYWHERE)

    def test_same_spot_in_every_resolution(self):
        for width, height in ((1920, 1080), (1280, 720), (3840, 2160)):
            x, y, size = layout.button_box((0.5, 0.5), 150, width, height)
            self.assertAlmostEqual((x + size / 2) / width, 0.5, delta=.001)
            self.assertAlmostEqual((y + size / 2) / height, 0.5, delta=.001)
            self.assertAlmostEqual(size / height, 114 / 1080, delta=.001)


class RulesTest(unittest.TestCase):
    defaults = rules.Look(position=0, width=30, duration=20, sound=False, pause=False,
                          min_seconds=0, ignores_quiet=False)

    def segment(self, camera='einfahrt', label='person'):
        return parse_segment(review('a', camera, objects=[label]))

    def test_camera_overrides(self):
        text = rules.write_overrides({'haustuer': {'position': 4, 'sound': 1}, 'leer': {}})
        self.assertEqual(json.loads(text), {'haustuer': {'position': 4, 'sound': 1}})
        own = rules.Rules(self.defaults, rules.read_overrides(text))
        self.assertEqual(own.look('haustuer'), self.defaults._replace(position=4, sound=True))
        self.assertEqual(own.look('einfahrt'), self.defaults)

    def test_damaged_overrides_are_ignored(self):
        for text in ('', 'kaputt', '[]', '{"a": 5}', '{"a": {"position": "x", "fremd": 1}}'):
            self.assertEqual(rules.read_overrides(text), {}, text)

    def test_quiet_time_over_midnight(self):
        night = rules.Rules(self.defaults, {}, rules.QUIET_HIDE, '22:00', '06:00')
        for clock, quiet in (('21:59', False), ('22:00', True), ('00:00', True),
                             ('05:59', True), ('06:00', False), ('12:00', False)):
            self.assertEqual(night.is_quiet(rules.minutes(clock)), quiet, clock)
        noon = rules.Rules(self.defaults, {}, rules.QUIET_HIDE, '13:00:00', '14:30')
        self.assertTrue(noon.is_quiet(rules.minutes('14:29')))
        self.assertFalse(noon.is_quiet(rules.minutes('22:00')))
        for start, end in (('', '06:00'), ('25:00', '06:00'), ('08:00', '08:00')):
            broken = rules.Rules(self.defaults, {}, rules.QUIET_HIDE, start, end)
            self.assertFalse(broken.is_quiet(rules.minutes('08:00')), (start, end))

    def test_quiet_modes(self):
        loud = self.defaults._replace(sound=True)
        own = {'haustuer': {'quiet': 1}}
        now = rules.minutes('23:00')
        hide = rules.Rules(loud, own, rules.QUIET_HIDE)
        self.assertIsNone(hide.decide(self.segment(), now))
        self.assertEqual(hide.decide(self.segment(), rules.minutes('12:00')), loud)
        self.assertTrue(hide.decide(self.segment('haustuer'), now).sound)
        silent = rules.Rules(loud, own, rules.QUIET_SILENT)
        self.assertFalse(silent.decide(self.segment(), now).sound)
        persons = rules.Rules(loud, own, rules.QUIET_PERSONS)
        self.assertIsNotNone(persons.decide(self.segment(), now))
        self.assertIsNone(persons.decide(self.segment(label='car'), now))
        self.assertIsNotNone(rules.Rules(loud).decide(self.segment(), now))

    def test_presence(self):
        self.assertEqual(rules.longest_presence([], 100), 0)
        self.assertEqual(rules.longest_presence([
            {'start_time': 90.0, 'end_time': 91.0}, {'start_time': 95.0, 'end_time': None}],
            100), 5)


class KeymapTest(unittest.TestCase):
    def actions(self, text):
        root = ElementTree.fromstring(text.encode('utf-8'))
        self.assertEqual(root.tag, 'keymap')
        return {(section.tag, device.tag, key.tag): key.text
                for section in root for device in section for key in device}

    def test_menus_stay_usable(self):
        actions = self.actions(keymaps.for_tile(keymaps.TILE))
        everywhere = {key for section, _, key in actions if section == 'global'}
        self.assertEqual(everywhere, {'menu', 'c', 'title'})
        self.assertEqual({section for section, _, _ in actions},
                         {'global'} | set(keymaps.FILM))

    def test_film_keys_for_all_kinds_of_remotes(self):
        actions = self.actions(keymaps.for_tile(keymaps.TILE))
        for device, key, command in (
                ('keyboard', 'return', 'tile_open'), ('keyboard', 'enter', 'tile_open'),
                ('keyboard', 'backspace', 'tile_close'), ('keyboard', 'browser_back', 'tile_close'),
                ('keyboard', 'escape', 'tile_close'),
                ('remote', 'select', 'tile_open'), ('remote', 'back', 'tile_close')):
            self.assertEqual(actions['fullscreenvideo', device, key],
                             'NotifyAll(script.service.frigate.overlay,{})'.format(command))
        # Die Menütaste öffnet im Film weiterhin die Steuerleiste
        self.assertNotIn(('fullscreenvideo', 'keyboard', 'menu'), actions)

    def test_large_picture_closes_everywhere(self):
        actions = self.actions(keymaps.for_tile(keymaps.LARGE))
        self.assertIn('tile_close', actions['global', 'keyboard', 'backspace'])
        self.assertIn('tile_close', actions['home', 'remote', 'back'])

    def test_learned_key(self):
        root = ElementTree.fromstring(keymaps.for_learned(61590, keymaps.LIVE).encode('utf-8'))
        keys = root.findall('./*/keyboard/key')
        self.assertEqual({key.get('id') for key in keys}, {'61590'})
        self.assertEqual({key.text for key in keys},
                         {'NotifyAll(script.service.frigate.overlay,live)'})
        self.assertEqual({key.get('mod') for key in keys}, {None})

    def test_long_press_is_an_extra_not_a_number(self):
        # Kodi verwirft Nummern über 0x00FFFFFF
        text = keymaps.for_learned(0x0100F0D8, keymaps.LIVE)
        keys = ElementTree.fromstring(text.encode('utf-8')).findall('./*/keyboard/key')
        self.assertEqual({(key.get('id'), key.get('mod')) for key in keys},
                         {(str(0xF0D8), 'longpress')})
        self.assertIsNone(keymaps.broken_code(text))
        old = '<keymap><global><keyboard><key id="{}">x</key></keyboard></global></keymap>'
        self.assertEqual(keymaps.broken_code(old.format(0x0100F0D8)), 0x0100F0D8)
        self.assertIsNone(keymaps.broken_code(old.format(61590)))

    def test_bar_button(self):
        for reach, key in ((0, 'down'), (1, 'up')):
            self.assertEqual(self.actions(keymaps.for_bar(3002, reach)), {
                ('videoosd', device, key): 'SetFocus(3002)'
                for device in ('keyboard', 'remote')})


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
        version = text.split('name="Frigate Overlay" version="')[1].split('"')[0]
        manifest.write_text(text.replace(
            'version="{}"'.format(version), 'version="99.0.0"', 1), encoding='utf-8')
        self.assertEqual(self.build().returncode, 0)
        folder = self.folder / 'zips' / 'script.service.frigate.overlay'
        self.assertEqual(len(list(folder.glob('*.zip'))), 2)


if __name__ == '__main__':
    unittest.main()
