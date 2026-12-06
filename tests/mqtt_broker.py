"""A small MQTT 3.1.1 broker on 127.0.0.1 for the tests, plain TCP: CONNECT, PUBLISH (QoS 0 and 1, retained or not), SUBSCRIBE with + and #,
PINGREQ and DISCONNECT. It keeps retained messages (an empty one deletes), hands them to a new subscription, passes live ones on to the
subscribers, and drops a connection when another comes with the same client id, as a real broker does. Enough for services/mqtt_prefix.py's
reads, the publisher and the water-button listener."""
import socket
import threading
import time


def _read(conn, n):
    out = b''
    while len(out) < n:
        got = conn.recv(n - len(out))
        if not got:
            raise ConnectionError
        out += got
    return out


def _str(body, i):
    n = int.from_bytes(body[i:i + 2], 'big')
    return body[i + 2:i + 2 + n].decode(), i + 2 + n


def _enc_str(s):
    b = s.encode()
    return len(b).to_bytes(2, 'big') + b


def _packet(head, body):
    n, length = len(body), b''
    while True:
        byte, n = n % 128, n // 128
        length += bytes([byte | (128 if n else 0)])
        if not n:
            break
    return bytes([head]) + length + body


def matches(filt, topic):
    f, t = filt.split('/'), topic.split('/')
    for i, part in enumerate(f):
        if part == '#':
            return True
        if i >= len(t) or (part != '+' and part != t[i]):
            return False
    return len(f) == len(t)


class Broker:
    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen()
        self.port = self.sock.getsockname()[1]
        self.retained = {}                      # topic -> payload (bytes)
        self.client_ids = []                    # every CONNECT's client id, in order
        self.kicked = []                        # client ids whose connection a later one with the same id took over
        self.published = []                     # (topic, payload, retain) as they came in
        self._conns = {}                        # client id -> (socket, its subscriptions)
        self._lock = threading.Lock()
        threading.Thread(target=self._accept, daemon=True).start()

    def conn(self):
        """(host, port, auth, tls) as services/mqtt.connection gives it."""
        return ('127.0.0.1', self.port, None, None)

    def connected(self):
        with self._lock:
            return sorted(self._conns)

    def close(self):
        self.sock.close()
        with self._lock:
            for c, _ in self._conns.values():
                try:
                    c.close()
                except OSError:
                    pass

    def _accept(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(c,), daemon=True).start()

    def _send(self, c, data):
        try:
            c.sendall(data)
        except OSError:
            pass

    def _deliver(self, topic, payload, retain):
        with self._lock:
            targets = [(c, subs) for c, subs in self._conns.values()]
        for c, subs in targets:
            if any(matches(f, topic) for f in subs):
                self._send(c, _packet(0x30 | (1 if retain else 0), _enc_str(topic) + payload))

    def _serve(self, c):
        cid, subs = None, []
        try:
            while True:
                head = _read(c, 1)[0]
                length, mult = 0, 1
                while True:
                    b = _read(c, 1)[0]
                    length += (b & 127) * mult
                    mult *= 128
                    if not b & 128:
                        break
                body = _read(c, length)
                kind = head >> 4
                if kind == 1:                   # CONNECT
                    _, i = _str(body, 0)
                    i += 4                      # level, flags, keep-alive
                    cid, i = _str(body, i)
                    with self._lock:
                        self.client_ids.append(cid)
                        old = self._conns.get(cid)
                        self._conns[cid] = (c, subs)
                    if old:
                        self.kicked.append(cid)
                        try:
                            old[0].close()
                        except OSError:
                            pass
                    self._send(c, _packet(0x20, b'\x00\x00'))
                elif kind == 3:                 # PUBLISH
                    qos, retain = (head >> 1) & 3, head & 1
                    topic, i = _str(body, 0)
                    if qos:
                        pid, i = body[i:i + 2], i + 2
                    payload = body[i:]
                    self.published.append((topic, payload.decode('utf-8', 'replace'), bool(retain)))
                    if retain:
                        with self._lock:
                            if payload:
                                self.retained[topic] = payload
                            else:
                                self.retained.pop(topic, None)
                    if qos == 1:
                        self._send(c, _packet(0x40, pid))
                    elif qos == 2:
                        self._send(c, _packet(0x50, pid))
                    self._deliver(topic, payload, False)
                elif kind == 6:                 # PUBREL (QoS 2)
                    self._send(c, _packet(0x70, body[:2]))
                elif kind == 8:                 # SUBSCRIBE
                    pid, i, granted, new = body[:2], 2, b'', []
                    while i < len(body):
                        f, i = _str(body, i)
                        q, i = body[i], i + 1
                        subs.append(f)
                        new.append(f)
                        granted += bytes([min(q, 1)])
                    self._send(c, _packet(0x90, pid + granted))
                    with self._lock:
                        held = list(self.retained.items())
                    for topic, payload in held:
                        if any(matches(f, topic) for f in new):
                            self._send(c, _packet(0x31, _enc_str(topic) + payload))
                elif kind == 12:                # PINGREQ
                    self._send(c, _packet(0xD0, b''))
                elif kind == 14:                # DISCONNECT
                    return
        except (ConnectionError, OSError):
            return
        finally:
            with self._lock:
                if cid and self._conns.get(cid, (None,))[0] is c:
                    del self._conns[cid]
            try:
                c.close()
            except OSError:
                pass

    def wait(self, check, timeout=3.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if check():
                return True
            time.sleep(0.02)
        return check()
