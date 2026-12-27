# -*- coding: utf-8 -*-
"""Kleiner Home-Assistant-Client, nur mit der Python-Standardbibliothek.

Benutzte Endpunkte:
  /api/config, /api/states         Verbindungstest und Szenenliste
  /api/services/scene/turn_on      Szene aktivieren
  /auth/login_flow, /auth/token    Anmeldung mit Benutzername und Passwort
  /api/websocket                   Zugangstoken anlegen, das geht nur hier
"""
import http.client
import json
import socket
import ssl
import time
from email.utils import parsedate_to_datetime
from urllib.parse import quote, urlencode, urlsplit

from .websocket import WebSocket

DEFAULT_PORT = 8123
MAX_BODY = 32 * 1024 * 1024
TOKEN_DAYS = 3650
USER_AGENT = 'Kodi-Home-Assistant-Scenes'


class HomeAssistantError(Exception):
    """Fehler mit maschinenlesbarem Grund, damit die Oberfläche übersetzen kann."""

    UNREACHABLE = 'unreachable'
    AUTH = 'auth'
    LOGIN = 'login'
    BLOCKED = 'blocked'
    CERTIFICATE = 'certificate'
    BAD_ANSWER = 'bad_answer'
    NOT_FOUND = 'not_found'

    def __init__(self, reason, detail=''):
        super().__init__('{}: {}'.format(reason, detail) if detail else reason)
        self.reason = reason


