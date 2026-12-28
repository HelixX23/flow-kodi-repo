# -*- coding: utf-8 -*-
"""Kleiner Frigate-Client, nur mit der Python-Standardbibliothek.

Benutzte Endpunkte (Frigate 0.14 oder neuer):
  /api/review                  laufende und vergangene Ereignisse
  /api/<kamera>/latest.jpg     aktuelles Kamerabild
  /api/events/<id>             wie lange ein Objekt schon verfolgt wird
  /api/config, /api/version    Kameraliste und Verbindungstest
  /api/<kamera>/ptz/info       was eine drehbare Kamera kann
  /clips/…, /api/…/clip.mp4    Bilder und Aufnahmen (archive.py)
  /api/<kamera>/recordings…    durchgehende Aufnahmen (timeline.py)
  /api/reviews/viewed          Ereignisse als gesehen markieren
  /api/exports, /api/export/…  dauerhaft gesicherte Aufnahmen
  /api/events/search           Textsuche
  /api/profile, /api/profiles  Rechte des Benutzers und Profile (switches.py)
  /api/stats                   Systemstatus (status.py)
  /ws                          Sofortmeldungen (push.py), Kamerasteuerung
                               (ptzmotor.py) und Kamera-Schalter (switches.py)

Port 5000 braucht keine Anmeldung. Auf Port 8971 meldet sich der Client mit
Benutzername und Passwort an und erneuert die Sitzung selbst.
"""
import http.client
import json
import socket
import ssl
import threading
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode, urlsplit

from .websocket import HandshakeRefused, WebSocket

DEFAULT_PORT = 5000
AUTH_PORT = 8971
MAX_BODY = 16 * 1024 * 1024
USER_AGENT = 'Kodi-Frigate-Overlay'

# So heißt die Gesamtansicht bei Frigate, als Bild und als Livestream
BIRDSEYE = 'birdseye'


class FrigateError(Exception):
    """Fehler mit maschinenlesbarem Grund, damit die Oberfläche übersetzen kann."""

    UNREACHABLE = 'unreachable'
    AUTH = 'auth'
    TOO_MANY = 'too_many'          # nach vielen Fehlversuchen sperrt Frigate kurz
    CERTIFICATE = 'certificate'
    NEEDS_HTTPS = 'needs_https'
    NEEDS_HTTP = 'needs_http'
    TOO_OLD = 'too_old'
    BAD_ANSWER = 'bad_answer'
    NOT_FOUND = 'not_found'
    FORBIDDEN = 'forbidden'

    def __init__(self, reason, detail=''):
        super().__init__('{}: {}'.format(reason, detail) if detail else reason)
        self.reason = reason
        self.detail = detail


def normalize_url(raw):
    """Macht aus '192.168.1.10' eine vollständige Adresse.

    Ohne http:// oder https:// gilt: Port 8971 spricht https, alles andere
    http, und ohne Port wird 5000 angenommen. Eine vollständig angegebene
    Adresse bleibt, wie sie ist.
    """
    raw = (raw or '').strip().rstrip('/')
    if not raw:
        return ''
    if '://' not in raw:
        parts = urlsplit('//' + raw)
        scheme = 'https' if parts.port == AUTH_PORT else 'http'
        netloc = parts.netloc
        if parts.port is None:
            netloc = '{}:{}'.format(netloc, DEFAULT_PORT)
        raw = '{}://{}{}'.format(scheme, netloc, parts.path)
    parts = urlsplit(raw)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError(raw)
    parts.port  # löst ValueError aus, wenn der Port keine Zahl ist
    path = parts.path.rstrip('/')
    if path.endswith('/api'):
        path = path[:-len('/api')]
    return '{}://{}{}'.format(parts.scheme, parts.netloc, path)


def tls_context(verify):
    context = ssl.create_default_context()
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def wants_https(status, body):
    """So antworten nginx, Caddy, Traefik und Apache auf http an einem https-Port."""
    return status == 400 and any(
        words in body for words in (b'HTTPS port', b'HTTPS server', b'SSL-enabled'))


