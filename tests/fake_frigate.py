"""Nachgebautes Frigate für Tests, nur mit der Standardbibliothek.

Verhält sich in den Punkten wie das Original, auf die es dem Addon ankommt:
Anmeldung über /api/login mit Cookie, 5-Sekunden-Puffer des Webservers,
Zeitstempel als Kommazahl, end_time = null bei laufenden Ereignissen.
"""
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

# graues JPEG mit 64 x 36 Pixeln
PLAIN_JPEG = base64.b64decode(
    '/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkz'
    'ODdASFxOQERXRTc4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/wAALCAAkAEABAREA/8QAHwAAAQUBAQEB'
    'AQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1Fh'
    'ByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZ'
    'WmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXG'
    'x8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/9oACAEBAAA/AKFFFFFFFFFFFFFFFFFF'
    'FFFFFFFFFFFFFFFFFFFFFf/Z')


class FakeFrigate:
    def __init__(self, port=0, credentials=None, cookie_name='frigate_token',
                 has_review=True, tls=None, picture=None, old_style=False):
        self.reviews = []
        self.requests = []
        self.credentials = credentials
        self.cookie_name = cookie_name
        self.has_review = has_review
        self.old_style = old_style
        self.picture = picture or (lambda camera, height, boxes: PLAIN_JPEG)
        self.sessions = set()
        self.logins = 0
        self.close_after_each = False
        self._cache = {}
        self.config = {
            'cameras': {
                'einfahrt': {'enabled': True, 'friendly_name': 'Einfahrt',
                             'objects': {'track': ['person', 'car']},
                             'zones': {'vor_dem_haus': {}}, 'ui': {'order': 1}},
                'haustuer': {'enabled': True, 'friendly_name': 'Haustür',
                             'objects': {'track': ['person', 'package']},
                             'audio': {'enabled': True, 'listen': ['bark']},
                             'zones': {}, 'ui': {'order': 0}},
                'garten_hinten': {'enabled': True, 'objects': {'track': ['dog']},
                                  'zones': {}, 'ui': {'order': 2}},
                'alt': {'enabled': False},
            }
        }
        owner = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *arguments):
                pass

            def do_GET(self):
                owner.handle(self)

            def do_POST(self):
                owner.handle(self)

        self.server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
        self.server.daemon_threads = True
        if tls:
            self.server.socket = tls.wrap_socket(self.server.socket, server_side=True)
        self.port = self.server.server_address[1]
        self.url = '{}://127.0.0.1:{}'.format('https' if tls else 'http', self.port)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()

    # -- Ereignisse ----------------------------------------------------------

    def start_event(self, identifier, camera, severity='alert', objects=('person',),
                    zones=(), names=(), audio=(), start=None):
        self.reviews.insert(0, {
            'id': identifier, 'camera': camera, 'severity': severity,
            'start_time': start or time.time(), 'end_time': None,
            'has_been_reviewed': False, 'thumb_path': '/x.webp',
            'data': {'objects': list(objects), 'zones': list(zones),
                     'sub_labels': list(names), 'audio': list(audio),
                     'detections': []}})

    def change_event(self, identifier, **changes):
        for review in self.reviews:
            if review['id'] == identifier:
                review.update(changes)

    def end_event(self, identifier, when=None):
        self.change_event(identifier, end_time=when or time.time())

    def forget(self):
        del self.reviews[:]

    # -- HTTP ----------------------------------------------------------------

    def handle(self, request):
        length = int(request.headers.get('Content-Length') or 0)
        body = request.rfile.read(length) if length else b''
        parts = urlsplit(request.path)
        query = {key: value[-1] for key, value in parse_qs(parts.query).items()}
        self.requests.append((request.command, parts.path, query, dict(request.headers)))

        if parts.path == '/_control' and request.command == 'POST':
            command = json.loads(body)
            getattr(self, command.pop('do'))(**command)
            return self.answer(request, 200, b'ok')
        if parts.path == '/api/login':
            return self.login(request, body)
        if self.credentials and not self.allowed(request):
            return self.answer(request, 401, b'{"message": "unauthorized"}')
        if parts.path == '/api/version':
            return self.answer(request, 200, b'0.18.4-fake', 'text/plain')
        if parts.path == '/api/config':
            return self.answer(request, 200, json.dumps(self.config).encode())
        if parts.path == '/api/review' and self.has_review:
            key = request.path
            cached = self._cache.get(key)
            if (cached and time.time() - cached[0] < 5
                    and not request.headers.get('X-Cache-Bypass')):
                return self.answer(request, 200, cached[1])
            data = json.dumps(self.select(query)).encode()
            self._cache[key] = (time.time(), data)
            return self.answer(request, 200, data)
        pieces = parts.path.split('/')
        if len(pieces) == 4 and pieces[3] == 'latest.jpg':
            camera = unquote(pieces[2])
            if camera in self.config['cameras']:
                height = int(query.get('h' if self.old_style else 'height', 720))
                return self.answer(request, 200, self.picture(
                    camera, height, query.get('bbox') == '1'), 'image/jpeg')
        return self.answer(request, 404, b'{"message": "not found"}')

    def select(self, query):
        found = self.reviews
        if query.get('cameras', 'all') != 'all':
            found = [r for r in found if r['camera'] in query['cameras'].split(',')]
        if query.get('severity'):
            found = [r for r in found if r['severity'] == query['severity']]
        return found[:int(query.get('limit', 1000))]

    def login(self, request, body):
        self.logins += 1
        data = json.loads(body)
        if self.credentials != (data.get('user'), data.get('password')):
            return self.answer(request, 401, b'{"message": "Login failed"}')
        token = 'token-{}'.format(self.logins)
        self.sessions.add(token)
        return self.answer(request, 200, b'', cookie='{}={}; HttpOnly; Secure; Path=/'.format(
            self.cookie_name, token))

    def allowed(self, request):
        for pair in (request.headers.get('Cookie') or '').split(';'):
            name, _, value = pair.strip().partition('=')
            if name == self.cookie_name and value in self.sessions:
                return True
        return False

    def answer(self, request, status, body, kind='application/json', cookie=None):
        request.send_response(status)
        request.send_header('Content-Type', kind)
        request.send_header('Content-Length', str(len(body)))
        if cookie:
            request.send_header('Set-Cookie', cookie)
        if self.close_after_each:
            # Verbindung ohne Ankündigung schließen, wie es Webserver nach
            # einer Leerlaufzeit tun
            request.close_connection = True
        request.end_headers()
        request.wfile.write(body)
