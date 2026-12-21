"""Pruebas de portabilidad con datos inventados y dos proveedores HTTP simulados."""
from contextlib import ExitStack
from http.client import HTTPResponse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
from threading import Thread
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from synapsys_memory import runtime_bridge as bridge
from synapsys_memory.hermes_chat import _guest_config
from synapsys_memory.opencode_runtime import configuration
from synapsys_memory.store import MemoryStore


class Simulado(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.calls.append((self.path, data['model']))
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps({'model': data['model'], 'marker': self.server.marker}).encode())


def send(path, model, route=bridge.CHAT_PATH):
    body = json.dumps({'model': model, 'messages': [{'role': 'user', 'content': 'muestra'}]}).encode()
    header = (f'POST {route} HTTP/1.0\r\nContent-Type: application/json\r\n'
              f'Content-Length: {len(body)}\r\n\r\n').encode()
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(6)
        s.connect(str(path))
        s.sendall(header + body)
        with HTTPResponse(s) as response:
            response.begin()
            return response.status, response.read()


class Portabilidad(unittest.TestCase):
    def test_sin_modelo(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td) / 'datos.db'
            with MemoryStore(db, space='lab', project='a', actor='alfa') as writer:
                note = writer.remember('Brisaluna', title='Acuerdo')['memory']
            with MemoryStore(db, space='lab', project='b', actor='beta') as other:
                self.assertEqual(other.recall('Brisaluna'), [])
                self.assertIsNone(other.get(note['id']))
            with MemoryStore(db, space='lab', project='a', actor='gamma') as reader:
                self.assertEqual(reader.recall('Brisaluna')[0]['id'], note['id'])

    def test_configuraciones(self):
        base = configuration('/usr/bin/python3')
        self.assertNotIn('providers', base)
        for model, context in [('mini:4b', 4096), ('org/medio-7b', 32768), ('otro_v2.1', 131072)]:
            with self.subTest(model=model):
                cfg = _guest_config(SimpleNamespace(model=model, context_length=context))
                self.assertEqual(cfg['model']['context_length'], context)
                self.assertEqual(cfg['model']['default'], model)
                self.assertEqual(cfg['fallback_providers'], [])
                self.assertEqual({a['model'] for a in cfg['auxiliary'].values()}, {model})
                oc = configuration('/usr/bin/python3', runtime_model=model)
                p = oc['providers']['local-runtime']
                self.assertEqual(p['models']['chat']['modelID'], model)
                self.assertEqual(p['settings']['baseURL'], cfg['model']['base_url'])
                self.assertEqual(oc['mcp'], base['mcp'])

    def test_dos_destinos_reales_con_respuestas_simuladas(self):
        with ExitStack() as stack:
            td = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            targets = []
            for i, model in enumerate(('mini:4b', 'org/medio-7b')):
                server = stack.enter_context(HTTPServer(('127.0.0.1', 0), Simulado))
                server.marker, server.calls = i, []
                thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
                thread.start()
                stack.callback(thread.join, 2)
                stack.callback(server.shutdown)
                targets.append((model, server))
            self.assertNotEqual(targets[0][1].server_port, targets[1][1].server_port)
            for i, (model, server) in enumerate(targets):
                sock = td / f'puente{i}.sock'
                proxy = bridge.RuntimeBridge(sock, server.server_port, model)
                try:
                    proxy.start()
                    self.assertEqual(send(sock, targets[1-i][0])[0], 403)
                    self.assertEqual(send(sock, model, '/v1/models')[0], 403)
                    self.assertEqual(server.calls, [])
                    status, data = send(sock, model)
                    self.assertEqual(status, 200)
                    self.assertEqual(json.loads(data), {'marker': i, 'model': model})
                    self.assertEqual(server.calls, [(bridge.CHAT_PATH, model)])
                finally:
                    proxy.close()
                self.assertFalse(sock.exists())

    def test_puerto_sin_servicio(self):
        with tempfile.TemporaryDirectory() as td, socket.socket() as reserved:
            reserved.bind(('127.0.0.1', 0))
            path = Path(td) / 'vacio.sock'
            proxy = bridge.RuntimeBridge(path, reserved.getsockname()[1], 'modelo-vacio')
            try:
                proxy.start()
                self.assertEqual(send(path, 'modelo-vacio')[0], 502)
            finally:
                proxy.close()
            self.assertFalse(path.exists())


if __name__ == '__main__':
    os.umask(0o077)
    unittest.main(verbosity=2)