class FrigateClient:
    """Thread-sicher: jeder Thread bekommt seine eigene Verbindung."""

    def __init__(self, url, username='', password='', verify_tls=True, timeout=5):
        parts = urlsplit(url)
        self.url = url
        self._https = parts.scheme == 'https'
        self._host = parts.hostname
        self._port = parts.port or (443 if self._https else 80)
        self._prefix = parts.path.rstrip('/')
        self._username = username
        self._password = password
        self._timeout = timeout
        self._local = threading.local()
        self._cookie = ''
        self._login_lock = threading.Lock()
        self._tls = tls_context(verify_tls) if self._https else None

    # -- öffentliche Aufrufe -------------------------------------------------

    def look(self, path):
        """Rohe Antwort ohne Anmeldung: (Status, Kopfzeilen, Inhalt)."""
        return self._send('GET', path)

    def login(self):
        self._login(self._cookie)

    def version(self):
        _, body = self._get('/api/version')
        return body.decode('utf-8', 'replace').strip().strip('"')

    def config(self):
        _, body = self._get('/api/config')
        data = self._json(body)
        if not isinstance(data, dict) or 'cameras' not in data:
            raise FrigateError(FrigateError.BAD_ANSWER, 'config')
        return data

    def reviews(self, cameras=(), alerts_only=False, limit=50):
        """Neueste Ereignisse zuerst. Rückgabe: (Serverzeit oder None, Liste)."""
        params = {'limit': limit}
        if cameras:
            params['cameras'] = ','.join(cameras)
        if alerts_only:
            params['severity'] = 'alert'
        try:
            headers, body = self._get('/api/review', params)
        except FrigateError as error:
            if error.reason == FrigateError.NOT_FOUND:
                raise FrigateError(FrigateError.TOO_OLD, 'review')
            raise
        data = self._json(body)
        if not isinstance(data, list):
            raise FrigateError(FrigateError.BAD_ANSWER, 'review')
        return _server_time(headers), data

    def history(self, severity, cameras=(), labels=(), before=None, after=None, limit=50,
                new_only=False):
        """Vergangene Ereignisse einer Stufe, neueste zuerst."""
        # Ohne „after“ liefert Frigate nur die letzten 24 Stunden und versteht
        # 0 als „nicht angegeben“. „reviewed“ steht bei 0 für die in Frigate
        # noch ungesehenen Ereignisse, sonst für alle.
        params = {'severity': severity, 'limit': limit, 'reviewed': 0 if new_only else 2,
                  'after': '{:.3f}'.format(max(1, after or 1))}
        if before:
            params['before'] = '{:.3f}'.format(before)
        if cameras:
            params['cameras'] = ','.join(cameras)
        if labels:
            params['labels'] = ','.join(labels)
        _, body = self._get('/api/review', params)
        data = self._json(body)
        if not isinstance(data, list):
            raise FrigateError(FrigateError.BAD_ANSWER, 'review')
        return data

    def picture(self, path):
        return self._get(path)[1]

    def stream(self, path, size):
        """Liefert eine große Datei stückweise, über eine eigene Verbindung."""
        for attempt in (0, 1):
            cookie = self._cookie
            headers = {'User-Agent': USER_AGENT, 'Accept': '*/*'}
            if cookie:
                headers['Cookie'] = cookie
            connection = None
            try:
                connection = self._connect()
                connection.request('GET', self._prefix + path, headers=headers)
                response = connection.getresponse()
                if response.status == 401 and not attempt:
                    self._login(cookie)
                    continue
                if response.status in (401, 403):
                    raise FrigateError(FrigateError.AUTH, 'HTTP {}'.format(response.status))
                if response.status == 404:
                    raise FrigateError(FrigateError.NOT_FOUND, path)
                if response.status != 200:
                    raise FrigateError(FrigateError.BAD_ANSWER,
                                       'HTTP {}'.format(response.status))
                while True:
                    chunk = response.read(size)
                    if not chunk:
                        return
                    yield chunk
            except (OSError, http.client.HTTPException) as error:
                raise FrigateError(FrigateError.UNREACHABLE, str(error))
            finally:
                if connection is not None:
                    connection.close()
                self.close()

    def latest_jpeg(self, camera, height=360, boxes=False):
        # Frigate 0.14 kennt "h", neuere Versionen "height". Überzählige
        # Parameter werden von beiden ignoriert.
        params = {'h': height, 'height': height, 'quality': 75}
        if boxes:
            params['bbox'] = 1
        _, body = self._get('/api/{}/latest.jpg'.format(quote(camera, safe='')), params)
        if body[:2] != b'\xff\xd8':
            raise FrigateError(FrigateError.BAD_ANSWER, 'jpeg')
        return body

    def event(self, identifier):
        """Einzelnes verfolgtes Objekt oder None, wenn Frigate es nicht speichert."""
        try:
            _, body = self._get('/api/events/{}'.format(quote(identifier, safe='')))
        except FrigateError as error:
            if error.reason == FrigateError.NOT_FOUND:
                return None
            raise
        data = self._json(body)
        return data if isinstance(data, dict) else None

    def ptz_info(self, camera):
        """Was eine drehbare Kamera kann. Leer, wenn sie fest montiert ist."""
        try:
            _, body = self._get('/api/{}/ptz/info'.format(quote(camera, safe='')))
        except FrigateError as error:
            if error.reason == FrigateError.NOT_FOUND:
                return {}
            raise
        return self._json(body)

    # -- Aufnahmen, Exporte, Suche, Status -----------------------------------

    def recording_summary(self, camera):
        """Stunden mit Aufnahmen. In UTC, denn der Name der eigenen Zeitzone
        ist in Kodi nicht auf jedem Gerät bekannt."""
        return self._list('/api/{}/recordings/summary'.format(quote(camera, safe='')),
                          {'timezone': 'utc'})

    def recordings(self, camera, after, before):
        return self._list('/api/{}/recordings'.format(quote(camera, safe='')),
                          {'after': '{:.3f}'.format(after), 'before': '{:.3f}'.format(before)})

    def exports(self):
        return self._list('/api/exports')

    def start_export(self, camera, start, end, name):
        self._change('POST', '/api/export/{}/start/{:.3f}/end/{:.3f}'.format(
            quote(camera, safe=''), start, end), {'source': 'recordings', 'name': name[:250]})

    def mark_seen(self, identifiers):
        self._change('POST', '/api/reviews/viewed', {'ids': list(identifiers)})

    def mark_new(self, identifier):
        self._change('DELETE', '/api/review/{}/viewed'.format(quote(identifier, safe='')))

    def search(self, text, limit=60):
        return self._list('/api/events/search', {
            'query': text, 'search_type': 'thumbnail,description', 'limit': limit,
            'include_thumbnails': 0})

    def stats(self):
        data = self._json(self._get('/api/stats')[1])
        if not isinstance(data, dict):
            raise FrigateError(FrigateError.BAD_ANSWER, 'stats')
        return data

    def optional(self, path):
        """Auskunft, die nicht jede Version oder nicht jeder Benutzer bekommt."""
        try:
            return self._json(self._get(path)[1])
        except FrigateError as error:
            if error.reason in (FrigateError.NOT_FOUND, FrigateError.AUTH,
                                FrigateError.BAD_ANSWER):
                return None
            raise

    def media_address(self, path):
        """Adresse samt Anmeldung, unter der Kodi eine Datei selbst abspielt."""
        options = {}
        if self._cookie:
            options['Cookie'] = self._cookie
        if self._https and self._tls.verify_mode == ssl.CERT_NONE:
            options['verifypeer'] = 'false'
        return '{}{}{}'.format(self.url, path, '|' + urlencode(options) if options else '')

    def _list(self, path, params=None):
        data = self._json(self._get(path, params)[1])
        if not isinstance(data, list):
            raise FrigateError(FrigateError.BAD_ANSWER, path)
        return data

    def open_websocket(self, path):
        for attempt in (0, 1):
            cookie = self._cookie
            try:
                connection = socket.create_connection(
                    (self._host, self._port), self._timeout)
                if self._https:
                    connection = self._tls.wrap_socket(
                        connection, server_hostname=self._host)
                headers = {'User-Agent': USER_AGENT}
                if cookie:
                    headers['Cookie'] = cookie
                return WebSocket(connection, urlsplit(self.url).netloc,
                                 self._prefix + path, headers)
            except HandshakeRefused as error:
                if error.status != 401 or attempt:
                    raise
                self._login(cookie)
            finally:
                self.close()

    def close(self):
        """Schließt die Verbindung des aufrufenden Threads."""
        connection = getattr(self._local, 'connection', None)
        self._local.connection = None
        if connection is not None:
            connection.close()

    # -- Anmeldung -----------------------------------------------------------

    def _login(self, stale_cookie):
        with self._login_lock:
            if self._cookie != stale_cookie:
                return  # ein anderer Thread war schneller
            if not self._username:
                raise FrigateError(FrigateError.AUTH, 'no credentials')
            self._cookie = ''
            body = json.dumps({'user': self._username, 'password': self._password})
            status, headers, _ = self._send(
                'POST', '/api/login', body.encode('utf-8'),
                {'Content-Type': 'application/json', 'X-CSRF-TOKEN': '1'})
            if status == 429:
                raise FrigateError(FrigateError.TOO_MANY)
            if status != 200 or not self._cookie:
                raise FrigateError(FrigateError.AUTH, 'login {}'.format(status))

    def _remember_cookie(self, headers):
        # Der Cookie-Name ist in Frigate einstellbar, deshalb zählt nur, dass
        # ein Wert mitkommt. Frigate schickt vor Ablauf von selbst einen neuen.
        for value in headers.get_all('Set-Cookie') or []:
            pair = value.split(';', 1)[0].strip()
            name, _, content = pair.partition('=')
            if name and content.strip('"'):
                self._cookie = pair

    # -- Transport -----------------------------------------------------------

    def _get(self, path, params=None):
        if params:
            path = '{}?{}'.format(path, urlencode(params))
        cookie = self._cookie
        status, headers, body = self._send('GET', path)
        if status == 401:
            self._login(cookie)
            status, headers, body = self._send('GET', path)
        if status == 200:
            return headers, body
        if status in (401, 403):
            raise FrigateError(FrigateError.AUTH, 'HTTP {}'.format(status))
        if status == 404:
            raise FrigateError(FrigateError.NOT_FOUND, path.split('?')[0])
        if wants_https(status, body):
            raise FrigateError(FrigateError.NEEDS_HTTPS)
        raise FrigateError(FrigateError.BAD_ANSWER, 'HTTP {}'.format(status))

    def _change(self, method, path, payload=None):
        """Ändert etwas in Frigate. Ohne die CSRF-Kopfzeile lehnt es das ab."""
        headers, body = {'X-CSRF-TOKEN': '1'}, None
        if payload is not None:
            headers['Content-Type'] = 'application/json'
            body = json.dumps(payload).encode('utf-8')
        cookie = self._cookie
        status, _, answer = self._send(method, path, body, headers)
        if status == 401:
            self._login(cookie)
            status, _, answer = self._send(method, path, body, headers)
        reason = {401: FrigateError.AUTH, 403: FrigateError.FORBIDDEN,
                  404: FrigateError.NOT_FOUND}.get(status, FrigateError.BAD_ANSWER)
        if not 200 <= status < 300:
            raise FrigateError(reason, 'HTTP {} {}'.format(status, answer[:200]))
        if b'"success":false' in answer.replace(b' ', b''):
            raise FrigateError(FrigateError.BAD_ANSWER, str(answer[:200]))

    def _send(self, method, path, body=None, extra_headers=None):
        headers = {
            'User-Agent': USER_AGENT,
            'Accept': '*/*',
            # Frigates Webserver puffert API-Antworten 5 Sekunden lang. Ohne
            # diese Zeile käme jede Einblendung entsprechend verspätet.
            'X-Cache-Bypass': '1',
        }
        if self._cookie:
            headers['Cookie'] = self._cookie
        headers.update(extra_headers or {})
        for attempt in (0, 1):
            connection = getattr(self._local, 'connection', None)
            reused = connection is not None
            try:
                if not reused:
                    connection = self._connect()
                    self._local.connection = connection
                connection.request(method, self._prefix + path, body, headers)
                response = connection.getresponse()
                data = response.read(MAX_BODY + 1)
                if len(data) > MAX_BODY:
                    raise FrigateError(FrigateError.BAD_ANSWER, 'too large')
                if response.will_close:
                    self.close()
                self._remember_cookie(response.headers)
                return response.status, response.headers, data
            except FrigateError:
                self.close()
                raise
            except ssl.SSLCertVerificationError as error:
                self.close()
                raise FrigateError(FrigateError.CERTIFICATE, str(error))
            except ssl.SSLError as error:
                self.close()
                if reused and attempt == 0:
                    continue
                if self.speaks_plain_http():
                    raise FrigateError(FrigateError.NEEDS_HTTP, str(error))
                raise FrigateError(FrigateError.UNREACHABLE, str(error))
            except socket.timeout as error:
                self.close()
                raise FrigateError(FrigateError.UNREACHABLE, 'timeout: {}'.format(error))
            except (OSError, http.client.HTTPException) as error:
                self.close()
                # Eine offen gehaltene Verbindung darf der Server jederzeit
                # schließen. Dann genau einmal frisch versuchen.
                if reused and attempt == 0:
                    continue
                if isinstance(error, ConnectionResetError) and self.speaks_plain_http():
                    raise FrigateError(FrigateError.NEEDS_HTTP, str(error))
                raise FrigateError(FrigateError.UNREACHABLE, str(error))

    def speaks_plain_http(self):
        """Antwortet hinter einer https-Adresse in Wahrheit ein http-Server?

        Der Fehlertext der TLS-Bibliothek taugt dafür nicht, er ist je nach
        Gerät verschieden. Die Probe enthält keine Zugangsdaten.
        """
        if not self._https:
            return False
        probe = http.client.HTTPConnection(self._host, self._port, timeout=2)
        try:
            probe.request('GET', self._prefix + '/api/version',
                          headers={'User-Agent': USER_AGENT})
            response = probe.getresponse()
            # So antwortet ein echter https-Port auf eine http-Anfrage
            return not wants_https(response.status, response.read(4096))
        except (OSError, http.client.HTTPException):
            return False
        finally:
            probe.close()

    def _connect(self):
        if self._https:
            return http.client.HTTPSConnection(
                self._host, self._port, timeout=self._timeout, context=self._tls)
        return http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)

    @staticmethod
    def _json(body):
        try:
            return json.loads(body.decode('utf-8'))
        except ValueError:
            raise FrigateError(FrigateError.BAD_ANSWER, 'json')


