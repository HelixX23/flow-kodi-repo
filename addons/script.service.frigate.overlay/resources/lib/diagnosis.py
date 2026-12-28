# -*- coding: utf-8 -*-
"""Prüft die Verbindung zu Frigate Schritt für Schritt, ohne Kodi.

Jeder Schritt setzt den vorigen voraus: Erst wenn der Name bekannt ist, lohnt sich
der Port, erst danach die Verschlüsselung und so weiter. Beim ersten Fehler ist
Schluss, denn alles Weitere wäre nur eine Folge davon. Sofortmeldungen und Livebild
dagegen sind Zugaben. Fehlen sie, geht der Rest trotzdem.

Befunde und Tipps sind (Schlüssel, Werte …), TEXTS nennt die Nummern der Texte.
"""
import errno
import ipaddress
import re
import socket
import ssl
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit

from . import status
from .client import (AUTH_PORT, DEFAULT_PORT, FrigateClient, FrigateError, camera_names,
                     live_stream, tls_context, wants_https)
from .rtsp import RTSP_PORT, StreamError, check_stream, stream_address

# Zustände
OK, WARN, FAIL = 'ok', 'warn', 'fail'

# Schritte in ihrer Reihenfolge
NAME, PORT, TLS, ANSWER, LOGIN, CAMERAS, EVENTS, PUSH, LIVE = TOPICS = (
    'name', 'port', 'tls', 'answer', 'login', 'cameras', 'events', 'push', 'live')

# Wie ein Rechner auf einen Verbindungsversuch reagiert
OPEN, REFUSED, SILENT, NO_HOST, NO_NETWORK, UNKNOWN, ODD = (
    'open', 'refused', 'silent', 'no_host', 'no_network', 'unknown', 'odd')

CONNECT_SECONDS = 4
NEIGHBOUR_SECONDS = 2       # für die anderen Ports von Frigate
ANSWER_SECONDS = 8
FRIGATE_PORTS = (DEFAULT_PORT, AUTH_PORT, RTSP_PORT)
MOST_ADDRESSES = 3          # so viele Adressen eines Namens werden probiert

# Windows zählt anders als alle anderen
HOST_ERRORS = {errno.EHOSTUNREACH, getattr(errno, 'EHOSTDOWN', 10064), 10064, 10065}
NETWORK_ERRORS = {errno.ENETUNREACH, errno.ENETDOWN, 10050, 10051}

# Fehlernummern von OpenSSL
CERTIFICATES = {9: 'cert_early', 10: 'cert_expired', 18: 'cert_self', 19: 'cert_self',
                20: 'cert_self', 21: 'cert_self', 62: 'cert_name', 64: 'cert_name'}

# Nummern der Texte, fortlaufend ab 30800
TEXTS = {key: 30800 + index for index, key in enumerate("""
name port tls answer login cameras events push live name_ok name_unknown port_ok refused
blocked silent no_host no_network net_error tls_ok tls_unchecked tls_failed cert_self
cert_expired cert_early cert_name cert_other needs_http needs_https version answers mute
gateway redirect denied stranger odd_answer login_none login_ok login_missing login_wrong
login_locked cameras_ok cameras_none cameras_dark events_ok events_old push_ok push_failed
live_ok live_none live_missing live_broken live_login live_login_wrong tip_ip tip_network
tip_address tip_docker tip_other_port tip_login_port tip_firewall tip_power tip_subnet
tip_cert_off tip_clock tip_use tip_wait tip_proxy tip_password tip_later tip_camera
tip_websocket tip_go2rtc tip_live_port tip_live_login""".split())}

Step = namedtuple('Step', 'topic state findings tips detail')
Reach = namedtuple('Reach', 'kind address detail')


class _Stop(Exception):
    """Ein Schritt ist fehlgeschlagen, die nächsten wären sinnlos."""


