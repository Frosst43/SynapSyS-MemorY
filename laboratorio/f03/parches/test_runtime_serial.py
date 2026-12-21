"""Integration with a real RuntimeBridge and a loopback-only fake HTTP provider."""
from http.client import HTTPResponse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import array
import fcntl
import json
from pathlib import Path
import select
import socket
import tempfile
import termios
from threading import Event, Lock, Thread
import time
import unittest

from synapsys_memory.runtime_bridge import CHAT_PATH, LOOPBACK, RuntimeBridge

MODEL = 'local-fixture'


class Provider(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        item = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        label = item['messages'][0]['content']
        ctl = self.server
        with ctl.guard:
            ctl.calls.append(label)
            if label == 'B':
                ctl.overlap = not ctl.finished.is_set()
                ctl.second.set()
        try:
            self.send_response(200)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'1')
            if label == 'A':
                ctl.first.set()
                until = time.monotonic() + 8
                while not ctl.release.is_set():
                    if select.select([self.connection], [], [], 0.02)[0]:
                        if not self.connection.recv(1):
                            ctl.aborted.set()
                            return
                    if time.monotonic() > until:
                        ctl.expired.set()
                        return
                ctl.finished.set()
            self.wfile.write(b'2')
        except OSError:
            if label == 'A':
                ctl.aborted.set()


class SerialBridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir='.', prefix='rt-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).relative_to(Path.cwd()) if Path(temp.name).is_absolute() else Path(temp.name)
        server = self.server = ThreadingHTTPServer((LOOPBACK, 0), Provider)
        self.addCleanup(server.server_close)
        server.guard = Lock()
        server.calls = []
        server.overlap = False
        for key in ('first', 'second', 'release', 'finished', 'aborted', 'expired'):
            setattr(server, key, Event())
        worker = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        worker.start()
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.report)
        self.bridge = self.start_bridge('main')
        self.addCleanup(server.release.set)
        self.a = self.send('A')
        self.assertTrue(server.first.wait(3))
        self.response = HTTPResponse(self.a)
        self.response.begin()
        self.addCleanup(self.response.close)
        self.assertEqual(self.response.read(1), b'1')

    def report(self):
        s = self.server
        print(json.dumps(dict(case=self._testMethodName, calls=s.calls, overlap=s.overlap,
                              provider_closed=s.aborted.is_set(), expired=s.expired.is_set())), flush=True)
        self.assertFalse(s.expired.is_set())

    def start_bridge(self, name):
        bridge = RuntimeBridge(self.root / name, self.server.server_port, MODEL)
        self.addCleanup(bridge.close)
        bridge.start()
        self.assertEqual(bridge.path.stat().st_mode & 0o777, 0o600)
        return bridge

    def send(self, label, model=MODEL, bridge=None):
        client = socket.socket(socket.AF_UNIX)
        self.addCleanup(client.close)
        client.settimeout(3)
        client.connect(str((bridge or self.bridge).path))
        body = json.dumps(dict(model=model, messages=[dict(role='user', content=label)])).encode()
        client.sendall((f'POST {CHAT_PATH} HTTP/1.0\r\nContent-Type: application/json\r\n'
                        f'Content-Length: {len(body)}\r\n\r\n').encode() + body)
        # On Linux AF_UNIX, wait until the entire request has left the sender queue.
        deadline = time.monotonic() + 2
        pending = array.array('i', [0])
        while True:
            fcntl.ioctl(client, termios.TIOCOUTQ, pending, True)
            if not pending[0]:
                return client
            self.assertLess(time.monotonic(), deadline, 'Bridge did not consume the request')
            time.sleep(0.005)

    def complete_first(self):
        self.server.release.set()
        self.assertEqual(self.response.read(), b'2')
        self.assertTrue(self.server.finished.is_set())

    def check_reply(self, sock, status=200):
        with HTTPResponse(sock) as response:
            response.begin()
            self.assertEqual(response.status, status)
            if status == 200:
                self.assertEqual(response.read(), b'12')

    def test_waits_until_stream_finishes(self):
        b = self.send('B')
        early = self.server.second.wait(0.3)
        self.complete_first()
        self.check_reply(b)
        self.assertEqual(self.server.calls, ['A', 'B'])
        self.assertFalse(early or self.server.overlap)

    def test_disconnected_waiter_is_not_forwarded(self):
        b = self.send('B')
        self.server.second.wait(0.3)
        b.close()
        self.complete_first()
        self.check_reply(self.send('C'))
        self.assertFalse(self.server.second.wait(0.2))
        self.assertEqual(self.server.calls, ['A', 'C'])

    def test_revoke_closes_both_connections(self):
        b = self.send('B')
        self.server.second.wait(0.3)
        process = self.bridge.process
        self.bridge.close()
        self.assertIsNotNone(process.poll())
        self.assertFalse(self.bridge.path.exists())
        self.assertTrue(self.server.aborted.wait(2))
        self.assertEqual(self.server.calls, ['A'])
        try:
            self.assertEqual(b.recv(1), b'')
        except ConnectionResetError:
            pass

    def test_policy_rejection_does_not_wait(self):
        self.check_reply(self.send('B', model='wrong'), 403)
        self.complete_first()
        self.assertEqual(self.server.calls, ['A'])

    def test_independent_bridges_have_distinct_slots(self):
        other = self.start_bridge('other')
        self.check_reply(self.send('B', bridge=other))
        self.assertTrue(self.server.overlap)
        self.complete_first()


if __name__ == '__main__':
    unittest.main(verbosity=2)