def _server_time(headers):
    try:
        return parsedate_to_datetime(headers['Date']).timestamp()
    except (TypeError, ValueError, KeyError, IndexError):
        return None


# -- Auswertung der Konfiguration -------------------------------------------

def camera_names(config):
    """{technischer Name: Anzeigename} in der Reihenfolge der Frigate-Oberfläche."""
    cameras = []
    for name, camera in (config.get('cameras') or {}).items():
        camera = camera or {}
        if camera.get('enabled') is False:
            continue
        order = (camera.get('ui') or {}).get('order') or 0
        cameras.append((order, name, camera.get('friendly_name') or pretty(name)))
    return {name: title for _, name, title in sorted(cameras)}


def object_labels(config):
    """Alle Objektarten und Geräusche, die Frigate laut Konfiguration verfolgt."""
    labels = set()
    for camera in (config.get('cameras') or {}).values():
        camera = camera or {}
        labels.update((camera.get('objects') or {}).get('track') or [])
        audio = camera.get('audio') or {}
        if audio.get('enabled'):
            labels.update(audio.get('listen') or [])
    return sorted(labels)


def zone_names(config):
    zones = {}
    for camera in (config.get('cameras') or {}).values():
        for name, zone in ((camera or {}).get('zones') or {}).items():
            zones[name] = (zone or {}).get('friendly_name') or pretty(name)
    return dict(sorted(zones.items(), key=lambda item: item[1].lower()))


def birdseye_shared(config):
    """Ob Frigate seine Gesamtansicht „Birdseye“ nach außen gibt."""
    birdseye = config.get('birdseye') or {}
    return birdseye.get('enabled') is not False and birdseye.get('restream') is True


def live_stream(config, camera):
    """Name des Livestreams in go2rtc oder '', wenn keiner eingerichtet ist."""
    details = (config.get('cameras') or {}).get(camera) or {}
    live = details.get('live') or {}
    known = (config.get('go2rtc') or {}).get('streams') or {}
    wanted = list((live.get('streams') or {}).values())     # ab Frigate 0.16
    wanted += [live.get('stream_name'), camera]             # davor
    for name in wanted:
        if name and name in known:
            return name
    return ''


def abilities(config):
    """Was in Frigate eingerichtet ist und sich im Addon anbieten lässt."""
    names = camera_names(config)
    cameras = config.get('cameras') or {}
    return {'recording': [name for name in names if (
                (cameras[name] or {}).get('record') or {}).get('enabled')],
            'search': (config.get('semantic_search') or {}).get('enabled') is True}


def pretty(name):
    text = name.replace('_', ' ').replace('-', ' ').strip()
    return text[:1].upper() + text[1:]
