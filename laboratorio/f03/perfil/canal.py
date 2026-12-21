"""Una única solicitud nativa del propietario por conexión, sin decidir por él.

Usar con el Web autenticado de este laboratorio. El receptor debe cotejar
callId y la operación, mostrar el texto al propietario, esperar su decisión
explícita y verificar el evento approval/decided tras el acuse de la RPC.
"""
import contextlib
import json
import logging
import math
import threading
import time
import uuid

from websockets.sync.client import unix_connect
from webclient import Web, WebError, _Unix


class CanalError(WebError):
    """Fallo sin contenido de la solicitud, credenciales ni datos de sesión."""


def _check(ok, message):
    if not ok:
        raise CanalError(message)


def _ident(value):
    return type(value) is str and bool(value.strip())


class Canal:
    def __init__(self, web: Web):
        self._web = web
        self._ws = self._client = self._event = self._cookie = None
        self._stream = str(uuid.uuid4())
        self._phase = 'nuevo'
        self._lock = threading.Lock()

    def _move(self, expected, target):
        with self._lock:
            _check(self._phase == expected, 'Estado de canal incompatible')
            self._phase = target

    def __enter__(self):
        self._move('nuevo', 'abriendo')
        web = self._web
        _check(_ident(web._cookie), 'Falta autenticación de propietario')
        self._cookie = web._cookie
        logger = logging.Logger('h5.canal')
        logger.disabled = True
        try:
            self._ws = unix_connect(
                path=web._path, uri=f'ws://127.0.0.1:{web._port}/api/remote.mux',
                origin=web._origin, additional_headers={'Cookie': self._cookie},
                proxy=None, compression=None, open_timeout=3, close_timeout=0.6,
                ping_interval=None, max_size=262144, logger=logger)
            self._ws.send(json.dumps({'type': 'open', 'streamId': self._stream,
                                      'endpoint': '$events', 'payload': {'args': {}}}))
            ready = self._read(3)
            _check(ready and ready.get('type') == 'ready' and _ident(ready.get('clientId')),
                   'El canal del propietario no está listo')
            self._client = ready['clientId']
            self._move('abriendo', 'listo')
            return self
        except BaseException as exc:
            self.close()
            if isinstance(exc, CanalError) or not isinstance(exc, Exception):
                raise
            raise CanalError('No se pudo abrir el canal del propietario') from None

    def _read(self, timeout):
        try:
            packet = json.loads(self._ws.recv(timeout=timeout))
        except TimeoutError:
            return None
        except Exception:
            raise CanalError('Canal interrumpido o trama ilegible') from None
        _check(isinstance(packet, dict) and packet.get('streamId') == self._stream
               and packet.get('type') == 'item' and isinstance(packet.get('value'), dict),
               'Respuesta inesperada del canal')
        return packet['value']

    def _check_queue(self):
        # Descarta sólo notificaciones ordinarias. Una segunda pregunta, un
        # cierre o una cancelación impiden contestar, incluso tras mostrar la UI.
        for _ in range(256):
            event = self._read(0)
            if event is None:
                return
            _check(event.get('type') == 'emit', 'Solicitud retirada o adicional')
        raise CanalError('Cola de eventos sin estabilizar')

    def esperar(self, sid, herramienta, motivo, alive, timeout=12):
        self._move('listo', 'esperando')
        _check(all(_ident(v) for v in (sid, herramienta, motivo)), 'Faltan datos de contraste')
        _check(type(timeout) in (float, int) and math.isfinite(timeout) and timeout > 0,
               'Plazo de espera inválido')
        deadline = time.monotonic() + timeout
        while True:
            alive()
            left = deadline - time.monotonic()
            _check(left > 0, 'Plazo de aprobación agotado')
            event = self._read(min(left, 0.35))
            if event is None or event.get('type') == 'emit':
                continue
            _check(event.get('type') == 'waterfall' and event.get('event') == 'approval/request'
                   and event.get('agentId') == sid and _ident(event.get('eventId')),
                   'Solicitud de aprobación inesperada')
            req = event.get('request')
            _check(isinstance(req, dict) and req.get('toolName') == herramienta
                   and req.get('reason') == motivo and _ident(req.get('callId')),
                   'No coincide la operación pendiente')
            display = req.get('displayReason')
            _check(display is None or (isinstance(display, dict) and _ident(display.get('en'))
                   and all(_ident(k) and _ident(v) for k, v in display.items())),
                   'Descripción de operación inesperada')
            self._check_queue()
            alive()
            self._event = event['eventId']
            self._move('esperando', 'pendiente')
            return dict(req, displayReason=display)

    def responder(self, decision):
        """Un solo envío. True confirma la RPC. El historial acredita el resultado."""
        _check(type(decision) is str and decision in ('allowed-once', 'rejected'),
               'Se requiere una decisión explícita del propietario')
        # Tras un fallo de transporte no es seguro repetir una respuesta.
        self._move('pendiente', 'consumido')
        self._check_queue()
        web = self._web
        _check(self._cookie and web._cookie == self._cookie and self._client and self._event,
               'Se perdió la identidad del canal')
        rpc = str(uuid.uuid4())
        args = {'clientId': self._client, 'eventId': self._event,
                'outcome': {'kind': 'result', 'value': decision}}
        body = json.dumps({'type': 'client-request', 'rpcId': rpc, 'method': '$events/result',
                           'payload': {'args': args}})
        conn = _Unix(web._path, web._port, 3)
        try:
            conn.request('POST', '/api/$events/result', body, {
                'Origin': web._origin, 'Content-Type': 'application/json', 'Cookie': self._cookie})
            response = conn.getresponse()
            _check(response.status == 200, 'HTTP de decisión rechazado')
            raw = response.read(65537)
            _check(len(raw) <= 65536, 'Acuse de decisión excesivo')
            data = json.loads(raw)
            _check(data['type'] == 'server-response' and data['rpcId'] == rpc
                   and data['result']['ok'] is True, 'RPC de decisión rechazada')
            return True
        except CanalError:
            raise
        except Exception:
            raise CanalError('No consta el acuse de la decisión') from None
        finally:
            conn.close()

    def close(self):
        with self._lock:
            ws, self._ws = self._ws, None
            self._client = self._event = self._cookie = self._web = None
            self._phase = 'cerrado'
        if ws is not None:
            # Sólo se cierra la suscripción. Nunca se envía una decisión implícita.
            with contextlib.suppress(Exception):
                ws.send(json.dumps({'type': 'cancel', 'streamId': self._stream}))
            with contextlib.suppress(Exception):
                ws.close()

    def __exit__(self, exc_type, exc, tb):
        self.close()
