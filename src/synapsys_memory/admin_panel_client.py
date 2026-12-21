"""Owner-facing panel client. It never starts or stops the broker."""

from contextlib import contextmanager, ExitStack
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import stat
import struct

from .admin_reader import AdminReader
from .broker import BrokerError, _encoded_request, _exchange, _panel_proof
from .broker_cli import read_admin_key_file
from .secureio import canonical_path


class _NotListening(ConnectionError):
    """Only absence or refusal at connect time means the endpoint is offline."""


@contextmanager
def _connect(path, *, admin):
    path = canonical_path(path)
    try:
        directory = path.parent.stat()
        if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
                or stat.S_IMODE(directory.st_mode) & 0o027):
            raise PermissionError("Directorio de socket inseguro")
        info = path.lstat()
        forbidden = 0o077 if admin else 0o007
        if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) & forbidden):
            raise PermissionError("Destino de socket inseguro")
    except FileNotFoundError as exc:
        raise _NotListening() from exc
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(4.0)
        try:
            sock.connect(str(path))
        except (FileNotFoundError, ConnectionRefusedError) as exc:
            raise _NotListening() from exc
        yield sock


def _fingerprint(path):
    fingerprints = []
    for suffix in ("", "-wal", "-journal"):
        try:
            st = Path(str(path) + suffix).lstat()
            fingerprints.append((st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
        except FileNotFoundError:
            fingerprints.append(None)
    return tuple(fingerprints)


def owner_rpc(db_path, admin_socket, admin_key_file, action, **args):
    """Authenticate the local broker on the same connection that carries the command."""
    db_path = Path(db_path).expanduser().absolute()
    with _connect(admin_socket, admin=True) as sock:
        # Authenticate this exact connection before disclosing the admin key
        # or any request fields. A stale service/data socket cannot pass.
        if not hasattr(socket, "SO_PEERCRED"):
            raise PermissionError("Identidad del servicio no disponible")
        cred = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, _gid = struct.unpack("3i", cred)
        if uid != os.geteuid() or pid < 1:
            raise PermissionError("Servicio no verificado")
        key = read_admin_key_file(admin_key_file)
        nonce = secrets.token_hex(32)
        actual = _exchange(sock, _encoded_request({"panel_hello": nonce}))
        expected = _panel_proof(hashlib.sha256(key.encode()).digest(), nonce, pid, db_path)
        if not isinstance(actual, str) or not hmac.compare_digest(expected, actual):
            raise PermissionError("Servicio, ruta de almacenamiento o clave no verificados")
        if action == "panel_backups":
            sock.settimeout(180)
        return _exchange(sock, _encoded_request({"admin_key": key, "action": action, "args": args}))


class PanelClient:
    def __init__(self, db_path, admin_socket, admin_key_file, *, data_socket=None):
        self.db_path = Path(db_path).expanduser().absolute()
        self.admin_socket = Path(admin_socket).expanduser().absolute()
        self.data_socket = (Path(data_socket).expanduser().absolute() if data_socket is not None
                            else self.admin_socket.with_name("data.sock"))
        self.admin_key_file = Path(admin_key_file)
        self.mode = "error"
        self.error = "Conexión pendiente de comprobar."
        self._offline = ExitStack()
        self._reader = None
        self._fingerprint = None

    @classmethod
    def default(cls):
        home = Path.home()
        runtime = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}"))
        config = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
        return cls(home / ".local/state/synapsys-memory/memory.sqlite3",
                   runtime / "synapsys-memory-broker/admin.sock",
                   config / "synapsys-memory/broker-admin.key")

    def _rpc(self, action, **args):
        return owner_rpc(self.db_path, self.admin_socket, self.admin_key_file, action, **args)

    def _discard_snapshot(self):
        self._offline.close()
        self._reader = None
        self._fingerprint = None

    def _try_online(self):
        try:
            result = self._rpc("panel_status")
        except _NotListening:
            return False
        if result != {"version": 1}:
            raise BrokerError("Protocolo de administración incompatible")
        self._discard_snapshot()
        self.mode = "online"
        return True

    def refresh(self):
        """Recheck the service; only a genuinely unavailable endpoint permits an offline copy."""
        self.error = ""
        try:
            canonical_path(self.db_path)
            if self._try_online():
                return self.mode
            # At startup, or with a misconfigured admin path, the data endpoint
            # can still be active. A failed authentication is never a fallback.
            try:
                with _connect(self.data_socket, admin=False):
                    raise BrokerError("Datos activos sin administración disponible")
            except _NotListening:
                pass
            signature = _fingerprint(self.db_path)
            if self._reader is None or self._fingerprint != signature:
                self._discard_snapshot()
                self._reader = self._offline.enter_context(AdminReader.offline_snapshot(self.db_path))
                self._fingerprint = signature
                if self._try_online():  # service may have started while copying
                    return self.mode
            self.mode = "offline"
        except PermissionError:
            self.error = "No se pudo verificar el broker, la base o las credenciales de administración."
        except (FileNotFoundError, ValueError, TypeError, KeyError):
            self.error = "Comprueba la clave privada, la ruta de la base y la versión del broker."
        except (OSError, RuntimeError, sqlite3.Error):
            self.error = "No se pudo verificar el servicio o abrir una instantánea privada de la base."
        if self.error:
            self._discard_snapshot()
            self.mode = "error"
        return self.mode

    def _online(self, action, **args):
        if self.mode != "online":
            raise PermissionError("Esta operación requiere el broker en línea.")
        return self._rpc(action, **args)

    def projects(self, offset=0, limit=100):
        if self.mode == "offline":
            return self._reader.projects(offset=offset, limit=limit)
        return self._online("panel_projects", offset=offset, limit=limit)

    def memories(self, space, project, query="", offset=0, limit=50):
        args = dict(space=space, project=project, query=query, offset=offset, limit=limit)
        if self.mode == "offline":
            return self._reader.memories(**args)
        return self._online("panel_memories", **args)

    def get(self, space, project, uid):
        if self.mode == "offline":
            return self._reader.memory(space, project, uid)
        return self._online("panel_get", space=space, project=project, uid=uid)

    def forget(self, space, project, uid, expected_revision):
        return self._online("panel_forget", space=space, project=project, uid=uid,
                            expected_revision=expected_revision)

    def validity(self, command, **args):
        return self._online("panel_validity", command=command, **args)

    def backups(self, command, **args):
        return self._online("panel_backups", command=command, **args)

    def review_next(self):
        return self._online("review_next")

    def review_decide(self, request_id, review_key, accept, destination=None):
        extra = {} if destination is None else {"destination": destination}
        return self._online("review_decide", request_id=request_id, review_key=review_key,
                            accept=accept, **extra)

    def requests(self):
        return self._online("cross_query_list")

    def review(self, request_id):
        return self._online("cross_query_show", request_id=request_id)

    def approve(self, request_id, review_digest, destinations=None,
                show_origin_labels=False):
        """Aprueba una consulta. Con ``destinations`` fija el conjunto exacto
        de una solicitud multi y elige si cada extracto comparte su proyecto
        de origen. Una solicitud de un solo destino rechaza esos campos."""
        extra = {}
        if destinations is not None:
            extra["destinations"] = list(destinations)
            extra["show_origin_labels"] = bool(show_origin_labels)
        return self._online("cross_query_approve", request_id=request_id,
                            review_digest=review_digest, **extra)

    def deny(self, request_id):
        return self._online("cross_query_deny", request_id=request_id)

    def cancel(self, request_id):
        return self._online("cross_query_cancel", request_id=request_id)

    def denials(self, limit=50):
        """rc8: rastro acotado de denegaciones del broker, sin secretos."""
        return self._online("denials", limit=limit)

    def close(self):
        self._discard_snapshot()
        self.mode = "error"
        self.error = "Panel cerrado."
