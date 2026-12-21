"""Broker local de memoria. Python stdlib, sin IA.

El broker es el unico proceso que debe poder abrir SQLite en un despliegue
seguro. ACL por token de sesion + administracion por socket separado.
Advertencia: misma UID sin sandbox NO es frontera de seguridad fuerte.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import socketserver
import sqlite3
import stat
import struct
import threading
import time
from typing import Any

from .admin_reader import AdminReader
from .maintenance import BUILD
from .backups import Backups
from .cross_query import CrossQueryPolicy, CrossQueryQueue
from .denial_audit import MAX_DENIALS, DenialTrail
from .policy import ConnectorPolicy
from . import approvals, connector_events
from .secureio import strict_json_loads
from .store import MemoryStore, MemoryConflictError, _scope, read_approved_bodies

MAX_MESSAGE = 128 * 1024
MAX_RESPONSE = 1024 * 1024
MAX_SESSIONS = 1024
MAX_STORES = 32
MAX_HANDLERS = 32
# Derechos suficientes por acción. rc7 usaba un único derecho por acción
# ('write' para remember/update); rc8 separa CREATE y UPDATE del gate y
# 'write' conserva su significado: implica crear y actualizar. La comprobación
# es intersección: basta un derecho del conjunto para autorizar la acción.
FEATURE_UPDATE_PRESERVE_TITLE = "update-preserve-title"

RIGHTS_BY_ACTION = {
    **{op: frozenset({"read"}) for op in approvals.DATA},
    "remember": frozenset({"write", "create"}),
    "workspace_handoff": frozenset({"read"}),
    "update": frozenset({"write", "update"}),
    "forget": frozenset({"delete"}),
    "recall": frozenset({"read"}), "recent": frozenset({"read"}), "get": frozenset({"read"}),
    "stats": frozenset({"read"}), "audit": frozenset({"read"}), "context": frozenset({"read"}),
    "cross_query_request": frozenset({"read"}), "cross_query_collect": frozenset({"read"}),
    "cross_query_request_multi": frozenset({"read"}),
}


ALLOWED_ARGS = {
    **approvals.DATA,
    "desktop_event": {"tool", "status"},
    "workspace_handoff": {"proof", "operation", "fields"},
    "profile": set(), "stats": set(), "context": set(),
    "remember": {"body", "title", "kind", "importance", "tags", "ttl_days"},
    "recall": {"query", "limit", "max_chars"}, "recent": {"limit", "kind"},
    "get": {"id"}, "audit": {"id", "limit"},
    "update": {"id", "body", "title", "expected_revision", "importance", "tags"},
    "forget": {"id", "expected_revision"},
    "cross_query_request": {"source_project", "query", "limit", "max_bytes", "ttl_seconds"},
    "cross_query_request_multi": {"query", "limit", "max_bytes", "ttl_seconds", "suggestions"},
    "cross_query_collect": {"request_id"},
}


def _audit_action(action, vocabulary=ALLOWED_ARGS):
    # Solo nombres de acción conocidos entran al rastro de denegaciones;
    # nunca texto libre del cliente.
    return action if isinstance(action, str) and action in vocabulary else None


# Vocabulario de acciones del canal de administración, separado del de datos.
ADMIN_ACTIONS = frozenset({
    *approvals.ADMIN,
    "panel_connection", "panel_status", "panel_projects", "panel_memories", "panel_get", "panel_forget", "panel_backups", "panel_validity",
    "cross_query_list", "cross_query_show", "cross_query_approve",
    "cross_query_deny", "cross_query_cancel", "capabilities",
    "grant", "switch", "revoke", "sessions", "denials",
})


def _expired(grant: dict) -> bool:
    # A wall-clock rollback cannot extend a grant. Wall-clock forward jumps
    # may shorten its life, which is conservative for authorization.
    return time.monotonic() >= grant["deadline"] or time.time() >= grant["expires_at"]


class BrokerError(RuntimeError):
    """Solicitud rechazada por el broker."""


def _encoded_request(data: dict[str, Any]) -> bytes:
    encoded = (json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(encoded) > MAX_MESSAGE:
        raise ValueError("Solicitud demasiado grande")
    return encoded


def _exchange(sock: socket.socket, encoded: bytes):
    sock.sendall(encoded)
    chunks = bytearray()
    while not chunks.endswith(b"\n"):
        part = sock.recv(65536)
        if not part:
            raise BrokerError("Respuesta incompleta")
        chunks.extend(part)
        if len(chunks) > MAX_RESPONSE:
            raise BrokerError("Respuesta demasiado grande")
    try:
        response = strict_json_loads(chunks)
    except (ValueError, UnicodeError) as exc:
        raise BrokerError("Respuesta no valida") from exc
    if not isinstance(response, dict) or "ok" not in response:
        raise BrokerError("Respuesta de protocolo desconocida")
    if not response["ok"]:
        kind = response.get("error", "error")
        message = response.get("message", "Solicitud denegada")
        if kind == "permission":
            raise PermissionError(message)
        if kind == "conflict":
            raise MemoryConflictError(message)
        if kind == "validation":
            raise ValueError(message)
        raise BrokerError(message)
    return response["result"]


def request(socket_path: str | Path, data: dict[str, Any], *, timeout: float = 3.0) -> dict:
    """Una peticion JSON por conexion; sin TCP ni servicios de terceros."""
    encoded = _encoded_request(data)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(socket_path))
        return _exchange(sock, encoded)


def _panel_proof(key_hash: bytes, nonce: str, pid: int, db: Path) -> str:
    # Bind the response to the kernel peer PID as well as the configured DB.
    # A proxy cannot relay a genuine broker's challenge answer as its own.
    payload = json.dumps(["synapsys-memory/panel/v1", nonce, pid, str(db.absolute())],
                         ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return hmac.digest(key_hash, payload, "sha256").hex()


def _peer_uid(connection: socket.socket) -> int:
    """UID real del cliente obtenido del kernel Unix, nunca del mensaje JSON."""
    if hasattr(socket, "SO_PEERCRED"):
        raw = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                    struct.calcsize("3i"))
        _pid, uid, _gid = struct.unpack("3i", raw)
        if uid < 0:
            raise PermissionError("Identidad de proceso no valida")
        return uid
    if hasattr(connection, "getpeereid"):
        uid, _gid = connection.getpeereid()
        return uid
    raise PermissionError("SO_PEERCRED/getpeereid no disponible; no se admite acceso")


class BrokerClient:
    """Cliente de datos sin acceso SQLite. Credencial enlazada a UNA sesion."""

    def __init__(self, socket_path: str | Path, token: str):
        if not socket_path or not isinstance(token, str) or len(token) < 32:
            raise ValueError("Se requiere socket y token de sesion")
        self.socket_path = str(socket_path)
        self._token = token

    def _op(self, action: str, **kwargs: Any) -> Any:
        return request(self.socket_path, {"token": self._token, "action": action, "args": kwargs})

    def profile(self) -> dict:
        return self._op("profile")

    def project_context(self) -> dict:
        return self._op("context")

    def remember(self, body: str, *, title: str = "", kind: str = "fact",
                 importance: int = 3, tags: list[str] | None = None,
                 ttl_days: int | None = None, source: str | None = None) -> dict:
        # El source recibido no se reenvia: solo el broker lo decide.
        return self._op("remember", body=body, title=title, kind=kind,
                        importance=importance, tags=tags, ttl_days=ttl_days)

    def recall(self, query: str, *, limit: int = 5, max_chars: int = 4000) -> list[dict]:
        return self._op("recall", query=query, limit=limit, max_chars=max_chars)

    def cross_query_request(self, source_project: str, query: str, *, limit: int = 3,
                            max_bytes: int = 4096, ttl_seconds: int = 120) -> dict:
        return self._op("cross_query_request", source_project=source_project, query=query,
                        limit=limit, max_bytes=max_bytes, ttl_seconds=ttl_seconds)

    def cross_query_request_multi(self, query: str, *, limit: int = 3,
                                  max_bytes: int = 4096, ttl_seconds: int = 120,
                                  suggestions: list[str] | None = None) -> dict:
        # Sin destino nombrado: el propietario fija el conjunto exacto al aprobar.
        return self._op("cross_query_request_multi", query=query, limit=limit,
                        max_bytes=max_bytes, ttl_seconds=ttl_seconds,
                        suggestions=suggestions)

    def cross_query_collect(self, request_id: str) -> dict:
        return self._op("cross_query_collect", request_id=request_id)

    def list_recent(self, *, limit: int = 20, kind: str | None = None) -> list[dict]:
        return self._op("recent", limit=limit, kind=kind)

    def get(self, uid: str) -> dict | None:
        return self._op("get", id=uid)

    def update(self, uid: str, *, body: str, title: str | None = None,
               expected_revision: int, importance: int | None = None,
               tags: list[str] | None = None) -> dict | None:
        return self._op("update", id=uid, body=body, title=title,
                        expected_revision=expected_revision, importance=importance, tags=tags)

    def forget(self, uid: str, *, expected_revision: int) -> bool:
        return self._op("forget", id=uid, expected_revision=expected_revision)["deleted"]

    def audit(self, uid: str, *, limit: int = 50) -> list[dict]:
        return self._op("audit", id=uid, limit=limit)

    def stats(self) -> dict:
        return self._op("stats")

    def close(self) -> None:
        pass

    def __enter__(self) -> "BrokerClient":
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()


class _Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    allow_reuse_address = False
    block_on_close = True

    def __init__(self, path: str, handler: type, broker: "BrokerDaemon", admin: bool):
        self.broker = broker
        self.admin = admin
        self._slots = threading.BoundedSemaphore(MAX_HANDLERS)
        super().__init__(path, handler)


    def process_request(self, request, address):
        if not self._slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self._slots.release()


class _Handler(socketserver.StreamRequestHandler):
    def _message(self) -> dict:
        raw = self.rfile.readline(MAX_MESSAGE + 1)
        if not raw.endswith(b"\n") or len(raw) > MAX_MESSAGE:
            raise ValueError("Solicitud incompleta o demasiado grande")
        value = strict_json_loads(raw)
        if not isinstance(value, dict):
            raise ValueError("La solicitud debe ser un objeto")
        return value

    def handle(self) -> None:
        # One operation per connection, optionally preceded by a panel handshake.
        self.connection.settimeout(3.0)
        try:
            message = self._message()
            peer_uid = _peer_uid(self.connection)
            if self.server.admin:
                # La clave no sustituye la identidad OS del administrador.
                if peer_uid != os.geteuid():
                    self.server.broker._denials.record("admin_uid_mismatch", peer_uid=peer_uid)
                    raise PermissionError("Administrador del broker no autorizado")
                if set(message) == {"panel_hello"}:
                    nonce = message["panel_hello"]
                    if (not isinstance(nonce, str) or len(nonce) != 64
                            or any(c not in "0123456789abcdef" for c in nonce)):
                        raise ValueError("Desafio de panel invalido")
                    broker = self.server.broker
                    proof = _panel_proof(broker._admin_hash, nonce, os.getpid(), broker.db)
                    self.wfile.write((json.dumps({"ok": True, "result": proof}) + "\n").encode())
                    message = self._message()
                value = self.server.broker._admin(message)
            else:
                value = self.server.broker._client(message, peer_uid=peer_uid)
            response = {"ok": True, "result": value}
        except PermissionError:
            response = {"ok": False, "error": "permission", "message": "Acceso denegado"}
        except MemoryConflictError:
            response = {"ok": False, "error": "conflict", "message": "Revision obsoleta"}
        except (ValueError, TypeError, KeyError, json.JSONDecodeError):
            response = {"ok": False, "error": "validation", "message": "Solicitud no valida"}
        except (OSError, RuntimeError, sqlite3.Error):
            response = {"ok": False, "error": "server", "message": "Error interno del servidor"}
        result = (json.dumps(response, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        if len(result) > MAX_RESPONSE:
            result = b'{"ok":false,"error":"validation","message":"Respuesta demasiado grande"}\n'
        try:
            self.wfile.write(result)
        except (BrokenPipeError, OSError):
            pass


class BrokerDaemon:
    """Sesiones de proyecto exclusivo y operaciones serializadas con revocacion.

    El servidor administrador requiere una clave separada; su socket no
    se publica en el MCP. El aislamiento fuerte requiere permisos OS y
    sandboxes: el proceso agente NO debe poder abrir SQLite ni admin.sock.
    """

    def __init__(self, db: str | Path, client_socket: str | Path, admin_socket: str | Path,
                 *, admin_key: str, client_gid: int | None = None,
                 cross_query_policy: CrossQueryPolicy | None = None):
        if not isinstance(admin_key, str) or len(admin_key) < 48:
            raise ValueError("Clave admin de 48 caracteres minimo obligatoria")
        self.db = Path(db).expanduser()
        self.client_socket = Path(client_socket)
        self.admin_socket = Path(admin_socket)
        if self.client_socket == self.admin_socket:
            raise ValueError("Sockets de datos y administracion distintos")
        if self.db.resolve() in (self.client_socket.resolve(), self.admin_socket.resolve()):
            raise ValueError("Base de datos y sockets deben ser diferentes")
        if client_gid is not None and (type(client_gid) is not int or client_gid < 0):
            raise ValueError("client_gid debe ser un GID valido")
        self.client_gid = client_gid
        self._admin_hash = hashlib.sha256(admin_key.encode()).digest()
        self._lock = threading.RLock()
        self._denials = DenialTrail()
        self._backups = Backups(self.db)
        self._sessions: dict[str, dict] = {}
        self._tokens: dict[bytes, str] = {}
        self._cross = CrossQueryQueue(cross_query_policy)
        self._reviews = approvals.Reviews(self._sessions, self.db, self._cross)
        self._owned_sockets: dict[Path, tuple[int, int]] = {}
        self._serving: set[_Server] = set()
        self._stopping = False
        self._stores: dict[tuple[str, str, str], MemoryStore] = {}
        self._servers: list[_Server] = []
        self._threads: list[threading.Thread] = []

    def start(self) -> None:
        if self._servers:
            raise RuntimeError("Broker ya iniciado")
        self._stopping = False
        self._instance_id = secrets.token_hex(16)
        paths = [self.client_socket, self.admin_socket]
        for p in paths:
            if p.exists() or p.is_symlink():
                raise FileExistsError(f"El socket ya existe: {p}")
            if p.parent.is_symlink():
                raise ValueError("Directorio de socket no puede ser enlace simbolico")
            p.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            if p.parent.stat().st_uid != os.geteuid():
                raise PermissionError("Directorio de socket no pertenece al broker")
            if stat.S_IMODE(p.parent.stat().st_mode) & 0o027:
                raise PermissionError("Directorio socket no puede ser escribible por grupo ni accesible por otros")
        # No abrir SQLite si la ruta permite suplantar o leer la base.
        if self.db.is_symlink() or self.db.parent.is_symlink():
            raise PermissionError("No se permiten enlaces simbolicos para SQLite")
        self.db.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        db_dir = self.db.parent.stat()
        if db_dir.st_uid != os.geteuid() or stat.S_IMODE(db_dir.st_mode) & 0o027:
            raise PermissionError("Directorio SQLite no protegido frente a otros usuarios")
        if self.db.exists():
            file_stat = self.db.stat()
            if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_nlink != 1:
                raise PermissionError("SQLite debe ser un archivo regular sin enlaces multiples")
            if file_stat.st_uid != os.geteuid() or stat.S_IMODE(file_stat.st_mode) & 0o077:
                raise PermissionError("Archivo SQLite no protegido; permisos requeridos 0600")
        if self.client_gid is not None:
            # Los directorios se preparan fuera del programa. No cambiar
            # permisos de carpetas arbitrarias del usuario.
            if not (stat.S_IMODE(self.client_socket.parent.stat().st_mode) & stat.S_IXGRP):
                raise PermissionError("Directorio cliente necesita permiso de paso para grupo")
        try:
            for path, is_admin in ((self.client_socket, False), (self.admin_socket, True)):
                server = _Server(str(path), _Handler, self, is_admin)
                self._servers.append(server)
                st = path.lstat()
                self._owned_sockets[path] = (st.st_dev, st.st_ino)
                if not is_admin and self.client_gid is not None:
                    os.chown(path, -1, self.client_gid)
                    os.chmod(path, 0o660)
                else:
                    os.chmod(path, 0o600)
            for server in self._servers:
                th = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05},
                                      name="symem-broker", daemon=True)
                th.start()
                self._serving.add(server)
                self._threads.append(th)
        except BaseException:
            self.stop()
            raise

    def stop(self) -> None:
        with self._lock:
            self._stopping = True
        for server in self._servers:
            if server in self._serving:
                server.shutdown()
            server.server_close()
        self._servers.clear()
        self._serving.clear()
        for th in self._threads:
            th.join(timeout=3)
        self._threads.clear()
        for path, identity in self._owned_sockets.items():
            try:
                st = path.lstat()
                if stat.S_ISSOCK(st.st_mode) and (st.st_dev, st.st_ino) == identity:
                    path.unlink()
            except FileNotFoundError:
                pass
        self._owned_sockets.clear()
        with self._lock:
            for store in self._stores.values():
                store.close()
            self._stores.clear()
            self._sessions.clear()
            self._reviews.prune()
            self._tokens.clear()
            self._cross.clear()

    def _prune_sessions(self) -> None:
        for session, grant in list(self._sessions.items()):
            if _expired(grant):
                self._tokens.pop(grant["token_hash"], None)
                del self._sessions[session]
        self._cross.prune(self._sessions)
        self._reviews.prune()

    def __enter__(self) -> "BrokerDaemon":
        self.start()
        return self

    def __exit__(self, *_args: object) -> None:
        self.stop()

    def _issue(self, session: str, client: str, space: str, project: str,
               rights: str, ttl_seconds: int, peer_uid: int | None = None) -> dict:
        policy = ConnectorPolicy.from_values(client, rights)
        session = _scope(session, "session")
        space = _scope(space, "space")
        project = _scope(project, "project")
        if type(ttl_seconds) is not int or not 30 <= ttl_seconds <= 86400:
            raise ValueError("ttl_seconds debe estar entre 30 y 86400")
        if peer_uid is None:
            peer_uid = os.geteuid()
        if type(peer_uid) is not int or not 0 <= peer_uid <= 2**32 - 1:
            raise ValueError("peer_uid debe ser UID valido del proceso cliente")
        self._prune_sessions()
        if session not in self._sessions and len(self._sessions) >= MAX_SESSIONS:
            raise ValueError("Session limit reached; revoke unused sessions")
        token = secrets.token_urlsafe(40)
        expires_at = time.time() + ttl_seconds
        previous = self._sessions.get(session)
        if previous is not None:
            self._cross.invalidate(session)
            self._tokens.pop(previous["token_hash"], None)
        token_hash = hashlib.sha256(token.encode()).digest()
        self._sessions[session] = {
            "token_hash": token_hash, "deadline": time.monotonic() + ttl_seconds,
            "client": policy.client, "rights": policy.rights, "space": space,
            "project": project, "expires_at": expires_at,
            "peer_uid": peer_uid,
        }
        self._tokens[token_hash] = session
        return {"session": session, "token": token, "client": client,
                "space": space, "project": project, "rights": sorted(policy.rights),
                "expires_at": int(expires_at), "peer_uid": peer_uid}

    def _admin(self, msg: dict) -> dict:
        auth = msg.get("admin_key")
        if not isinstance(auth, str) or not hmac.compare_digest(
                hashlib.sha256(auth.encode()).digest(), self._admin_hash):
            self._denials.record("admin_unauthorized",
                                 action=_audit_action(msg.get("action"), ADMIN_ACTIONS))
            raise PermissionError("No autorizado")
        action = msg.get("action")
        args = msg.get("args", {})
        if not isinstance(args, dict):
            raise ValueError("Args invalidos")
        with self._lock:
            if self._stopping:
                self._denials.record("broker_stopping",
                                     action=_audit_action(action, ADMIN_ACTIONS))
                raise PermissionError("Broker stopping")
            self._prune_sessions()
            if action in approvals.ADMIN:
                if set(msg) != {"admin_key", "action", "args"}:
                    raise ValueError("Invalid owner fields")
                return self._reviews.admin(action, args)
            if action in ("panel_connection", "panel_status", "panel_projects", "panel_memories", "panel_get", "panel_forget", "panel_backups", "panel_validity"):
                if set(msg) != {"admin_key", "action", "args"}:
                    raise ValueError("Solicitud de panel no valida")
                return self._panel(action, args)
            if action in ("cross_query_list", "cross_query_show", "cross_query_approve",
                          "cross_query_deny", "cross_query_cancel"):
                if set(msg) != {"admin_key", "action", "args"}:
                    raise ValueError("Invalid cross-query admin fields")
                result = self._cross.admin(action, args)
                if action in ("cross_query_list", "cross_query_show"):
                    self._enrich_cross_candidates(result)
                return result
            if action == "capabilities":
                if args or set(msg) != {"admin_key", "action", "args"}:
                    raise ValueError("Solicitud de capacidades no válida")
                return {"protocol": 1, "instance": self._instance_id, "desktop_build": BUILD,
                        # rc8 anuncia el rastro de denegaciones como capacidad
                        # aditiva: los clientes rc7 lo ignoran sin romperse.
                        "features": ["project-grants", "session-revocation",
                                     "peer-uid", "one-shot-cross-query",
                                     "multi-destination-cross-query", "denial-audit"],
                        "cross_query_mode": self._cross.policy.mode}
            if action == "grant":
                session = _scope(args["session"], "session")
                if session in self._sessions:
                    raise ValueError("La sesion ya tiene proyecto; use switch")
                return self._issue(session, args["client"], args["space"], args["project"],
                                   args["rights"], args.get("ttl_seconds", 1800),
                                   args.get("peer_uid"))
            if action == "switch":
                session = _scope(args["session"], "session")
                if session not in self._sessions:
                    raise ValueError("Sesion no registrada")
                # Validate all new inputs BEFORE revoking the old session.
                client, space, project = args["client"], args["space"], args["project"]
                rights, ttl = args["rights"], args.get("ttl_seconds", 1800)
                peer_uid = args.get("peer_uid")
                if peer_uid is not None and (type(peer_uid) is not int
                                             or not 0 <= peer_uid <= 2**32 - 1):
                    raise ValueError("peer_uid invalido")
                ConnectorPolicy.from_values(client, rights)
                _scope(space, "space"); _scope(project, "project")
                if type(ttl) is not int or not 30 <= ttl <= 86400:
                    raise ValueError("ttl_seconds invalido")
                # All data operations use this same lock. No old-token operation
                # can begin after this switch returns.
                return self._issue(session, client, space, project, rights, ttl, peer_uid)
            if action == "revoke":
                session = _scope(args["session"], "session")
                previous = self._sessions.pop(session, None)
                if previous is not None:
                    self._cross.invalidate(session)
                    self._tokens.pop(previous["token_hash"], None)
                if session.startswith("desktop-"):
                    from .general import mark_revoked
                    mark_revoked(self.db, session)
                return {"revoked": previous is not None}
            if action == "sessions":
                return [{"session": s, "client": g["client"], "space": g["space"],
                         "project": g["project"], "rights": sorted(g["rights"]),
                         "peer_uid": g["peer_uid"], "expires_at": int(g["expires_at"])}
                        for s, g in self._sessions.items() if not _expired(g)]
            if action == "denials":
                if set(msg) != {"admin_key", "action", "args"} or set(args) - {"limit"}:
                    raise ValueError("Solicitud de denegaciones no valida")
                limit = args.get("limit", 50)
                if type(limit) is not int or not 1 <= limit <= MAX_DENIALS:
                    raise ValueError("limit debe ser un entero entre 1 y 256")
                return self._denials.snapshot(limit)
            raise ValueError("Accion admin desconocida")

    def _enrich_cross_candidates(self, result) -> None:
        """Añade al propietario los destinos candidatos de una solicitud multi pendiente.

        Solo la vista administrativa (clave + UID del propietario) ve candidatos;
        la solicitud al agente nunca revela qué proyectos existen.
        """
        views = result if isinstance(result, list) else [result]
        for view in views:
            if (isinstance(view, dict) and view.get("kind") == "multi"
                    and view.get("state") == "pending"):
                view["candidate_projects"] = self._cross_candidates(view)

    def _cross_candidates(self, view: dict) -> list[str]:
        policy = self._cross.policy
        space, recipient = view["space"], view["recipient_project"]
        if policy.mode == "registered":
            return sorted(source for (s, r, source) in policy.allowed
                          if s == space and r == recipient)
        # owner-approved: el broker no conoce raíces; la base dice qué hay.
        try:
            rows = AdminReader(self.db).projects(offset=0, limit=100)
        except (OSError, RuntimeError, ValueError, sqlite3.Error):
            return []
        return sorted(row["project"] for row in rows
                      if row["space"] == space and row["project"] != recipient)

    def maintain_backups(self):
        with self._lock:
            if not self._stopping:
                try:
                    self._backups.tick()
                except (OSError, ValueError, RuntimeError, sqlite3.Error):
                    self._backups.failed = True

    def _panel(self, action: str, args: dict):
        # Called only by the authenticated admin channel, under the broker lock.
        if action == "panel_connection":
            if set(args) != {"session", "proof"}:
                raise ValueError("Invalid diagnostic fields")
            grant = self._sessions.get(args["session"])
            if (not grant or not connector_events.supported(args["session"], grant)
                    or grant["peer_uid"] != os.geteuid()
                    or not hmac.compare_digest(grant["token_hash"].hex(), args["proof"])):
                return None
            return dict(client=grant["client"], space=grant["space"], project=grant["project"],
                        rights=sorted(grant["rights"]), last=grant.get("desktop_last"))
        if action == "panel_status":
            if args:
                raise ValueError("Estado no admite argumentos")
            return {"version": 1}
        if action == "panel_validity":
            from .validity import manage
            return manage(self.db, **args)
        if action == "panel_backups":
            return self._backups.run(**args)
        reader = AdminReader(self.db)
        if action == "panel_projects":
            return reader.projects(**args)
        if action == "panel_memories":
            return reader.memories(**args)
        if action == "panel_get":
            return reader.memory(**args)
        if action != "panel_forget" or set(args) != {"space", "project", "uid", "expected_revision"}:
            raise ValueError("Se requieren alcance, identificador y revision")
        revision = args["expected_revision"]
        if type(revision) is not int or revision < 1:
            raise ValueError("Se requiere una revision positiva")
        space, project, uid = args["space"], args["project"], args["uid"]
        if reader.memory(space, project, uid) is None:
            return False
        # The existing transaction rechecks scope and revision and audits the
        # deletion. An absent project or record must never initialize an empty DB.
        with MemoryStore(self.db, space=space, project=project, actor="admin-panel") as store:
            return store.forget(uid, expected_revision=revision)

    def _client(self, msg: dict, *, peer_uid: int) -> Any:
        token = msg.get("token")
        action = msg.get("action")
        args = msg.get("args", {})
        if not isinstance(token, str) or not 32 <= len(token) <= 512 or not isinstance(args, dict):
            self._denials.record("credential_invalid",
                                 action=_audit_action(action), peer_uid=peer_uid)
            raise PermissionError("Credencial invalida")
        with self._lock:
            if self._stopping:
                self._denials.record("broker_stopping",
                                     action=_audit_action(action), peer_uid=peer_uid)
                raise PermissionError("Broker stopping")
            token_hash = hashlib.sha256(token.encode()).digest()
            session = self._tokens.get(token_hash)
            grant = self._sessions.get(session)
            if grant is not None and _expired(grant):
                # Retire an observed expiry irrevocably, even if the wall
                # clock later moves back before the monotonic deadline.
                self._tokens.pop(token_hash)
                del self._sessions[session]
                self._cross.invalidate(session)
                grant = None
            if grant is None:
                self._denials.record("session_invalid", action=_audit_action(action),
                                     session=session, peer_uid=peer_uid)
                raise PermissionError("Sesion revocada, desconocida o caducada")
            # Identificadores ya validados por el propietario; nunca entran
            # token, cuerpos ni consultas al rastro de denegaciones.
            scope = {"session": session, "client": grant["client"],
                     "space": grant["space"], "project": grant["project"],
                     "peer_uid": peer_uid}
            if peer_uid != grant["peer_uid"]:
                self._denials.record("peer_uid_mismatch",
                                     action=_audit_action(action), **scope)
                raise PermissionError("El UID del proceso no coincide con la sesion")
            if not isinstance(action, str) or action not in ALLOWED_ARGS:
                self._denials.record("action_not_allowed", **scope)
                raise PermissionError("Accion no permitida")
            if any(k in args for k in ("project", "space", "client", "rights", "source", "actor", "peer_uid")):
                self._denials.record("context_selection_forbidden",
                                     action=_audit_action(action), **scope)
                raise PermissionError("No se permite elegir contexto")
            if set(args) - ALLOWED_ARGS[action]:
                raise ValueError("Unknown operation fields")
            if action in ("update", "forget"):
                revision = args.get("expected_revision")
                if type(revision) is not int or revision < 1:
                    raise ValueError("A positive expected_revision is required")
            if action == "desktop_event":
                if (not connector_events.supported(session, grant)
                        or set(msg) != {"action", "token", "args"}
                        or not isinstance(args.get("tool"), str)
                        or args["tool"] not in connector_events.TOOLS
                        or args.get("status") not in connector_events.OUTCOMES):
                    raise ValueError("Invalid diagnostic event")
                grant["desktop_last"] = dict(tool=args["tool"], status=args["status"], at=int(time.time()))
                return True
            if action == "profile":
                profile = {k: (sorted(v) if isinstance(v, frozenset) else v)
                           for k, v in grant.items() if k in ("client", "space", "project", "rights", "expires_at")}
                profile["features"] = ["project-context"] if "read" in grant["rights"] else []
                if RIGHTS_BY_ACTION["update"] & grant["rights"]:
                    profile["features"].append(FEATURE_UPDATE_PRESERVE_TITLE)
                if connector_events.supported(session, grant):
                    profile["features"].append(connector_events.FEATURE)
                pair = self._reviews.links.get(session)
                if (pair is not None and pair.origin is grant
                        and self._sessions.get(pair.target) is pair.destination
                        and not _expired(pair.destination)):
                    profile["features"].append(approvals.FEATURE)
                    if pair.routing:
                        profile["linked_project"] = pair.destination["project"]
                        profile["features"].append(approvals.ROUTING)
                        if self._reviews.can_read(pair):
                            profile["features"].append(approvals.LINK_READ)
                return profile
            if action not in RIGHTS_BY_ACTION:
                self._denials.record("action_not_allowed",
                                     action=_audit_action(action), **scope)
                raise PermissionError("Accion no permitida")
            if not (RIGHTS_BY_ACTION[action] & grant["rights"]):
                self._denials.record("right_not_granted",
                                     action=_audit_action(action), **scope)
                raise PermissionError("Permiso no concedido")
            if action in approvals.DATA:
                if set(msg) != {"token", "action", "args"}:
                    raise ValueError("Invalid proposal fields")
                pair = self._reviews.links.get(session)
                if (pair is None or pair.origin is not grant
                        or self._sessions.get(pair.target) is not pair.destination
                        or _expired(pair.destination)):
                    self._reviews.links.pop(session, None)
                    self._reviews.pending.pop(session, None)
                    raise PermissionError("Vínculo de revisión no disponible")
                return self._reviews.client(session, action, args)
            if action in ("cross_query_request", "cross_query_request_multi",
                          "cross_query_collect"):
                # MQ-01: los rechazos de validación de la superficie de datos
                # (consulta multi y simple) dejan un rastro con motivo fijo. El
                # rastro solo recibe identificadores ya validados por el
                # propietario y el nombre de la acción; nunca el texto del
                # cliente, la consulta, los digests ni los cuerpos. Los
                # rechazos de validación del canal admin (propietario
                # autenticado) quedan fuera del anillo por diseño: este rastro
                # es el de denegaciones del cliente, no del administrador.
                if set(msg) != {"token", "action", "args"}:
                    self._denials.record("cross_query_invalid", action=action, **scope)
                    raise ValueError("Invalid cross-query fields")
                try:
                    if action == "cross_query_request":
                        # Reclaim queue capacity only for an authenticated request.
                        # Ordinary calls check just their own credential.
                        self._cross.prune(self._sessions)
                        return self._cross.create(session, grant, **args)
                    if action == "cross_query_request_multi":
                        self._cross.prune(self._sessions)
                        return self._cross.create_multi(session, grant, **args)
                    return self._cross.collect(
                        session, grant, args["request_id"],
                        lambda **options: read_approved_bodies(self.db, **options),
                    )
                except PermissionError:
                    self._denials.record("cross_query_denied", action=action, **scope)
                    raise
                except ValueError:
                    # Cola llena, consulta/sugerencias o identificadores no
                    # válidos: motivo fijo, sin el texto del cliente.
                    self._denials.record("cross_query_invalid", action=action, **scope)
                    raise
            space, project = grant["space"], grant["project"]
            if action == "workspace_handoff":
                from .workspace_handoff import authorize
                space, project = authorize(self.db, session, grant, args)
            key = (space, project, grant["client"])
            store = self._stores.get(key)
            if store is None:
                if len(self._stores) >= MAX_STORES:
                    oldest = next(iter(self._stores))
                    self._stores.pop(oldest).close()
                store = MemoryStore(self.db, space=space, project=project, actor=grant["client"])
                self._stores[key] = store
            else:
                # Touch entry to retain the most recently used connections.
                self._stores[key] = self._stores.pop(key)
            if action == "workspace_handoff":
                from .workspace_handoff import perform
                return perform(store, args["operation"], args["fields"])
            if action == "remember":
                saved = store.remember(**args, source="mcp:" + grant["client"])
                if "read" not in grant["rights"]:
                    return {"id": saved["memory"]["id"],
                            "revision": saved["memory"]["revision"],
                            "created": saved["created"]}
                return saved
            if action == "recall":
                return store.recall(**args)
            if action == "recent":
                return store.list_recent(**args)
            if action == "context":
                return store.project_context()
            if action == "get":
                return store.get(args["id"])
            if action == "update":
                if "expected_revision" not in args:
                    raise ValueError("Revision esperada obligatoria")
                # Normalize naming for MemoryStore.update.
                options = dict(args)
                uid = options.pop("id")
                updated = store.update(uid, **options)
                if updated and "read" not in grant["rights"]:
                    return {"id": updated["id"], "revision": updated["revision"]}
                return updated
            if action == "forget":
                if "expected_revision" not in args:
                    raise ValueError("Revision esperada obligatoria")
                return {"deleted": store.forget(args["id"],
                                                 expected_revision=args["expected_revision"])}
            if action == "audit":
                return store.audit(args["id"], limit=args.get("limit", 50))
            if action == "stats":
                return {k: v for k, v in store.stats().items() if k != "database"}
            raise ValueError("Operacion desconocida")


def admin_request(socket_path: str | Path, admin_key: str, action: str, **kwargs: Any) -> dict:
    return request(socket_path, {"admin_key": admin_key, "action": action, "args": kwargs})
