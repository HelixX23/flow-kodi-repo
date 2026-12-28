"""Nachgebauter Immich-Server für die Tests und zum Ausprobieren in Kodi.

    python3 tests/fake_immich.py ORDNER [PORT] [HAUPTVERSION]

zeigt die Bilder eines Ordners als Album „Fernseher“.
Anmeldung: test@example.com / richtig
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

KEY = 'nur-lesen'
EMAIL, PASSWORD = 'test@example.com', 'richtig'
OWN, SHARED, EMPTY = 'album-fernseher', 'album-geteilt', 'album-leer'


def asset(number, **changes):
    result = {'id': 'foto-{}'.format(number), 'type': 'IMAGE', 'isTrashed': False,
              'localDateTime': '20{:02d}-08-{:02d}T18:30:00.000Z'.format(
                  10 + number % 15, 1 + number % 28),
              'thumbhash': None, 'exifInfo': {'city': 'Rom', 'country': 'Italy'}}
    result.update(changes)
    return result


class FakeImmich(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, major=3, port=0, host='127.0.0.1'):
        self.major = major
        self.requests = []          # (Methode, Pfad, Daten)
        self.permissions = {'album.read', 'asset.read', 'asset.view'}
        self.albums = {
            OWN: ('Fernseher', [asset(1), asset(2), asset(3, type='VIDEO')]),
            SHARED: ('Familie', [asset(4)]),
            EMPTY: ('Leer', [])}
        self.pictures = {}          # Kennung: Bilddaten, sonst ein Platzhalter
        self.missing = set()
        self.hold = None            # threading.Event: Bilder warten darauf
        super().__init__((host, port), _Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return 'http://127.0.0.1:{}'.format(self.server_port)

    def stop(self):
        if self.hold:
            self.hold.set()
        self.shutdown()
        self.server_close()

    def handle_error(self, request, client_address):
        pass        # ein abgebrochener Download ist hier Absicht


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *arguments):  # pylint: disable=arguments-differ
        pass

    def answer(self, status, data, kind='application/json'):
        body = data if isinstance(data, bytes) else json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, permission):
        if self.headers.get('x-api-key') != KEY:
            self.answer(401, {'message': 'Invalid API key'})
        elif permission not in self.server.permissions:
            self.answer(403, {'message': 'Missing required permission: ' + permission})
        else:
            return True
        return False

    def do_GET(self):  # pylint: disable=invalid-name
        server = self.server
        server.requests.append(('GET', self.path, None))
        parts = urlsplit(self.path)
        steps = parts.path.strip('/').split('/')
        if parts.path == '/api/server/version':
            self.answer(200, {'major': server.major, 'minor': 1, 'patch': 0})
        elif parts.path == '/api/albums':
            if self.allowed('album.read'):
                chosen = [OWN, SHARED, EMPTY]
                if server.major < 3:
                    chosen = [SHARED] if 'shared' in parse_qs(parts.query) else [OWN, EMPTY]
                self.answer(200, [self.album(key) for key in chosen if key in server.albums])
        elif steps[:2] == ['api', 'albums']:
            if self.allowed('album.read'):
                if steps[2] not in server.albums:
                    self.answer(400, {'message': 'Not found or no album.read access'})
                    return
                album = self.album(steps[2])
                if server.major < 3:
                    album['assets'] = server.albums[steps[2]][1]
                self.answer(200, album)
        elif steps[:2] == ['api', 'assets'] and steps[3:] == ['thumbnail']:
            if self.allowed('asset.view'):
                if server.hold:
                    server.hold.wait(20)
                if steps[2] in server.missing:
                    self.answer(400, {'message': 'Not found or no asset.view access'})
                else:
                    self.answer(200, server.pictures.get(steps[2], b'bild'), 'image/jpeg')
        else:
            self.answer(404, {})

    def album(self, key):
        name, assets = self.server.albums[key]
        return {'id': key, 'albumName': name, 'assetCount': len(assets)}

    def do_POST(self):  # pylint: disable=invalid-name
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])).decode('utf-8'))
        self.server.requests.append(('POST', self.path, data))
        if self.path == '/api/search/metadata':
            if self.allowed('asset.read'):
                self.search(data)
        elif self.path == '/api/auth/login':
            if '@' not in data['email']:
                self.answer(400, {'message': 'email'})
            elif (data['email'], data['password']) == (EMAIL, PASSWORD):
                self.answer(201, {'accessToken': 'sitzung'})
            else:
                self.answer(401, {'message': 'Incorrect email or password'})
        elif self.headers.get('Authorization') != 'Bearer sitzung':
            self.answer(401, {})
        elif self.path == '/api/api-keys':
            self.answer(201, {'secret': KEY, 'permissions': data['permissions']})
        elif self.path == '/api/auth/logout':
            self.answer(200, {'successful': True})
        else:
            self.answer(404, {})

    def search(self, data):
        key = data['albumIds'][0]
        if key not in self.server.albums:
            self.answer(400, {'message': 'Not found or no album.read access'})
            return
        found = [item for item in self.server.albums[key][1] if item['type'] == data['type']]
        end = data['page'] * data['size']
        self.answer(200, {'assets': {
            'items': found[end - data['size']:end],
            'nextPage': str(data['page'] + 1) if len(found) > end else None}})


def main():
    folder = Path(sys.argv[1])
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 2283
    server = FakeImmich(int(sys.argv[3]) if len(sys.argv) > 3 else 3, port, '0.0.0.0')
    details = folder / 'fotos.json'     # freiwillig: [{"exifInfo": …, "thumbhash": …}, …]
    details = json.loads(details.read_text('utf-8')) if details.exists() else []
    assets = []
    for number, path in enumerate(sorted(folder.glob('*.jpg'))):
        assets.append(asset(number, **(details[number] if number < len(details) else {})))
        server.pictures[assets[-1]['id']] = path.read_bytes()
    server.albums[OWN] = ('Fernseher', assets)
    print('Immich-Nachbau auf Port', port, flush=True)
    threading.Event().wait()


if __name__ == '__main__':
    main()
