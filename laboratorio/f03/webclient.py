"""Cliente síncrono de DSH web para un único socket Unix privado por instancia.

Sin persistencia ni salida. El llamante custodia la URL de arranque, las
respuestas y el cierre del servidor. No compartir una instancia entre hilos.
"""
import http.client
import json
import os
import re
import socket
import threading
import time
import uuid


class WebError(RuntimeError):
    """Diagnóstico sin el contenido HTTP ni las credenciales."""


class _Unavailable(WebError):
    pass


class _WaitTimeout(WebError):
    pass


def _check(test, reason):
    if not test:
        raise WebError(reason)


class _Unix(http.client.HTTPConnection):
    def __init__(self, path, port, timeout):
        super().__init__('127.0.0.1', port, timeout=timeout)
        self.path = path

    def connect(self):
        # La autoridad sólo determina Host/Origin. Nunca se abre un socket TCP.
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.settimeout(self.timeout)
            sock.connect(self.path)
        except BaseException:
            sock.close()
            raise
        self.sock = sock


def _watched(fn, alive, deadline):
    """El hilo del supervisor conserva el control incluso si una RPC se bloquea."""
    done = threading.Event()
    outcome = []

    def work():
        try:
            outcome.append((True, fn()))
        except BaseException as exc:
            outcome.append((False, exc))
        finally:
            done.set()

    alive()
    _check(time.monotonic() < deadline, 'Plazo DSH agotado')
    threading.Thread(target=work, daemon=True).start()
    while True:
        left = deadline - time.monotonic()
        _check(left > 0, 'Plazo DSH agotado')
        if done.wait(min(left, 0.9)):
            ok, value = outcome[0]
            if ok:
                return value
            raise value
        alive()


