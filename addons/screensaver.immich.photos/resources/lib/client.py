# -*- coding: utf-8 -*-
"""Kleiner Immich-Client, nur mit der Python-Standardbibliothek.

Benutzte Endpunkte:
  /api/server/version              Version, ohne Anmeldung
  /api/auth/login, /api/api-keys   Anmeldung, legt einen Schlüssel mit Leserechten an
  /api/albums, /api/albums/{id}    Alben, bis Immich 2 samt Fotos
  /api/search/metadata             Fotos eines Albums ab Immich 3
  /api/assets/{id}/thumbnail       verkleinertes Foto
"""
import http.client
import json
import socket
import ssl
from collections import namedtuple
from urllib.parse import quote, urlsplit

DEFAULT_PORT = 2283
OLDEST_VERSION = 2
MAX_BODY = 128 * 1024 * 1024
PAGE_SIZE = 1000
MAX_PAGES = 100
USER_AGENT = 'Kodi-Immich-Photo-Frame'
# Mehr braucht das Addon nicht: Alben und Fotos lesen, ändern darf der Schlüssel nichts
PERMISSIONS = ['album.read', 'asset.read', 'asset.view']

Album = namedtuple('Album', 'id name count')
# taken: Aufnahmezeit vor Ort als 'JJJJ-MM-TT…', thumbhash: winzige Vorschau
Photo = namedtuple('Photo', 'id taken city country thumbhash')


class ImmichError(Exception):
    """Fehler mit maschinenlesbarem Grund, damit die Oberfläche übersetzen kann."""

    UNREACHABLE = 'unreachable'
    CERTIFICATE = 'certificate'
    AUTH = 'auth'
    LOGIN = 'login'
    PERMISSION = 'permission'
    NOT_FOUND = 'not_found'
    TOO_OLD = 'too_old'
    BAD_ANSWER = 'bad_answer'

    def __init__(self, reason, detail=''):
        super().__init__('{}: {}'.format(reason, detail) if detail else reason)
        self.reason = reason


def normalize_url(raw):
    """Macht aus '192.168.1.10' die Adresse 'http://192.168.1.10:2283'.

    Eine Adresse mit http:// oder https:// bleibt, wie sie ist.
    """
    raw = (raw or '').strip().rstrip('/')
    if not raw:
        return ''
    if '://' not in raw:
        parts = urlsplit('//' + raw)
        netloc = parts.netloc
        if parts.port is None:
            netloc = '{}:{}'.format(netloc, DEFAULT_PORT)
        raw = 'http://{}'.format(netloc)
    parts = urlsplit(raw)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError(raw)
    parts.port  # löst ValueError aus, wenn der Port keine Zahl ist
    # Immich läuft immer im Wurzelverzeichnis. Ein Pfad stammt aus der
    # Adresszeile des Browsers, etwa /albums.
    return '{}://{}'.format(parts.scheme, parts.netloc)


