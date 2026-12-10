"""Rastro acotado de denegaciones del broker, sin secretos.

Cada evento conserva solo identificadores ya validados por el propietario
(sesión, cliente, espacio, proyecto), la clase de motivo, el nombre de una
acción conocida y marcas de tiempo. Ningún token, clave administrativa,
cuerpo, consulta o digest entra en el rastro ni en su registro por stderr;
el WARNING sigue el precedente de ``cross_query._audit`` para que el
handler por defecto lo capture aunque el anfitrión no configure logging.

El rastro vive en memoria durante la vida del broker: un anillo de
``MAX_DENIALS`` entradas con fusión por ventana (límite de tasa), de modo
que un intento repetido no desborda la memoria ni el registro. Para
retención durable, el propietario conserva el stderr del servicio (p. ej.
``journalctl --user -u synapsys-memory-broker``). La consulta se hace por
el canal de administración (acción ``denials``), la CLI ``denials`` o
``PanelClient.denials()``.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import logging
import re
import threading
import time

MAX_DENIALS = 256
MERGE_WINDOW_SECONDS = 60.0
_MAX_KEYS = 8192
# Barrera de profundidad: los nombres de acción que llegan al rastro deben
# provenir de vocabularios conocidos (ALLOWED_ARGS en las llamadas del
# broker); esto evita que texto largo o libre del cliente se incruste.
_ACTION = re.compile(r"[a-z][a-z_]{0,31}")
_LOG = logging.getLogger(__name__)


def _identifier(value):
    # Solo identificadores cortos ya validados por el propietario; el texto
    # libre del agente nunca entra sin pasar por esta barrera.
    if not isinstance(value, str) or not value or len(value) > 96:
        return None
    return value


def _action(value):
    if not isinstance(value, str) or not _ACTION.fullmatch(value):
        return None
    return value


def _uid(value):
    if type(value) is not int or not 0 <= value <= 2**32 - 1:
        return None
    return value


def log_denial(reason, *, action=None, session=None, client=None,
               space=None, project=None, peer_uid=None, count=1) -> None:
    # WARNING ensures the stdlib's default stderr handler records these even
    # when the embedding program has no logging setup. No agent-supplied
    # data, secret, query, digest, body, or result enters this log.
    _LOG.warning(
        "denial reason=%s action=%s session=%s client=%s space=%s project=%s peer_uid=%s count=%d",
        reason, action or "-", session or "-", client or "-", space or "-",
        project or "-", peer_uid if peer_uid is not None else "-", count)


class DenialTrail:
    """Anillo acotado con fusión por ventana; seguro entre hilos del broker.

    ``record`` fusiona repeticiones de la misma clave dentro de la ventana
    (contador + marca de última vez) y emite como máximo una línea de
    registro por clave y ventana. ``snapshot`` devuelve las entradas más
    recientes primero, sin campos internos.
    """

    def __init__(self, capacity: int = MAX_DENIALS,
                 merge_window: float = MERGE_WINDOW_SECONDS):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("capacity debe ser un entero positivo")
        if not 0 < merge_window <= 3600:
            raise ValueError("merge_window debe estar entre 0 y 3600 segundos")
        self._capacity = capacity
        self._merge_window = merge_window
        self._entries: deque = deque(maxlen=capacity)
        self._by_key: dict = {}
        self._last_log: dict = {}
        self._lock = threading.Lock()

    @property
    def capacity(self) -> int:
        return self._capacity

    def record(self, reason, *, action=None, session=None, client=None,
               space=None, project=None, peer_uid=None) -> None:
        reason = _identifier(reason) or "other"
        action = _action(action)
        session = _identifier(session)
        client = _identifier(client)
        space = _identifier(space)
        project = _identifier(project)
        peer_uid = _uid(peer_uid)
        now = time.monotonic()
        moment = datetime.now(timezone.utc).isoformat(timespec="seconds")
        key = (reason, action, session, client, space, project, peer_uid)
        with self._lock:
            entry = self._by_key.get(key)
            if entry is not None and now - entry["_mono"] <= self._merge_window:
                entry["count"] += 1
                entry["last_seen_utc"] = moment
                entry["_mono"] = now
            else:
                if len(self._entries) == self._capacity:
                    old_key, old_entry = self._entries.popleft()
                    # Several time windows can retain entries for the same key.
                    if self._by_key.get(old_key) is old_entry:
                        del self._by_key[old_key]
                entry = {"first_seen_utc": moment, "last_seen_utc": moment,
                         "count": 1, "reason": reason, "action": action,
                         "session": session, "client": client, "space": space,
                         "project": project, "peer_uid": peer_uid,
                         "_mono": now}
                self._entries.append((key, entry))
                self._by_key[key] = entry
            logged = self._last_log.get(key)
            emit = logged is None or now - logged >= self._merge_window
            if emit:
                if len(self._last_log) >= _MAX_KEYS:
                    self._last_log.pop(next(iter(self._last_log)))
                self._last_log[key] = now
            count = entry["count"]
        if emit:
            log_denial(reason, action=action, session=session, client=client,
                       space=space, project=project, peer_uid=peer_uid,
                       count=count)

    def snapshot(self, limit: int = 50) -> dict:
        if type(limit) is not int or limit < 1:
            raise ValueError("limit debe ser un entero positivo")
        with self._lock:
            entries = [{field: value for field, value in item.items()
                        if not field.startswith("_")}
                       for _, item in reversed(self._entries)]
        return {"capacity": self._capacity, "stored": len(entries),
                "entries": entries[:limit]}