class Web:
    def __init__(self, path_to_unix_socket, token, port=3081):
        _check(isinstance(token, str) and re.fullmatch(r'[A-Za-z0-9_-]{43}', token),
               'Formato del token DSH inesperado')
        _check(type(port) is int and 1 <= port <= 65535, 'Puerto DSH incorrecto')
        self._path = os.fspath(path_to_unix_socket)
        self._port = port
        self._origin = f'http://127.0.0.1:{port}'
        self._token = token
        self._cookie = None
        self.before = None

    def _login(self):
        conn = _Unix(self._path, self._port, 0.8)
        try:
            conn.request('GET', '/?token=' + self._token)
            response = conn.getresponse()
            _check(response.status == 303 and response.getheader('Location') in ('/', './'),
                   'Acceso DSH rechazado')
            cookie = response.getheader('Set-Cookie', '').partition(';')[0]
            _check(re.fullmatch(r'dsh-auth-[A-Za-z0-9_-]+=v1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', cookie),
                   'Cookie DSH inesperada')
            return cookie
        except (OSError, http.client.HTTPException):
            raise _Unavailable('Socket DSH no disponible') from None
        finally:
            conn.close()

    def wait_ready(self, alive_callback):
        deadline = time.monotonic() + 15
        if self._cookie:
            alive_callback()
            return
        _check(self._token, 'Cliente DSH cerrado')
        while time.monotonic() < deadline:
            try:
                self._cookie = _watched(self._login, alive_callback, deadline)
            except _Unavailable:
                time.sleep(max(0, min(0.12, deadline - time.monotonic())))
                continue
            self._token = None
            return
        raise WebError('DSH no disponible tras 15 segundos')

    def _call(self, op, args, timeout=12):
        _check(self._cookie, 'Cliente DSH sin autenticar')
        rpc = str(uuid.uuid4())
        method = 'session/' + op
        key = '_request' if op == 'list' else 'request'
        body = json.dumps({'type': 'client-request', 'rpcId': rpc, 'method': method,
                           'payload': {'args': {key: args}}})
        conn = _Unix(self._path, self._port, timeout)
        try:
            conn.request('POST', '/api/' + method, body, {
                'Origin': self._origin, 'Content-Type': 'application/json', 'Cookie': self._cookie})
            response = conn.getresponse()
            _check(response.status == 200, f'DSH {op} HTTP {response.status}')
            limit = 16 * 1024 * 1024
            raw = response.read(limit + 1)
            _check(len(raw) <= limit, f'DSH {op} excede el límite de respuesta')
            packet = json.loads(raw)
            _check(packet['type'] == 'server-response' and packet['rpcId'] == rpc,
                   f'DSH {op} sin correlación')
            result = packet['result']
            if result['ok'] is not True:
                if op == 'wait' and result.get('error', {}).get('code') == 'session/wait-timeout':
                    raise _WaitTimeout('Sin estado DSH a tiempo')
                raise WebError(f'DSH {op} rechazado')
            return result['value']
        except (OSError, http.client.HTTPException, KeyError, TypeError, ValueError, AttributeError):
            raise WebError(f'DSH {op} sin respuesta válida') from None
        finally:
            conn.close()

    def chat(self, cwd):
        result = self._call('create', {'cwd': str(cwd), 'agentPreset': 'standard'})
        _check(result.get('agentPreset') == 'standard', 'Preset DSH inesperado')
        session = result.get('sessionId')
        _check(isinstance(session, str) and session, 'Identificador DSH ausente')
        return session

    def list(self):
        items = self._call('list', {}).get('items')
        _check(isinstance(items, list) and all(isinstance(item, dict) and item.get('sessionId')
                                               for item in items), 'Lista DSH inesperada')
        return items

    def events(self, session):
        """Todos los eventos hasta el cursor de la primera página, en orden."""
        args = {'address': {'kind': 'session', 'sessionId': session}, 'maxMessages': 64}
        pages = []
        cursor = None
        while True:
            result = self._call('events', args)
            if cursor is None:
                cursor = result.get('cursor')
                _check(type(cursor) is int and cursor >= -1, 'Cursor DSH inválido')
                end = cursor + 1
            _check(result.get('cursor') == cursor, 'Cambio de cursor DSH')
            records = result.get('records')
            _check(isinstance(records, list) and len(records) <= end, 'Página DSH inválida')
            start = end - len(records)
            page = []
            for seq, record in enumerate(records, start):
                event = record.get('event')
                _check(record.get('type') == 'event' and isinstance(event, dict)
                       and type(event.get('seq')) is int and event['seq'] == seq
                       and isinstance(event.get('type'), str), 'Historial DSH discontinuo')
                page.append(event)
            _check(result.get('hasMore') is (start > 0) and (page or end == 0),
                   'Historial DSH incompleto')
            pages.append(page)
            if start == 0:
                return [event for block in reversed(pages) for event in block]
            args = dict(args, beforeSeq=start, throughSeq=cursor)
            end = start

    def turn(self, session, prompt, alive_callback, on_approval=None):
        """Devuelve la sesión completa. El turno nuevo comprende seq > self.before."""
        deadline = time.monotonic() + 420
        target = {'sessionId': session}

        def watch(fn):
            return _watched(fn, alive_callback, deadline)

        state = watch(lambda: self._call('state', target))
        self.before = state.get('cursor')
        _check(type(self.before) is int and self.before >= -1, 'Cursor inicial DSH inválido')
        _check(not state.get('running') and not state.get('pendingInput') and not state.get('queue'),
               'La sesión DSH ya está ocupada')
        request = dict(target, mode='queue', requestId=str(uuid.uuid4()),
                       content=[{'type': 'text', 'text': prompt}])
        wait = dict(target, timeoutMs=3500, afterSeq=self.before, maxMessages=1)
        try:
            accepted = watch(lambda: self._call('prompt', request))
            _check(accepted.get('accepted') is True, 'Turno DSH rechazado')
            while True:
                try:
                    reason = watch(lambda: self._call('wait', wait)).get('reason')
                except _WaitTimeout:
                    continue
                if reason=='input-required':
                    _check(on_approval is not None, 'DSH requiere intervención')
                    fn,on_approval=on_approval,None
                    fn()
                    continue
                _check(reason in ('idle', 'timeout'), 'Estado de espera DSH desconocido')
                if reason == 'idle':
                    rows = watch(lambda: self.events(session))
                    if any(e['type'] == 'turn/end' and e['seq'] > self.before for e in rows):
                        alive_callback()
                        return rows
                    time.sleep(0.15)
        except BaseException:
            # No reintentar el prompt ni satisfacer demandas de aprobación.
            try:
                self._call('cancel', target, timeout=0.5)
            except Exception:
                pass
            raise

    def close(self):
        # Cada conexión se cierra al terminar su RPC. El servidor es del supervisor.
        self._cookie = self._token = None