class Diagnosis:
    def __init__(self, settings, announce=lambda topic: True):
        """settings: wie kodi.Settings.
        announce: wird vor jedem Schritt gerufen. False bricht die Prüfung ab.
        """
        self._settings = settings
        self._announce = announce
        parts = urlsplit(settings.url)
        self._https = parts.scheme == 'https'
        self._host = parts.hostname
        self._port = parts.port or (443 if self._https else 80)
        self._client = FrigateClient(settings.url, settings.username, settings.password,
                                     settings.verify_tls, ANSWER_SECONDS)
        self._config = {}
        self.steps = []
        self.left = []      # was nach einem Fehler nicht mehr geprüft wurde

    def run(self):
        """Rückgabe: alle Schritte bis zum ersten Fehler."""
        work = ((NAME, self._name), (PORT, self._connect), (TLS, self._encrypt),
                (ANSWER, self._answer), (LOGIN, self._login), (CAMERAS, self._cameras),
                (EVENTS, self._events), (PUSH, self._push), (LIVE, self._live))
        work = [(topic, check) for topic, check in work if self._concerns(topic)]
        self.left = [topic for topic, _ in work]
        try:
            for topic, check in work:
                if not self._announce(topic):
                    break
                self.left.remove(topic)
                check()
        except _Stop:
            pass
        finally:
            self._client.close()
        return self.steps

    def _concerns(self, topic):
        return {NAME: not _is_address(self._host), TLS: self._https,
                PUSH: self._settings.push,
                LIVE: not self._settings.live_as_picture}.get(topic, True)

    def _add(self, topic, state, findings, tips=(), detail=''):
        self.steps.append(Step(topic, state, list(findings), list(tips), str(detail)))

    def _fail(self, topic, finding, *tips, detail=''):
        self._add(topic, FAIL, [finding], tips, detail)
        raise _Stop

    # -- Netzwerk ------------------------------------------------------------------

    def _name(self):
        try:
            addresses = _addresses(self._host, self._port)
        except OSError as error:
            if not own_address('192.0.2.1'):
                self._fail(NAME, ('no_network',), ('tip_network',), detail=error)
            self._fail(NAME, ('name_unknown', self._host), ('tip_ip',), detail=error)
        self._add(NAME, OK, [('name_ok', self._host, addresses[0])])

    def _connect(self):
        found = reach(self._host, self._port, CONNECT_SECONDS)
        if found.kind == OPEN:
            self._add(PORT, OK, [('port_ok', self._host, self._port)])
            return
        if found.kind == NO_NETWORK:
            self._fail(PORT, ('no_network',), ('tip_network',), detail=found.detail)
        if found.kind == ODD:
            self._fail(PORT, ('net_error', found.detail), ('tip_address',),
                       detail=found.detail)
        others = self._neighbours()
        alive = found.kind == REFUSED or any(
            kind in (OPEN, REFUSED) for kind in others.values())
        tips = self._elsewhere([port for port in others if others[port] == OPEN])
        if found.kind == REFUSED:
            finding = ('refused', self._host, self._port)
            tips = tips or [('tip_docker', self._port)]
        elif alive:
            finding = ('blocked', self._host, self._port)
            tips.append(('tip_firewall', self._port))
        else:
            finding = (found.kind, self._host)
            tips.append(('tip_power',))
            own = own_address(found.address or self._host)
            if found.address and _other_network(own, found.address):
                tips.append(('tip_subnet', own, found.address))
        self._fail(PORT, finding, *tips, detail=found.detail)

    def _neighbours(self):
        """{Port: Reaktion} für die übrigen Ports, die Frigate benutzt."""
        ports = [port for port in FRIGATE_PORTS if port != self._port]
        with ThreadPoolExecutor(max_workers=len(ports)) as pool:
            return dict(zip(ports, pool.map(
                lambda port: reach(self._host, port, NEIGHBOUR_SECONDS).kind, ports)))

    def _elsewhere(self, ports=(DEFAULT_PORT, AUTH_PORT)):
        """Tipps, falls Frigate auf seinem anderen Port antwortet.

        Ein offener Port allein genügt nicht: Port 5000 zum Beispiel benutzt
        auch die Verwaltung von Synology.
        """
        found = [(port, _frigate_at(self._host, port))
                 for port in ports if port not in (self._port, RTSP_PORT)]
        return [('tip_login_port' if port == AUTH_PORT else 'tip_other_port', port, address)
                for port, address in found if address]

    def _encrypt(self):
        verify = self._settings.verify_tls
        try:
            _shake_hands(self._host, self._port, tls_context(verify))
        except ssl.SSLCertVerificationError as error:
            kind = CERTIFICATES.get(error.verify_code)
            finding = (kind,) if kind else ('cert_other', error.verify_message)
            if kind == 'cert_name':
                finding = (kind, self._host)
            tips = [('tip_clock',)] if kind == 'cert_early' else []
            self._fail(TLS, finding, *(tips + [('tip_cert_off',)]), detail=error)
        except OSError as error:
            if self._client.speaks_plain_http():
                self._fail(TLS, ('needs_http', self._port), self._use('http'), detail=error)
            self._fail(TLS, ('tls_failed',), ('tip_address',), detail=error)
        self._add(TLS, OK, [('tls_ok',) if verify else ('tls_unchecked',)])

    def _use(self, scheme):
        return ('tip_use', self._settings.url.replace(
            urlsplit(self._settings.url).scheme, scheme, 1))

    # -- Frigate -------------------------------------------------------------------

    def _answer(self):
        try:
            code, headers, body = self._client.look('/api/version')
        except FrigateError as error:
            if not self._https and self._speaks_tls():
                self._fail(ANSWER, ('needs_https', self._port), self._use('https'),
                           detail=error)
            self._fail(ANSWER, ('mute',), ('tip_wait',), detail=error)
        detail = 'HTTP {}, Server {}'.format(code, headers.get('Server'))
        if wants_https(code, body):
            self._fail(ANSWER, ('needs_https', self._port), self._use('https'), detail=detail)
        if code in (502, 503, 504):
            self._fail(ANSWER, ('gateway', code), ('tip_wait',), detail=detail)
        if 300 <= code < 400:
            self._redirected(headers.get('Location') or '', detail)
        if code == 401 and 'WWW-Authenticate' in headers or code == 403:
            self._fail(ANSWER, ('denied', code), ('tip_proxy',), detail=detail)
        if code == 401:
            self._add(ANSWER, OK, [('answers',)])
        elif _version(code, body):
            self._add(ANSWER, OK, [('version', _version(code, body))])
        else:
            self._fail(ANSWER, ('stranger', code),
                       *(self._elsewhere() or [('tip_address',)]), detail=detail)

    def _redirected(self, location, detail):
        target = urlsplit(urljoin(self._settings.url + '/', location))
        detail = '{} nach {}'.format(detail, location)
        if target.path.endswith('/api/version'):    # nur andere Adresse, gleicher Pfad
            address = target.geturl()[:-len('/api/version')]
            self._fail(ANSWER, ('redirect', address), ('tip_use', address), detail=detail)
        self._fail(ANSWER, ('redirect', target.netloc + target.path), ('tip_proxy',),
                   detail=detail)

    def _speaks_tls(self):
        try:
            _shake_hands(self._host, self._port, tls_context(False))
            return True
        except OSError:
            return False

    def _login(self):
        try:
            code, _, _ = self._client.look('/api/config')
            if code == 200:
                self._add(LOGIN, OK, [('login_none',)])
            elif code == 401:
                if not self._settings.username:
                    self._fail(LOGIN, ('login_missing',), ('tip_password',))
                self._client.login()
            self._config = self._client.config()
        except FrigateError as error:
            self._login_failed(error)
        if code != 200:
            self._add(LOGIN, OK, [('login_ok', self._settings.username)])

    def _login_failed(self, error):
        code = error.detail.split(' ')[-1]
        if error.reason == FrigateError.TOO_MANY:
            self._fail(LOGIN, ('login_locked',), ('tip_later',), detail=error)
        if error.reason == FrigateError.UNREACHABLE:
            self._fail(LOGIN, ('mute',), ('tip_wait',), detail=error)
        if error.detail in ('login 400', 'login 401', 'login 403'):
            self._fail(LOGIN, ('login_wrong',), ('tip_password',), detail=error)
        if error.reason == FrigateError.AUTH and not error.detail.startswith('login'):
            self._fail(LOGIN, ('denied', code), ('tip_proxy',), detail=error)
        self._fail(LOGIN, ('odd_answer', error.detail), ('tip_address',), detail=error)

    def _cameras(self):
        names = camera_names(self._config)
        if not names:
            self._add(CAMERAS, WARN, [('cameras_none',)], [('tip_camera',)])
            return
        try:
            measured = status.read(self._client.optional('/api/stats') or {}, names).cameras
        except (FrigateError, AttributeError):
            measured = []
        dark = [names[camera.name] for camera in measured if camera.fps == 0]
        findings = [('cameras_ok', len(names), _listed(names.values()))]
        if dark:
            findings.append(('cameras_dark', _listed(dark)))
        self._add(CAMERAS, WARN if dark else OK, findings, [('tip_camera',)] if dark else [])

    def _events(self):
        try:
            self._client.reviews(limit=1)
        except FrigateError as error:
            if error.reason == FrigateError.TOO_OLD:
                self._fail(EVENTS, ('events_old',), detail=error)
            self._fail(EVENTS, ('odd_answer', error.detail), ('tip_wait',), detail=error)
        self._add(EVENTS, OK, [('events_ok',)])

    # -- Zugaben -------------------------------------------------------------------

    def _push(self):
        try:
            self._client.open_websocket('/ws').close()
        except (FrigateError, OSError) as error:
            self._add(PUSH, WARN, [('push_failed',)], [('tip_websocket',)], error)
            return
        self._add(PUSH, OK, [('push_ok',)])

    def _live(self):
        names = camera_names(self._config)
        streams = {camera: live_stream(self._config, camera) for camera in names}
        missing = [names[camera] for camera, stream in streams.items() if not stream]
        streams = {camera: stream for camera, stream in streams.items() if stream}
        if not streams:
            self._add(LIVE, WARN, [('live_none',)], [('tip_go2rtc',)])
            return
        host, port = stream_address(self._settings.url, self._settings.live_address)
        found = reach(host, port, CONNECT_SECONDS)
        if found.kind != OPEN:
            finding = {REFUSED: ('refused', host, port), SILENT: ('blocked', host, port),
                       UNKNOWN: ('name_unknown', host)}.get(
                           found.kind, ('net_error', found.detail))
            if host != self._host and found.kind in (SILENT, NO_HOST):
                finding = (found.kind, host)
            self._add(LIVE, WARN, [finding], [('tip_live_port', port)], found.detail)
            return
        self._ask_streams(names, streams, missing, host, port)

    def _ask_streams(self, names, streams, missing, host, port):
        login = self._settings.live_username, self._settings.live_password

        def ask(stream):
            try:
                check_stream(host, port, stream, *login)
            except StreamError as error:
                return error
            return None

        with ThreadPoolExecutor(max_workers=6) as pool:
            errors = dict(zip(streams, pool.map(ask, streams.values())))
        detail = '; '.join('{}: {}'.format(streams[camera], error)
                           for camera, error in errors.items() if error)
        if any(error and error.reason == StreamError.AUTH for error in errors.values()):
            self._add(LIVE, WARN, [('live_login_wrong',) if login[0] else ('live_login',)],
                      [('tip_live_login',)], detail)
            return
        good = [names[camera] for camera, error in errors.items() if not error]
        broken = [names[camera] for camera, error in errors.items() if error]
        findings, tips = [], []
        if good:
            findings.append(('live_ok', _listed(good)))
        if broken:
            findings.append(('live_broken', _listed(broken)))
            tips.append(('tip_camera',))
        if missing:
            findings.append(('live_missing', _listed(missing)))
            tips.append(('tip_go2rtc',))
        self._add(LIVE, WARN if broken else OK, findings, tips, detail)


