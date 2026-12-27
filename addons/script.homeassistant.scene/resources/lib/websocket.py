# -*- coding: utf-8 -*-
"""Schlanker WebSocket-Client (RFC 6455), nur mit der Standardbibliothek.

Er kann genau das, was die Anmeldung braucht: Textnachrichten empfangen und senden,
auf Pings antworten und selbst Pings senden.
"""
import base64
import hashlib
import os
import socket
import ssl
import struct
import time

MAGIC = b'258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
MAX_MESSAGE = 16 * 1024 * 1024
MAX_HEADER = 64 * 1024

CONTINUATION, TEXT, BINARY = 0x0, 0x1, 0x2
CLOSE, PING, PONG = 0x8, 0x9, 0xA


class WebSocketClosed(OSError):
    """Verbindung beendet oder unbrauchbar."""


class HandshakeRefused(OSError):
    def __init__(self, status):
        super().__init__('HTTP {}'.format(status))
        self.status = status


class WebSocket:
    def __init__(self, connection, host, path, headers=None):
        """connection: verbundener (und bei https verschlüsselter) Socket."""
        self._socket = connection
        self._buffer = bytearray()
        self._parts = []
        self.last_received = time.monotonic()
        try:
            self._handshake(host, path, headers or {})
        except BaseException:
            self.close()
            raise

    def _handshake(self, host, path, headers):
        key = base64.b64encode(os.urandom(16))
        lines = ['GET {} HTTP/1.1'.format(path), 'Host: ' + host,
                 'Upgrade: websocket', 'Connection: Upgrade',
                 'Sec-WebSocket-Version: 13', 'Sec-WebSocket-Key: ' + key.decode('ascii')]
        lines += ['{}: {}'.format(name, value) for name, value in headers.items()]
        self._socket.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode('utf-8'))

        while b'\r\n\r\n' not in self._buffer:
            data = self._socket.recv(4096)
            if not data:
                raise WebSocketClosed('handshake')
            self._buffer += data
            if len(self._buffer) > MAX_HEADER:
                raise WebSocketClosed('handshake too large')
        head, _, rest = bytes(self._buffer).partition(b'\r\n\r\n')
        self._buffer = bytearray(rest)
        status, *fields = head.decode('latin-1').split('\r\n')
        code = status.split(' ')[1] if ' ' in status else ''
        if code != '101':
            raise HandshakeRefused(int(code) if code.isdigit() else 0)
        answers = {}
        for field in fields:
            name, _, value = field.partition(':')
            answers[name.strip().lower()] = value.strip()
        expected = base64.b64encode(hashlib.sha1(key + MAGIC).digest()).decode('ascii')
        if answers.get('sec-websocket-accept') != expected:
            raise WebSocketClosed('handshake mismatch')

    def receive(self, timeout):
        """Nächste Textnachricht als Bytes oder None, wenn nichts kam."""
        deadline = time.monotonic() + timeout
        while True:
            message = self._next_message()
            if message is not None:
                return message
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self._socket.settimeout(remaining)
            try:
                data = self._socket.recv(65536)
            except (socket.timeout, ssl.SSLWantReadError):
                return None
            if not data:
                raise WebSocketClosed('closed by server')
            self._buffer += data
            self.last_received = time.monotonic()

    def _next_message(self):
        while True:
            frame = self._next_frame()
            if frame is None:
                return None
            final, opcode, payload = frame
            if opcode == PING:
                self._send(PONG, payload)
            elif opcode == CLOSE:
                raise WebSocketClosed('closed by server')
            elif opcode in (TEXT, BINARY, CONTINUATION):
                self._parts.append(payload)
                if sum(map(len, self._parts)) > MAX_MESSAGE:
                    raise WebSocketClosed('message too large')
                if final:
                    message = b''.join(self._parts)
                    self._parts = []
                    return message

    def _next_frame(self):
        """Schneidet einen vollständigen Rahmen aus dem Puffer."""
        buffer = self._buffer
        if len(buffer) < 2:
            return None
        length, position = buffer[1] & 0x7F, 2
        if length == 126:
            if len(buffer) < 4:
                return None
            length, position = struct.unpack_from('!H', buffer, 2)[0], 4
        elif length == 127:
            if len(buffer) < 10:
                return None
            length, position = struct.unpack_from('!Q', buffer, 2)[0], 10
        if length > MAX_MESSAGE:
            raise WebSocketClosed('frame too large')
        mask = None
        if buffer[1] & 0x80:
            if len(buffer) < position + 4:
                return None
            mask = bytes(buffer[position:position + 4])
            position += 4
        if len(buffer) < position + length:
            return None
        payload = bytes(buffer[position:position + length])
        if mask:
            payload = _apply_mask(payload, mask)
        frame = (bool(buffer[0] & 0x80), buffer[0] & 0x0F, payload)
        del buffer[:position + length]
        return frame

    def ping(self):
        self._send(PING, b'')

    def send_text(self, text):
        self._send(TEXT, text.encode('utf-8'))

    def _send(self, opcode, payload):
        # Vom Client gesendete Rahmen müssen maskiert sein
        mask = os.urandom(4)
        if len(payload) < 126:
            head = struct.pack('!BB', 0x80 | opcode, 0x80 | len(payload))
        else:
            head = struct.pack('!BBH', 0x80 | opcode, 0x80 | 126, len(payload))
        self._socket.settimeout(3)
        self._socket.sendall(head + mask + _apply_mask(payload, mask))

    def finish(self, timeout=0.6):
        """Verabschiedet sich und wartet, bis alles Gesendete angekommen ist.

        Ein sofortiges close() kann bereits gesendete Daten verwerfen, wenn
        noch Ungelesenes im Empfangspuffer liegt.
        """
        self._send(CLOSE, struct.pack('!H', 1000))
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline:
                self.receive(max(0.01, deadline - time.monotonic()))
        except OSError:
            pass
        self.close()

    def close(self):
        try:
            self._socket.close()
        except OSError:
            pass


def _apply_mask(data, mask):
    return bytes(value ^ mask[index % 4] for index, value in enumerate(data))
