# -*- coding: utf-8 -*-
"""Adresse und Prüfung der Livestreams, die Frigate über go2rtc anbietet."""
import base64
import socket
from urllib.parse import quote, urlsplit

RTSP_PORT = 8554
CHECK_TIMEOUT = 8


class StreamError(Exception):
    OFFLINE, AUTH, MISSING = 'offline', 'auth', 'missing'

    def __init__(self, reason, detail=''):
        super().__init__('{} {}'.format(reason, detail).strip())
        self.reason = reason


def stream_address(frigate_url, own_address):
    """(Rechner, Port) des Livestreams. Ohne eigene Angabe wie bei Frigate."""
    parts = urlsplit('//' + own_address.split('://')[-1].strip().rstrip('/'))
    try:
        port = parts.port or RTSP_PORT
    except ValueError:
        port = RTSP_PORT
    return parts.hostname or urlsplit(frigate_url).hostname or '', port


def stream_url(host, port, name, username='', password=''):
    login = ''
    if username:
        login = '{}:{}@'.format(quote(username, safe=''), quote(password, safe=''))
    if ':' in host:
        host = '[{}]'.format(host)
    return 'rtsp://{}{}:{}/{}'.format(login, host, port, quote(name, safe=''))


def check_stream(host, port, name, username='', password='', timeout=CHECK_TIMEOUT):
    """Fragt den Stream an, ohne ihn abzuspielen. Wirft StreamError."""
    request = ['DESCRIBE {} RTSP/1.0'.format(stream_url(host, port, name)),
               'CSeq: 1', 'Accept: application/sdp', 'User-Agent: Kodi']
    if username:
        login = '{}:{}'.format(username, password).encode('utf-8')
        request.append('Authorization: Basic ' + base64.b64encode(login).decode('ascii'))
    try:
        with socket.create_connection((host, port), min(4, timeout)) as connection:
            connection.settimeout(timeout)
            connection.sendall(('\r\n'.join(request) + '\r\n\r\n').encode('utf-8'))
            answer = connection.recv(4096).decode('latin-1')
    except (OSError, UnicodeError) as error:
        raise StreamError(StreamError.OFFLINE, str(error))
    status = answer.split(' ')[1] if answer.startswith('RTSP/') else ''
    if status == '200':
        return
    if status == '401':
        raise StreamError(StreamError.AUTH)
    if status:
        raise StreamError(StreamError.MISSING, status)
    raise StreamError(StreamError.OFFLINE, 'closed')