def normalize_url(raw):
    """Macht aus '192.168.1.10' die Adresse 'http://192.168.1.10:8123'.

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
    # Home Assistant läuft immer im Wurzelverzeichnis. Ein Pfad stammt aus der
    # Adresszeile des Browsers, etwa /lovelace/0.
    return '{}://{}'.format(parts.scheme, parts.netloc)


class HomeAssistant:
    def __init__(self, url, token='', verify_tls=True, timeout=6):
        parts = urlsplit(url)
        self._url = url
        self._netloc = parts.netloc
        self._host = parts.hostname
        self._https = parts.scheme == 'https'
        self._port = parts.port or (443 if self._https else 80)
        self._token = token
        self._timeout = timeout
        self._connection = None
        self._tls = None
        if self._https:
            self._tls = ssl.create_default_context()
            if not verify_tls:
                self._tls.check_hostname = False
                self._tls.verify_mode = ssl.CERT_NONE

    # -- Szenen --------------------------------------------------------------

    def version(self):
        config = self._call('GET', '/api/config')[1]
        if not isinstance(config, dict) or 'version' not in config:
            raise HomeAssistantError(HomeAssistantError.BAD_ANSWER, 'config')
        return config['version']

    def scenes(self):
        """[(Kennung, Anzeigename)], alphabetisch nach Namen."""
        states = self._call('GET', '/api/states')[1]
        if not isinstance(states, list):
            raise HomeAssistantError(HomeAssistantError.BAD_ANSWER, 'states')
        found = [(state['entity_id'], scene_name(state)) for state in states
                 if state.get('entity_id', '').startswith('scene.')]
        return sorted(found, key=lambda scene: scene[1].lower())

    def scene(self, entity_id):
        """Rückgabe: (Zustand der Szene, Uhrzeit des Servers)."""
        headers, state = self._call('GET', '/api/states/' + quote(entity_id, safe=''))
        if not isinstance(state, dict):
            raise HomeAssistantError(HomeAssistantError.BAD_ANSWER, 'state')
        return state, _server_time(headers)

    def activate(self, entity_id, transition=0):
        """transition: Übergang in Sekunden, 0 überlässt ihn der Szene.

        Home Assistant nimmt bis 6553 Sekunden an. Vorher scene() aufrufen: Eine unbekannte Szene meldet Home Assistant
        hier nicht, es passiert dann nur nichts."""
        data = {'entity_id': entity_id}
        if transition:
            data['transition'] = transition
        self._call('POST', '/api/services/scene/turn_on', data, may_take_long=True)

    # -- Anmeldung -----------------------------------------------------------

    def create_token(self, username, password, name, ask_code):
        """Meldet sich an und legt einen dauerhaften Zugangstoken an.

        ask_code() liefert den Code der Zwei-Faktor-Anmeldung oder ''. Das
        Passwort wird nur hier gebraucht und nirgends gespeichert.
        """
        client_id = self._url + '/'
        code = self._authorize(client_id, username, password, ask_code)
        if not code:
            return ''
        session = self._call('POST', '/auth/token', form={
            'grant_type': 'authorization_code', 'code': code, 'client_id': client_id})[1]
        try:
            access, refresh = session['access_token'], session['refresh_token']
        except (KeyError, TypeError):
            raise HomeAssistantError(HomeAssistantError.BAD_ANSWER, 'token')
        try:
            return self._long_lived_token(access, name)
        finally:
            # Die Sitzung hat ausgedient, der neue Token gilt unabhängig davon
            try:
                self._call('POST', '/auth/revoke', form={'token': refresh})
            except HomeAssistantError:
                pass

    def _authorize(self, client_id, username, password, ask_code):
        flow = self._call('POST', '/auth/login_flow', {
            'client_id': client_id, 'redirect_uri': client_id,
            'handler': ['homeassistant', None]})[1]
        answer = {'username': username, 'password': password}
        while True:
            if not isinstance(flow, dict) or 'flow_id' not in flow and 'result' not in flow:
                raise HomeAssistantError(HomeAssistantError.BAD_ANSWER, 'login flow')
            if flow.get('type') == 'create_entry':
                return flow['result']
            if flow.get('type') == 'abort':
                raise HomeAssistantError(HomeAssistantError.LOGIN, flow.get('reason', ''))
            step = flow.get('step_id')
            if flow.get('errors') and step != 'mfa':
                raise HomeAssistantError(HomeAssistantError.LOGIN)
            if step == 'mfa':
                code = ask_code()
                if not code:
                    return ''
                answer = {'code': code}
            elif step == 'select_mfa_module':
                options = flow['data_schema'][0]['options']
                answer = {'multi_factor_auth_module': options[0][0]}
            answer['client_id'] = client_id
            flow = self._call('POST', '/auth/login_flow/' + flow['flow_id'], answer)[1]

    def _long_lived_token(self, access, name):
        try:
            connection = socket.create_connection((self._host, self._port), self._timeout)
            if self._https:
                connection = self._tls.wrap_socket(connection, server_hostname=self._host)
            channel = WebSocket(connection, self._netloc, '/api/websocket',
                                {'User-Agent': USER_AGENT})
            try:
                self._expect(channel, 'auth_required')
                channel.send_text(json.dumps({'type': 'auth', 'access_token': access}))
                self._expect(channel, 'auth_ok')
                channel.send_text(json.dumps({
                    'id': 1, 'type': 'auth/long_lived_access_token',
                    'client_name': name, 'lifespan': TOKEN_DAYS}))
                token = self._expect(channel, 'result').get('result')
            finally:
                channel.close()
        except OSError as error:
            raise HomeAssistantError(HomeAssistantError.UNREACHABLE, str(error))
        if not isinstance(token, str):
            raise HomeAssistantError(HomeAssistantError.BAD_ANSWER, 'long-lived token')
        return token

    def _expect(self, channel, kind):
        message = channel.receive(self._timeout)
        answer = _json(message) if message else None
        if not isinstance(answer, dict) or answer.get('type') != kind:
            raise HomeAssistantError(HomeAssistantError.BAD_ANSWER, 'websocket ' + kind)
        return answer

    # -- Transport -----------------------------------------------------------

    def close(self):
        if self._connection is not None:
            self._connection.close()
            self._connection = None

    def _call(self, method, path, data=None, form=None, may_take_long=False):
        """Rückgabe: (Kopfzeilen, ausgewertete Antwort)."""
        headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json'}
        if self._token and path.startswith('/api/'):
            headers['Authorization'] = 'Bearer ' + self._token
        body = None
        if form is not None:
            body = urlencode(form).encode('ascii')
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
        elif data is not None:
            body = json.dumps(data).encode('utf-8')
            headers['Content-Type'] = 'application/json'
        sent = False
        try:
            if self._connection is None:
                self._connection = self._connect()
            self._connection.request(method, path, body, headers)
            sent = True
            response = self._connection.getresponse()
            answer = response.read(MAX_BODY)
            if response.will_close:
                self.close()
        except ssl.SSLCertVerificationError as error:
            self.close()
            raise HomeAssistantError(HomeAssistantError.CERTIFICATE, str(error))
        except socket.timeout as error:
            self.close()
            if sent and may_take_long:
                # Home Assistant antwortet erst, wenn alle Lampen fertig sind.
                # Angekommen ist der Befehl, mehr ist hier nicht zu erfahren.
                return {}, None
            raise HomeAssistantError(HomeAssistantError.UNREACHABLE, 'timeout: {}'.format(error))
        except (OSError, http.client.HTTPException) as error:
            self.close()
            raise HomeAssistantError(HomeAssistantError.UNREACHABLE, str(error))
        self._check(response.status, path)
        return response.headers, _json(answer) if answer else None

    @staticmethod
    def _check(status, path):
        if status in (200, 201):
            return
        detail = 'HTTP {} {}'.format(status, path.split('/api/states/')[0])
        reasons = {401: HomeAssistantError.AUTH, 403: HomeAssistantError.BLOCKED,
                   404: HomeAssistantError.NOT_FOUND}
        raise HomeAssistantError(reasons.get(status, HomeAssistantError.BAD_ANSWER), detail)

    def _connect(self):
        if self._https:
            return http.client.HTTPSConnection(
                self._host, self._port, timeout=self._timeout, context=self._tls)
        return http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)


def scene_name(state):
    name = (state.get('attributes') or {}).get('friendly_name')
    if name:
        return name
    text = state.get('entity_id', '').partition('.')[2].replace('_', ' ')
    return text[:1].upper() + text[1:]


def _json(body):
    try:
        return json.loads(body.decode('utf-8'))
    except ValueError:
        raise HomeAssistantError(HomeAssistantError.BAD_ANSWER, 'json')


def _server_time(headers):
    try:
        return parsedate_to_datetime(headers['Date']).timestamp()
    except (TypeError, ValueError, KeyError, IndexError):
        return time.time()