def reach(host, port, seconds):
    """Versucht eine Verbindung und deutet, was dabei passiert."""
    try:
        addresses = _addresses(host, port)
    except OSError as error:
        return Reach(UNKNOWN, '', str(error))
    results = []
    for address in addresses[:MOST_ADDRESSES]:
        try:
            socket.create_connection((address, port), seconds).close()
            return Reach(OPEN, address, '')
        except ConnectionRefusedError as error:
            results.append(Reach(REFUSED, address, str(error)))
        except socket.timeout as error:
            results.append(Reach(SILENT, address, str(error)))
        except OSError as error:
            kind = ODD
            if error.errno in HOST_ERRORS:
                kind = NO_HOST
            elif error.errno in NETWORK_ERRORS:
                kind = NO_NETWORK
            results.append(Reach(kind, address, str(error)))
    # Ein Name kann mehrere Adressen haben, zum Beispiel eine unbenutzte mit IPv6.
    # Am meisten sagt die Adresse aus, die überhaupt reagiert hat.
    order = (REFUSED, SILENT, NO_HOST, ODD, NO_NETWORK)
    return min(results, key=lambda result: order.index(result.kind))


def _version(code, body):
    """Die Version, falls das eine Antwort von Frigate auf /api/version ist."""
    text = body.decode('utf-8', 'replace').strip().strip('"')
    return text if code == 200 and re.match(r'\d+\.[\w.+-]{1,60}$', text) else ''


