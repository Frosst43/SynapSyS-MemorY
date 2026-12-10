"""One host-side data socket for one isolated chat. Its broker grant stays on the host."""
from __future__ import annotations

import hmac
import os
from pathlib import Path
import socket
import stat
import struct
import threading

from .admin_panel_client import _connect
from .broker import ALLOWED_ARGS, _encoded_request, _exchange, _Handler, _Server
from .denial_audit import DenialTrail


def peer_identity(connection):
    return connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))


class ChatDataSocket:
    """Use the broker's bounded one-request protocol and kernel identity checks on both ends."""

    def __init__(self, path: Path, upstream: Path, *, peer: bytes, grant: str, guest_key: str):
        if upstream == path or os.path.lexists(path):
            raise ValueError('El socket del chat requiere una ruta nueva y exclusiva')
        self.path = path
        self._upstream = upstream
        self._peer = peer
        self._grant = grant
        self._guest_key = guest_key
        self._lock = threading.Lock()
        self._denials = DenialTrail()
        self._server = _Server(str(path), _Handler, self, admin=False)
        self._identity = path.lstat()
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={'poll_interval': 0.05},
                                        name='hermes-chat-data', daemon=True)
        try:
            path.chmod(0o600)
            self._thread.start()
        except BaseException:
            self.close()
            raise

    def _client(self, msg, *, peer_uid):
        action = msg.get('action') if isinstance(msg, dict) else None
        if (peer_uid != os.geteuid() or set(msg) != {'token', 'action', 'args'}
                or not isinstance(action, str) or action not in ALLOWED_ARGS
                or not isinstance(msg['args'], dict) or set(msg['args']) - ALLOWED_ARGS[action]
                or not isinstance(msg['token'], str) or not msg['token'].isascii()
                or not hmac.compare_digest(self._guest_key, msg['token'])):
            # rc8 (H-2): el rechazo deja rastro sin secretos; la clave de
            # invitado, el token del broker y los cuerpos nunca se registran.
            self._denials.record('chat_access_denied',
                       action=action if isinstance(action, str) and action in ALLOWED_ARGS else None,
                       peer_uid=peer_uid)
            raise PermissionError('Acceso denegado')
        with self._lock:
            if self._grant is None:
                self._denials.record('chat_closed', peer_uid=peer_uid)
                raise PermissionError('Chat cerrado')
            with _connect(self._upstream, admin=False) as upstream:
                upstream.settimeout(3.0)
                if peer_identity(upstream) != self._peer:
                    self._denials.record('broker_identity_changed', peer_uid=peer_uid)
                    raise PermissionError('El proceso del broker ha cambiado')
                return _exchange(upstream, _encoded_request({'token': self._grant, 'action': msg['action'],
                                                            'args': msg['args']}))

    def close(self):
        with self._lock:
            self._grant = None
        if self._thread.is_alive():
            self._server.shutdown()
            self._thread.join(timeout=3)
        self._server.server_close()
        try:
            info = self.path.lstat()
            if (stat.S_ISSOCK(info.st_mode) and info.st_ino == self._identity.st_ino
                    and info.st_dev == self._identity.st_dev):
                self.path.unlink()
        except FileNotFoundError:
            pass
