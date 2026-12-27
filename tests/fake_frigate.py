"""Nachgebautes Frigate für Tests, nur mit der Standardbibliothek.

Verhält sich in den Punkten wie das Original, auf die es dem Addon ankommt:
Anmeldung über /api/login mit Cookie, 5-Sekunden-Puffer des Webservers,
Zeitstempel als Kommazahl, end_time = null bei laufenden Ereignissen,
Sofortmeldungen über /ws mit doppelt verpacktem JSON.
"""
import base64
import hashlib
import json
import struct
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


PLAIN_WEBP = b'RIFF\x1a\0\0\0WEBPVP8L' + bytes(14)
PLAIN_GIF = b'GIF89a' + bytes(200)
PLAIN_CLIP = b'\0\0\0\x18ftypiso5' + bytes(700000)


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
        self.events = {}
        self.push_enabled = True
        self.sockets = []
        # drehbare Kamera und alle Steuerbefehle als (Zeit, Kamera, Befehl)
        self.ptz = {'einfahrt': {
            'name': 'einfahrt', 'features': ['pt', 'zoom', 'pt-r'],
            'presets': ['tor', 'haus_eingang'], 'profiles': []}}
        self.ptz_log = []
        self.ptz_delays = []
        # Standbild, Vorschau und Aufnahme: (Kamera, Beginn, Ende) -> Daten
        # oder None, wenn es keine Aufnahme gibt
        self.thumb = lambda name: PLAIN_WEBP
        self.preview = lambda camera, start, end: PLAIN_GIF
        self.clip = lambda camera, start, end: PLAIN_CLIP
        self.no_clip = 400          # 0 steht für „200 mit leerem Inhalt“ (bis 0.16)
        self.clip_pace = 0          # Pause zwischen den Stücken in Sekunden
        self.logins = 0
        self.close_after_each = False
        self._cache = {}
        self.config = {
            'cameras': {
                'einfahrt': {'enabled': True, 'friendly_name': 'Einfahrt',
                             'objects': {'track': ['person', 'car']},
                             'zones': {'vor_dem_haus': {}}, 'ui': {'order': 1},
                             'live': {'streams': {'HD': 'einfahrt_hd'}}},
                'haustuer': {'enabled': True, 'friendly_name': 'Haustür',
                             'objects': {'track': ['person', 'package']},
                             'audio': {'enabled': True, 'listen': ['bark']},
                             'zones': {}, 'ui': {'order': 0}},
                'garten_hinten': {'enabled': True, 'objects': {'track': ['dog']},
                                  'zones': {}, 'ui': {'order': 2}},
                'alt': {'enabled': False},
            },
            'birdseye': {'enabled': True, 'restream': False},
            'go2rtc': {'streams': {'einfahrt_hd': ['rtsp://x'], 'haustuer': ['rtsp://y']}},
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
        begun = start or time.time()
        self.events[identifier + '-objekt'] = {
            'id': identifier + '-objekt', 'camera': camera,
            'start_time': begun, 'end_time': None}
        self.reviews.insert(0, {
            'id': identifier, 'camera': camera, 'severity': severity,
            'start_time': begun, 'end_time': None,
            'has_been_reviewed': False, 'thumb_path': '/x.webp',
            'data': {'objects': list(objects), 'zones': list(zones),
                     'sub_labels': list(names), 'audio': list(audio),
                     'detections': [identifier + '-objekt']}})
        self.announce('new', self.reviews[0])

    def change_event(self, identifier, **changes):
        for review in self.reviews:
            if review['id'] == identifier:
                review.update(changes)
                self.announce('end' if review['end_time'] else 'update', review)

    def end_object(self, identifier, when=None):
        """Das Objekt ist weg, das Ereignis selbst läuft wie bei Frigate nach."""
        self.events[identifier + '-objekt']['end_time'] = when or time.time()

    def end_event(self, identifier, when=None):
        self.end_object(identifier, when)
        self.change_event(identifier, end_time=when or time.time())

    def forget(self):
        del self.reviews[:]

    # -- Sofortmeldungen -------------------------------------------------------

    def announce(self, kind, review):
        payload = json.dumps({'type': kind, 'before': review, 'after': review})
        self.broadcast(json.dumps({'topic': 'reviews', 'payload': payload}))

    def broadcast(self, text):
        for connection in list(self.sockets):
            try:
                connection.sendall(frame(0x1, text.encode('utf-8')))
            except OSError:
                self.sockets.remove(connection)

    def pace(self, seconds):
        self.clip_pace = seconds

    def set_ptz(self, camera, info):
        self.ptz[camera] = info

    def set_birdseye(self, restream):
        self.config['birdseye']['restream'] = restream

    def add_cameras(self, count):
        for number in range(count):
            self.config['cameras']['kamera_{}'.format(number + 1)] = {
                'enabled': True, 'objects': {'track': ['person']}, 'zones': {},
                'ui': {'order': 10 + number}}

    def cut_push(self):
        """Kanal kappen und nicht wieder annehmen."""
        self.push_enabled = False
        for connection in self.sockets:
            try:
                connection.shutdown(2)
            except OSError:
                pass
        del self.sockets[:]

    def allow_push(self):
        self.push_enabled = True

    def upgrade(self, request):
        key = request.headers['Sec-WebSocket-Key']
        digest = hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest()
        request.connection.sendall((
            'HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n'
            'Connection: Upgrade\r\nSec-WebSocket-Accept: {}\r\n\r\n').format(
                base64.b64encode(digest).decode()).encode())
        request.close_connection = True
        self.sockets.append(request.connection)
        # Anderer Verkehr auf demselben Kanal, wie beim Original
        self.broadcast(json.dumps({'topic': 'stats', 'payload': '{"reviews": 1}'}))
        while True:
            head = request.rfile.read(2)
            if len(head) < 2:
                break
            length = head[1] & 0x7F
            if length == 126:
                length = struct.unpack('!H', request.rfile.read(2))[0]
            rest = request.rfile.read(length + 4)
            payload = bytes(value ^ rest[index % 4] for index, value in enumerate(rest[4:]))
            if head[0] & 0x0F == 0x9:
                request.connection.sendall(frame(0xA, payload))
            elif head[0] & 0x0F == 0x8:
                request.connection.sendall(frame(0x8, payload))
                break
            elif head[0] & 0x0F == 0x1:
                message = json.loads(payload)
                camera, _, kind = message['topic'].partition('/')
                if kind == 'ptz':
                    self.ptz_log.append((time.time(), camera, message['payload']))
        if request.connection in self.sockets:
            self.sockets.remove(request.connection)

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
        if parts.path == '/ws':
            if not self.push_enabled or request.headers.get('Upgrade') != 'websocket':
                return self.answer(request, 400, b'no upgrade')
            return self.upgrade(request)
        if parts.path.endswith('/thumbnail.jpg'):
            return self.answer(request, 200, PLAIN_JPEG, 'image/jpeg')
        if parts.path.startswith('/api/events/'):
            event = self.events.get(unquote(parts.path.split('/')[3]))
            if event is None:
                return self.answer(request, 404, b'{"message": "Event not found"}')
            return self.answer(request, 200, json.dumps(event).encode())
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
        if parts.path == '/_ptz':
            return self.answer(request, 200, json.dumps(self.ptz_log).encode())
        if len(pieces) == 5 and pieces[3:] == ['ptz', 'info']:
            if self.ptz_delays:
                time.sleep(self.ptz_delays.pop(0))
            return self.answer(request, 200, json.dumps(
                self.ptz.get(unquote(pieces[2]), {})).encode())
        if parts.path.startswith('/clips/review/'):
            data = self.thumb(unquote(pieces[3]))
            return self.answer(request, 200 if data else 404, data or b'', 'image/webp')
        if len(pieces) == 8 and pieces[3] == 'start' and pieces[5] == 'end':
            span = (unquote(pieces[2]), float(pieces[4]), float(pieces[6]))
            if pieces[7] == 'preview.gif':
                data = self.preview(*span)
                return self.answer(request, 200 if data else 404,
                                   data or b'{"success": false}', 'image/gif')
            if pieces[7] == 'clip.mp4':
                return self.send_clip(request, self.clip(*span))
        if len(pieces) == 4 and pieces[3] == 'latest.jpg':
            camera = unquote(pieces[2])
            birdseye = self.config['birdseye']
            if camera in self.config['cameras'] or (
                    camera == 'birdseye' and birdseye['enabled'] and birdseye['restream']):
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
        if query.get('labels'):
            wanted = set(query['labels'].split(','))
            found = [r for r in found if wanted & set(r['data']['objects'])]
        if 'after' in query:
            after = float(query['after']) or time.time() - 86400
            found = [r for r in found if r['end_time'] is None or r['end_time'] > after]
        if 'before' in query:
            before = float(query['before'])
            found = [r for r in found if r['end_time' if self.old_style else 'start_time']
                     is None or r['end_time' if self.old_style else 'start_time'] < before]
        # Bis 0.16 fehlen ohne Angabe die bereits angesehenen Ereignisse
        if int(query.get('reviewed', 0 if self.old_style else 2)) == 0:
            found = [r for r in found if not r.get('has_been_reviewed')]
        if 'after' in query:
            found = sorted(found, key=lambda r: -r['start_time'])
        return found[:int(query.get('limit', 1000))]

    def send_clip(self, request, data):
        """Wie Frigate: ohne Längenangabe, in Stücken."""
        if data is None and self.no_clip:
            return self.answer(request, self.no_clip, b'{"success": false}')
        request.send_response(200)
        request.send_header('Content-Type', 'video/mp4')
        request.send_header('Transfer-Encoding', 'chunked')
        request.end_headers()
        try:
            for begin in range(0, len(data or b''), 65536):
                piece = data[begin:begin + 65536]
                request.wfile.write(b'%x\r\n' % len(piece) + piece + b'\r\n')
                if self.clip_pace:
                    time.sleep(self.clip_pace)
            request.wfile.write(b'0\r\n\r\n')
        except OSError:
            request.close_connection = True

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


def frame(opcode, payload, final=True):
    """Unmaskierter Rahmen, so wie ein Server ihn sendet."""
    head = (0x80 if final else 0) | opcode
    if len(payload) < 126:
        return struct.pack('!BB', head, len(payload)) + payload
    if len(payload) < 65536:
        return struct.pack('!BBH', head, 126, len(payload)) + payload
    return struct.pack('!BBQ', head, 127, len(payload)) + payload