def _frigate_at(host, port):
    """Adresse, wenn dort Frigate antwortet, sonst ''."""
    for scheme in ('https', 'http') if port == AUTH_PORT else ('http',):
        address = '{}://{}'.format(scheme, _with_port(host, port))
        client = FrigateClient(address, verify_tls=False, timeout=NEIGHBOUR_SECONDS)
        try:
            code, _, body = client.look('/api/version')
            if _version(code, body) or code == 401 and port == AUTH_PORT:
                return address
        except FrigateError:
            pass
        finally:
            client.close()
    return ''


def own_address(target):
    """Adresse dieses Geräts auf dem Weg zum Ziel oder '' ohne Netzwerk."""
    try:
        family = socket.AF_INET6 if ':' in target else socket.AF_INET
        # Bei UDP legt das nur den Weg fest, es wird nichts gesendet
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.connect((target, 9))
            return probe.getsockname()[0]
    except OSError:
        return ''


def verdict(steps):
    """Der schlechteste Zustand aller Schritte."""
    found = {step.state for step in steps}
    return FAIL if FAIL in found else WARN if WARN in found else OK


def _addresses(host, port):
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except UnicodeError as error:       # zum Beispiel zu langer Name
        raise OSError(str(error))
    return list(dict.fromkeys(entry[4][0] for entry in found))


def _is_address(host):
    try:
        ipaddress.ip_address(host.split('%')[0])
        return True
    except ValueError:
        return False


def _other_network(own, target):
    """Ob beide zu Hause stehen, aber wohl in verschiedenen Netzen."""
    try:
        own, target = ipaddress.IPv4Address(own), ipaddress.IPv4Address(target)
    except ValueError:
        return False
    return (own.is_private and target.is_private and not own.is_loopback
            and own not in ipaddress.ip_network('{}/24'.format(target), strict=False))


def _shake_hands(host, port, context):
    with socket.create_connection((host, port), CONNECT_SECONDS) as connection:
        with context.wrap_socket(connection, server_hostname=host):
            pass


def _with_port(host, port):
    return '{}:{}'.format('[{}]'.format(host) if ':' in host else host, port)


def _listed(names):
    return ', '.join(names)