class Immich:
    def __init__(self, url, key='', verify_tls=True, timeout=10):
        parts = urlsplit(url)
        self._host = parts.hostname
        self._https = parts.scheme == 'https'
        self._port = parts.port or (443 if self._https else 80)
        self._key = key
        self._timeout = timeout
        self._version = None
        self._connection = None
        self._aborted = False
        self._tls = None
        if self._https:
            self._tls = ssl.create_default_context()
            if not verify_tls:
                self._tls.check_hostname = False
                self._tls.verify_mode = ssl.CERT_NONE

    # -- Lesen ---------------------------------------------------------------

    def version(self):
        """(Haupt-, Neben-, Fehlerversion). Zu alte Server lösen TOO_OLD aus."""
        if self._version is None:
            answer = self._call('GET', '/api/server/version')
            try:
                version = tuple(int(answer[part]) for part in ('major', 'minor', 'patch'))
            except (KeyError, TypeError, ValueError):
                raise ImmichError(ImmichError.BAD_ANSWER, 'version')
            if version[0] < OLDEST_VERSION:
                raise ImmichError(ImmichError.TOO_OLD, '{}.{}.{}'.format(*version))
            self._version = version
        return self._version

    def albums(self):
        """Eigene und mit dem Benutzer geteilte Alben, alphabetisch."""
        if self.version()[0] >= 3:
            answers = [self._call('GET', '/api/albums')]
        else:
            # Immich 2 liefert ohne Zusatz nur die eigenen
            answers = [self._call('GET', '/api/albums'),
                       self._call('GET', '/api/albums?shared=true')]
        found = {}
        try:
            for album in (album for answer in answers for album in answer):
                found[album['id']] = Album(album['id'], album.get('albumName') or '–',
                                           int(album.get('assetCount') or 0))
        except (AttributeError, KeyError, TypeError, ValueError):
            raise ImmichError(ImmichError.BAD_ANSWER, 'albums')
        return sorted(found.values(), key=lambda album: album.name.lower())

    def photos(self, album_id):
        """Alle Fotos eines Albums, ohne Videos und ohne Papierkorb."""
        if self.version()[0] >= 3:
            assets = self._search(album_id)
        else:
            # Die Suche fände in Immich 2 keine Fotos anderer Benutzer in einem
            # geteilten Album, die Albumansicht schon.
            album = self._call('GET', '/api/albums/' + quote(album_id, safe=''))
            assets = album.get('assets') if isinstance(album, dict) else None
        try:
            return [_photo(asset) for asset in assets
                    if asset.get('type') == 'IMAGE' and not asset.get('isTrashed')]
        except (AttributeError, KeyError, TypeError):
            raise ImmichError(ImmichError.BAD_ANSWER, 'photos')

    def _search(self, album_id):
        assets, page = [], 1
        for _ in range(MAX_PAGES):
            answer = self._call('POST', '/api/search/metadata', {
                'albumIds': [album_id], 'type': 'IMAGE', 'withExif': True,
                'size': PAGE_SIZE, 'page': page})
            try:
                assets += answer['assets']['items']
                following = answer['assets'].get('nextPage')
                if not following:
                    break
                page = int(following)
            except (AttributeError, KeyError, TypeError, ValueError):
                raise ImmichError(ImmichError.BAD_ANSWER, 'search')
        return assets

    def picture(self, photo_id):
        """Das Foto als JPEG oder WebP, die kurze Seite hat ab Werk 1440 Punkte."""
        data = self._request(
            'GET', '/api/assets/{}/thumbnail?size=preview'.format(quote(photo_id, safe='')))
        if not data:
            raise ImmichError(ImmichError.BAD_ANSWER, 'empty picture')
        return data

    # -- Anmeldung -----------------------------------------------------------

    def create_key(self, email, password, name):
        """Meldet sich an und legt einen Schlüssel an, der nur lesen darf.

        Das Passwort wird nur hier gebraucht und nirgends gespeichert.
        """
        self.version()
        try:
            session = self._call('POST', '/api/auth/login',
                                 {'email': email, 'password': password})
        except ImmichError as error:
            # 400: Das ist keine E-Mail-Adresse
            if error.reason in (ImmichError.AUTH, ImmichError.NOT_FOUND):
                raise ImmichError(ImmichError.LOGIN, str(error))
            raise
        token = session.get('accessToken') if isinstance(session, dict) else None
        if not token:
            raise ImmichError(ImmichError.BAD_ANSWER, 'login')
        try:
            answer = self._call('POST', '/api/api-keys',
                                {'name': name, 'permissions': PERMISSIONS}, token)
            secret = answer.get('secret') if isinstance(answer, dict) else None
        finally:
            # Die Sitzung hat ausgedient, der Schlüssel gilt unabhängig davon
            try:
                self._call('POST', '/api/auth/logout', {}, token)
            except ImmichError:
                pass
        if not secret:
            raise ImmichError(ImmichError.BAD_ANSWER, 'api key')
        return secret

    # -- Transport -----------------------------------------------------------

    def abort(self):
        """Bricht eine laufende Übertragung ab, auch aus einem anderen Thread."""
        self._aborted = True
        connection = self._connection
        channel = connection.sock if connection is not None else None
        if channel is not None:
            try:
                channel.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def _call(self, method, path, data=None, token=''):
        answer = self._request(method, path, data, token)
        try:
            return json.loads(answer.decode('utf-8')) if answer else None
        except ValueError:
            raise ImmichError(ImmichError.BAD_ANSWER, 'json')

    def _request(self, method, path, data=None, token=''):
        headers = {'User-Agent': USER_AGENT, 'Connection': 'close'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        elif self._key:
            headers['x-api-key'] = self._key
        body = None
        if data is not None:
            body = json.dumps(data).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        # Zwischen zwei Fotos liegen viele Sekunden, eine offene Verbindung
        # hätte Immich bis dahin geschlossen. Deshalb jedes Mal eine neue.
        connection = self._connect()
        self._connection = connection
        try:
            if self._aborted:
                raise ImmichError(ImmichError.UNREACHABLE, 'aborted')
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            answer = response.read(MAX_BODY)
            status = response.status
        except ssl.SSLCertVerificationError as error:
            raise ImmichError(ImmichError.CERTIFICATE, str(error))
        except (OSError, ValueError, http.client.HTTPException) as error:
            # ValueError: Der Schlüssel enthält Zeichen, die es in Kopfzeilen nicht gibt
            reason = (ImmichError.AUTH if isinstance(error, ValueError)
                      else ImmichError.UNREACHABLE)
            raise ImmichError(reason, type(error).__name__ if reason == ImmichError.AUTH
                              else str(error))
        finally:
            self._connection = None
            connection.close()
        self._check(status, path)
        return answer

    @staticmethod
    def _check(status, path):
        if status in (200, 201, 204):
            return
        # Immich meldet Unbekanntes und Fremdes mit 400
        reasons = {401: ImmichError.AUTH, 403: ImmichError.PERMISSION,
                   400: ImmichError.NOT_FOUND, 404: ImmichError.NOT_FOUND}
        raise ImmichError(reasons.get(status, ImmichError.BAD_ANSWER),
                          'HTTP {} {}'.format(status, path))

    def _connect(self):
        if self._https:
            return http.client.HTTPSConnection(
                self._host, self._port, timeout=self._timeout, context=self._tls)
        return http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)


def picture_suffix(data):
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return '.webp'
    if data[:4] == b'\x89PNG':
        return '.png'
    return '.jpg'


def _photo(asset):
    exif = asset.get('exifInfo') or {}
    return Photo(asset['id'], asset.get('localDateTime') or '', exif.get('city') or '',
                 exif.get('country') or '', asset.get('thumbhash') or '')
