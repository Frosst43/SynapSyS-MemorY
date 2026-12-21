"""Motor local, persistente y aislado de SynapSyS-MemorY.

Sin proveedores de IA, servicios de red ni dependencias de terceros.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import threading
import time
import unicodedata
from typing import Any
from uuid import uuid4
from contextlib import contextmanager, closing

from .secureio import canonical_path, reserve_private, _private_stat, _sqlite_directory, read_private, strict_json_loads

from . import validity

SCHEMA_VERSION = 2
# Vocabulario de sinónimos explícitos del propietario (sección 8.2 del relevo):
# archivo privado junto a la base, sin IA, aplicado de forma determinista al
# consultar. Términos normalizados (minúsculas, sin diacríticos) como el índice.
SYNONYMS_SUFFIX = ".sinonimos.json"
MAX_FTS_TERMS = 12
MAX_FTS_TERMS_WITH_SYNONYMS = 24
MAX_SYNONYM_GROUPS = 512
MAX_SYNONYM_TERMS_PER_GROUP = 32
MAX_SYNONYM_FILE_BYTES = 64 * 1024
_SYNONYM_TERM = re.compile(r"\w{1,40}", re.UNICODE)


class MemoryConflictError(RuntimeError):
    """Version del recuerdo cambiada desde la ultima lectura del cliente."""


KINDS = frozenset({"fact", "decision", "preference", "episode", "summary", "task"})
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,95}$")
_WORD = re.compile(r"\w+", flags=re.UNICODE)
_DEFAULT_DB = Path.home() / ".local" / "share" / "synapsys-memory" / "memory.sqlite3"
# Characters of body kept before a match when a recall excerpt must be trimmed.
_EXCERPT_CONTEXT = 160
# Code points offered to FTS5's highlight() as excerpt markers. Control
# characters come first; the private-use range extends the search so that a
# body already storing control characters cannot cost the batch its excerpts.
_MARKER_CODE_POINTS = tuple(range(0x01, 0x20)) + tuple(range(0xE000, 0xE080))


def _now_ms() -> int:
    return int(time.time() * 1000)


def _normalize_term(value: str) -> str:
    """Normaliza como el índice FTS5: minúsculas y sin diacríticos."""
    decomposed = unicodedata.normalize("NFD", value)
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.casefold()


def synonyms_path(db_path: str | Path) -> Path:
    return Path(str(Path(db_path)) + SYNONYMS_SUFFIX)


def load_synonyms(db_path: str | Path) -> dict[str, tuple[str, ...]]:
    """Carga el vocabulario de sinónimos privado junto a la base, si existe.

    Formato ``{"version": 1, "terminos": {"término": ["equivalente", ...]}}``.
    Los términos se normalizan (minúsculas, sin diacríticos) y se ordenan para
    que la expansión sea determinista. Un archivo inválido se rechaza por
    completo: el propietario corrige o retira el vocabulario. Sin archivo, la
    búsqueda funciona exactamente igual que sin esta función.
    """
    path = synonyms_path(db_path)
    if not path.exists() and not path.is_symlink():
        override = os.environ.get("SYMEM_SYNONYMS", "")
        if not override:
            return {}
        path = canonical_path(override)
    try:
        # MQ-02: parser estricto (rechaza claves JSON duplicadas y constantes no
        # finitas), igual que la política de consultas cruzadas; un archivo válido
        # se carga idéntico.
        data = strict_json_loads(read_private(path, limit=MAX_SYNONYM_FILE_BYTES))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or set(data) != {"version", "terminos"}:
        raise ValueError("El vocabulario de sinónimos debe tener version y terminos")
    if type(data["version"]) is not int or data["version"] != 1:
        raise ValueError("Versión de vocabulario de sinónimos no compatible")
    terminos = data["terminos"]
    if not isinstance(terminos, dict) or len(terminos) > MAX_SYNONYM_GROUPS:
        raise ValueError("Vocabulario de sinónimos demasiado grande o inválido")
    mapping: dict[str, set[str]] = {}
    for raw_term, raw_equivalents in terminos.items():
        if not _SYNONYM_TERM.fullmatch(raw_term):
            raise ValueError(f"Término de sinónimos inválido: {raw_term!r}")
        term = _normalize_term(raw_term)
        if not isinstance(raw_equivalents, list) or len(raw_equivalents) > MAX_SYNONYM_TERMS_PER_GROUP:
            raise ValueError(f"Grupo de sinónimos inválido para {raw_term!r}")
        equivalents = mapping.setdefault(term, set())
        for raw in raw_equivalents:
            if not _SYNONYM_TERM.fullmatch(raw):
                raise ValueError(f"Equivalente de sinónimo inválido: {raw!r}")
            normalized = _normalize_term(raw)
            if normalized != term:
                equivalents.add(normalized)
    return {term: tuple(sorted(equivalents)) for term, equivalents in mapping.items() if equivalents}


def expand_query_terms(terms: list[str], synonyms: dict[str, tuple[str, ...]]) -> list[str]:
    """Expande términos base con sus equivalentes, de forma determinista.

    Primero los términos base (como hoy, hasta ``MAX_FTS_TERMS``); después los
    equivalentes de cada término en orden alfabético, hasta
    ``MAX_FTS_TERMS_WITH_SYNONYMS`` en total. La búsqueda en el vocabulario
    normaliza el término (minúsculas, sin diacríticos) pero la consulta
    conserva la forma original para que FTS5 aplique su propio tokenizer. Sin
    vocabulario, la lista sale idéntica a la entrada.
    """
    base = list(dict.fromkeys(terms))[:MAX_FTS_TERMS]
    if not synonyms:
        return base
    expanded = list(base)
    seen = {_normalize_term(term) for term in base}
    for term in base:
        for equivalent in synonyms.get(_normalize_term(term), ()):
            if equivalent not in seen:
                seen.add(equivalent)
                expanded.append(equivalent)
    return expanded[:MAX_FTS_TERMS_WITH_SYNONYMS]


def _scope(value: str, name: str, *, optional: bool = False) -> str:
    if optional and value == "":
        return ""
    if not isinstance(value, str) or not _NAME.fullmatch(value):
        raise ValueError(f"{name} debe contener 1-96 caracteres alfanumericos, ., _, / o -")
    return value


def _text(value: str, name: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{name} debe ser texto")
    result = value.strip()
    if not result or len(result) > max_length:
        raise ValueError(f"{name} debe tener 1-{max_length} caracteres")
    return result


def _tags(tags: list[str] | None) -> list[str]:
    if tags is None:
        return []
    if not isinstance(tags, list) or len(tags) > 12:
        raise ValueError("tags debe ser una lista de hasta 12 etiquetas")
    result: list[str] = []
    for tag in tags:
        cleaned = _text(tag, "tag", 40).lower()
        if cleaned not in result:
            result.append(cleaned)
    return result


def _validate_limit(limit: int, max_value: int = 100) -> int:
    if type(limit) is not int or not 1 <= limit <= max_value:
        raise ValueError(f"limit debe estar entre 1 y {max_value}")
    return limit


def _expiry(ttl_days: int | None, now: int) -> int | None:
    if ttl_days is None:
        return None
    if type(ttl_days) is not int or not 1 <= ttl_days <= 3650:
        raise ValueError("ttl_days debe estar entre 1 y 3650")
    return now + ttl_days * 86_400_000


def _public(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["uid"],
        "space": row["space"],
        "project": row["project"],
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "tags": json.loads(row["tags_json"]),
        "source": row["source"],
        "importance": row["importance"],
        "revision": row["revision"],
        "created_ms": row["created_ms"],
        "updated_ms": row["updated_ms"],
        "expires_ms": row["expires_ms"],
    }


def _marker_pair(bodies: list[str]) -> tuple[str, str] | None:
    """Two distinct code points absent from every body, or None if none are free.

    Markers that occur in a body would make highlight()'s output ambiguous, so
    the search walks the candidate ranges instead of settling for a collision.
    A body could still hold every candidate; recall bounds the batch at 20
    bodies of 20000 characters, so the astral plane always has room left.
    """
    free: list[str] = []
    for code_point in _MARKER_CODE_POINTS:
        char = chr(code_point)
        if not any(char in body for body in bodies):
            free.append(char)
            if len(free) == 2:
                return free[0], free[1]
    present = {char for body in bodies for char in body}
    free = []
    for code_point in range(0x10000, 0x110000):
        char = chr(code_point)
        if char not in present:
            free.append(char)
            if len(free) == 2:
                return free[0], free[1]
    return None


def _matched_spans(marked: str, open_mark: str, close_mark: str) -> list[tuple[int, int]]:
    """Body offsets [start, end) of every span FTS5 marked, in document order.

    Markers never occur in the body, so skipping each marker while walking the
    marked text yields offsets that index the original body directly.
    """
    spans: list[tuple[int, int]] = []
    cursor = 0
    offset = 0
    while True:
        start = marked.find(open_mark, cursor)
        if start < 0:
            return spans
        end = marked.find(close_mark, start)
        if end < 0:
            return spans
        offset += start - cursor
        length = end - start - len(open_mark)
        spans.append((offset, offset + length))
        cursor = end + len(close_mark)
        offset += length


def _match_window(body: str, marked: str, open_mark: str, close_mark: str,
                  allowed: int) -> str | None:
    """Literal slice of `body` showing a match FTS5 indexed in it.

    `marked` is highlight() over the body column, using FTS5's own tokenizer,
    so case and diacritics are resolved exactly as the index resolved them.
    The marked text is trusted only when it round-trips to the literal `body`;
    a body highlight() cannot reproduce, or one with no indexed match, yields
    None and the caller keeps the beginning of the body. `allowed` must be
    smaller than len(body), which is the only case a trimmed excerpt reaches.
    """
    if marked.replace(open_mark, "").replace(close_mark, "") != body:
        return None
    spans = _matched_spans(marked, open_mark, close_mark)
    if not spans:
        return None
    start, end = spans[0]
    # An OR query can index a match too long for the budget. Showing only its
    # head would hide a later match that does fit, so prefer the first match
    # that fits whole and fall back to the first one when none does.
    for candidate_start, candidate_end in spans:
        if candidate_end - candidate_start <= allowed:
            start, end = candidate_start, candidate_end
            break
    # Prefer showing the whole match; spend what is left on leading context.
    lead = min(_EXCERPT_CONTEXT, start, max(0, allowed - (end - start)))
    window = max(0, min(start - lead, len(body) - allowed))
    return body[window:window + allowed]


def read_approved_bodies(path: str | Path, *, space: str, project: str,
                         query: str, limit: int) -> list[str]:
    """Trusted broker only, after consumption of the approved one-shot request.

    No schema creation, migration, write or audit-row mutation. SQLite's WAL
    machinery may access sidecars; the connection itself is strictly read-only.
    An uninitialized database is not created by this operation.
    """
    space = _scope(space, "space")
    project = _scope(project, "project")
    query = _text(query, "query", 500)
    _validate_limit(limit, 5)
    path = canonical_path(path)
    terms = expand_query_terms([word for word in _WORD.findall(query) if len(word) >= 2],
                               load_synonyms(path))
    if not terms:
        return []
    try:
        _sqlite_directory(path.parent, create=False)
        _private_stat(path.lstat(), path=path)
    except FileNotFoundError:
        return []
    for suffix in ("-wal", "-shm", "-journal"):
        try:
            sidecar = Path(str(path) + suffix)
            _private_stat(sidecar.lstat(), path=sidecar)
        except FileNotFoundError:
            pass
    # Find candidate rowids with FTS, then rank only live rows in this scope.
    # Neither global BM25 statistics nor a GROUP BY of all matches is needed.
    # Each placeholder below receives a quoted term, never SQL from the client.
    probe = "EXISTS (SELECT 1 FROM memory_fts WHERE rowid=m.row_id AND memory_fts MATCH ?)"
    matches = " + ".join([probe] * len(terms))
    phrases = ['"' + word + '"' for word in terms]  # _WORD yields only word characters.
    sql = f"""
        SELECT m.body, m.expires_ms FROM memory_fts
        JOIN memories AS m ON m.row_id=memory_fts.rowid
        WHERE memory_fts MATCH ? AND m.space=? AND m.project=?
          AND (m.expires_ms IS NULL OR m.expires_ms > ?)
        ORDER BY ({matches}) DESC, m.importance DESC, m.updated_ms DESC, m.row_id ASC
        LIMIT ?
    """
    deadline = time.monotonic() + 2.0
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
        db.row_factory = sqlite3.Row
        db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
        db.execute("PRAGMA query_only=ON")
        if (db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
                or not any(r[1] == "standing" for r in db.execute("PRAGMA table_info(memories)"))):
            raise RuntimeError("Initialize/migrate the database with normal broker operations first")
        params = (" OR ".join(phrases), space, project, _now_ms(), *phrases, limit)
        rows = db.execute(sql, params).fetchall()
    # SQLite's callback cannot interrupt every blocking operation. Refuse a
    # late result even when a short statement never invoked the callback.
    if time.monotonic() >= deadline:
        raise TimeoutError("Approved search timed out")
    finished_ms = _now_ms()
    return [row["body"][:2000] for row in rows
            if row["expires_ms"] is None or row["expires_ms"] > finished_ms]


class MemoryStore:
    """Almacen persistente. Cada instancia tiene un espacio y proyecto fijos.

    Para compartir recuerdos, varios conectores deben usar deliberadamente los
    mismos valores de space, project y database. No hay lecturas entre espacios.
    """

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        space: str = "personal",
        project: str = "",
        actor: str = "local",
    ) -> None:
        self.actor = _scope(actor, "actor")
        self.space = _scope(space, "space")
        self.project = _scope(project, "project", optional=True)
        self.path = Path(path or os.environ.get("SYMEM_DB", _DEFAULT_DB)).expanduser()
        if str(self.path) == ":memory:":
            raise ValueError("Se requiere una base persistente; use un archivo SQLite")
        self.path = reserve_private(self.path)
        # Vocabulario opcional del propietario; un archivo inválido se rechaza.
        self._synonimos = load_synonyms(self.path)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, timeout=5, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        try:
            with self._lock:
                version = int(self._db.execute("PRAGMA user_version").fetchone()[0])
                if version > SCHEMA_VERSION:
                    raise RuntimeError(f"Base version {version} mas nueva que el codigo {SCHEMA_VERSION}")
                self._db.execute("PRAGMA busy_timeout=5000")
                self._configure_wal()
                self._db.execute("PRAGMA synchronous=FULL")
                self._db.execute("PRAGMA secure_delete=ON")
                self._db.execute("PRAGMA foreign_keys=ON")
                # Schema DDL and revision marker commit atomically. Serialize
                # first-open migrations across processes before checking version.
                with self._transaction():
                    self._create_schema()
                    self._migrate()
                    validity.prepare(self._db, _now_ms())
        except BaseException:
            self._db.close()  # No filtrar descriptores si falla el inicio o migracion.
            raise

    def _configure_wal(self) -> None:
        # The first journal-mode switch may report SQLITE_BUSY even when the
        # connection busy timeout is set. Retry only this idempotent PRAGMA,
        # never replay application writes or failed migrations.
        deadline = time.monotonic() + 5.0
        while True:
            try:
                self._db.execute("PRAGMA journal_mode=WAL")
                return
            except sqlite3.OperationalError as exc:
                code = getattr(exc, "sqlite_errorcode", 0) & 0xff
                if code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)

    @contextmanager
    def _transaction(self):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._db.commit()
            except BaseException:
                self._db.rollback()
                raise

    def _create_schema(self) -> None:
        # executescript() would commit an outer transaction; execute complete
        # statements individually, including complete CREATE TRIGGER bodies.
        new_fts = self._db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='memory_fts'"
        ).fetchone() is None
        schema = """
                CREATE TABLE IF NOT EXISTS memories (
                    row_id INTEGER PRIMARY KEY,
                    uid TEXT NOT NULL UNIQUE,
                    space TEXT NOT NULL,
                    project TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    tags_json TEXT NOT NULL,
                    source TEXT NOT NULL,
                    importance INTEGER NOT NULL,
                    created_ms INTEGER NOT NULL,
                    updated_ms INTEGER NOT NULL,
                    expires_ms INTEGER,
                    fingerprint TEXT NOT NULL,
                    UNIQUE(space, project, fingerprint)
                );
                CREATE INDEX IF NOT EXISTS idx_memory_project_updated
                    ON memories(space, project, updated_ms DESC, row_id DESC);
                CREATE INDEX IF NOT EXISTS idx_memory_kind_updated
                    ON memories(space, project, kind, updated_ms DESC, row_id DESC);
                DROP INDEX IF EXISTS idx_memory_scope_time;
                DROP INDEX IF EXISTS idx_memory_scope_kind;
                CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                    title, body, tags_json,
                    content='memories', content_rowid='row_id',
                    tokenize='unicode61 remove_diacritics 2'
                );
                CREATE TRIGGER IF NOT EXISTS memory_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memory_fts(rowid, title, body, tags_json)
                    VALUES(new.row_id, new.title, new.body, new.tags_json);
                END;
                CREATE TRIGGER IF NOT EXISTS memory_ad AFTER DELETE ON memories BEGIN
                    INSERT INTO memory_fts(memory_fts, rowid, title, body, tags_json)
                    VALUES('delete', old.row_id, old.title, old.body, old.tags_json);
                END;
                CREATE TRIGGER IF NOT EXISTS memory_au AFTER UPDATE ON memories BEGIN
                    INSERT INTO memory_fts(memory_fts, rowid, title, body, tags_json)
                    VALUES('delete', old.row_id, old.title, old.body, old.tags_json);
                    INSERT INTO memory_fts(rowid, title, body, tags_json)
                    VALUES(new.row_id, new.title, new.body, new.tags_json);
                END;
            """
        statement = ""
        for line in schema.splitlines(keepends=True):
            statement += line
            if sqlite3.complete_statement(statement):
                self._db.execute(statement)
                statement = ""
        if new_fts:
            self._db.execute("INSERT INTO memory_fts(memory_fts) VALUES('rebuild')")


    def _migrate(self) -> None:
        """Actualizacion no destructiva v0.1 (user_version=0) -> v0.2.

        Mantiene las tablas y registros anteriores. Nuevos eventos auditables
        no incluyen el cuerpo, para no resucitar contenido tras un borrado.
        """
        version = int(self._db.execute("PRAGMA user_version").fetchone()[0])
        if version > SCHEMA_VERSION:
            raise RuntimeError(f"Base version {version} mas nueva que el codigo {SCHEMA_VERSION}")
        if version < 2:
            columns = {row[1] for row in self._db.execute("PRAGMA table_info(memories)")}
            if "revision" not in columns:
                self._db.execute("ALTER TABLE memories ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")
            self._db.execute("""
                CREATE TABLE IF NOT EXISTS memory_events (
                    event_id INTEGER PRIMARY KEY,
                    uid TEXT NOT NULL,
                    space TEXT NOT NULL,
                    project TEXT NOT NULL,
                    action TEXT NOT NULL CHECK(action IN ('create','update','delete')),
                    revision INTEGER NOT NULL,
                    actor TEXT NOT NULL,
                    occurred_ms INTEGER NOT NULL
                )
            """)
            self._db.execute("""
                CREATE INDEX IF NOT EXISTS idx_memory_events_scope
                ON memory_events(space, project, uid, event_id)
            """)
            self._db.execute("PRAGMA user_version=2")

    def _audit(self, uid: str, action: str, revision: int) -> None:
        self._db.execute("""
            INSERT INTO memory_events(uid, space, project, action, revision, actor, occurred_ms)
            VALUES(?,?,?,?,?,?,?)
        """, (uid, self.space, self.project, action, revision, self.actor, _now_ms()))

    def audit(self, uid: str, *, limit: int = 50) -> list[dict[str, Any]]:
        """Registro de cambios de una memoria; deliberadamente sin contenido."""
        uid = _text(uid, "id", 100)
        _validate_limit(limit)
        with self._lock:
            rows = self._db.execute("""
                SELECT uid, action, revision, actor, occurred_ms FROM memory_events
                WHERE uid=? AND space=? AND project=?
                ORDER BY event_id DESC LIMIT ?
            """, (uid, self.space, self.project, limit)).fetchall()
        return [dict(row) for row in rows]

    def check_integrity(self) -> bool:
        """Comprobacion basica de SQLite; no comprueba el indice FTS externo."""
        with self._lock:
            return self._db.execute("PRAGMA quick_check").fetchone()[0] == "ok"

    def __enter__(self) -> "MemoryStore":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _fingerprint(self, kind: str, title: str, body: str) -> str:
        payload = json.dumps([kind, title, body], ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def remember(
        self,
        body: str,
        *,
        title: str = "",
        kind: str = "fact",
        tags: list[str] | None = None,
        source: str = "manual",
        importance: int = 3,
        ttl_days: int | None = None,
    ) -> dict[str, Any]:
        body = _text(body, "body", 20_000)
        if not isinstance(title, str):
            raise ValueError("title debe ser texto")
        title = _text(title, "title", 160) if title.strip() else body[:100].splitlines()[0]
        source = _text(source, "source", 160)
        if kind not in KINDS:
            raise ValueError(f"kind debe ser uno de {sorted(KINDS)}")
        if type(importance) is not int or not 1 <= importance <= 5:
            raise ValueError("importance debe estar entre 1 y 5")
        normalized_tags = _tags(tags)
        topic = validity.topic(kind, title, normalized_tags)
        now = _now_ms()
        fingerprint = self._fingerprint(kind, title, body)
        uid = str(uuid4())
        with self._transaction():
            # Una expiracion no impide volver a guardar explicitamente el mismo dato.
            self._db.execute("""
                DELETE FROM memories WHERE space=? AND project=? AND fingerprint=?
                    AND standing='active' AND expires_ms IS NOT NULL AND expires_ms <= ?
            """, (self.space, self.project, fingerprint, now))
            if topic and topic != validity.HANDOFF:
                same = self._db.execute("""SELECT * FROM memories WHERE space=? AND project=?
                    AND topic=? AND body=? AND (standing<>'active' OR expires_ms IS NULL OR expires_ms>?)
                    ORDER BY (standing='active') DESC,row_id DESC LIMIT 1""",
                    (self.space, self.project, topic, body, now)).fetchone()
                if same:
                    return self._receipt(same, False)
            # INSERT OR IGNORE hace la deduplicacion atomica incluso entre procesos.
            cursor = self._db.execute("""
                INSERT OR IGNORE INTO memories(
                    uid, space, project, kind, title, body, tags_json, source,
                    importance, created_ms, updated_ms, expires_ms, fingerprint, topic
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                uid, self.space, self.project, kind, title, body,
                json.dumps(normalized_tags, ensure_ascii=False), source,
                importance, now, now, _expiry(ttl_days, now), fingerprint, topic,
            ))
            created = cursor.rowcount == 1
            if created:
                self._audit(uid, "create", 1)
                validity.reconcile(self._db, self.space, self.project, topic, now, newest=uid)
            row = self._db.execute(
                "SELECT * FROM memories WHERE space=? AND project=? AND fingerprint=?",
                (self.space, self.project, fingerprint),
            ).fetchone()
            return self._receipt(row, created)

    @staticmethod
    def _receipt(row, created):
        if row["standing"] != "active":
            return {"created": created, "current": False, "status": row["standing"],
                    "memory": {"id": row["uid"], "revision": row["revision"]},
                    "guidance": "Sin vigencia. No uses esta nota como decisión. Revisa Vigencia en el panel."}
        return {"created": created, "memory": _public(row)}

    def get(self, uid: str) -> dict[str, Any] | None:
        uid = _text(uid, "id", 100)
        with self._lock:
            row = self._db.execute("""
                SELECT * FROM memories
                WHERE uid=? AND space=? AND project=?
                  AND (expires_ms IS NULL OR expires_ms > ?)
            """, (uid, self.space, self.project, _now_ms())).fetchone()
            return _public(row) if row is not None else None

    def forget(self, uid: str, *, expected_revision: int | None = None) -> bool:
        uid = _text(uid, "id", 100)
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision < 1):
            raise ValueError("expected_revision debe ser un entero positivo")
        with self._transaction():
            # Expiry hides a record from retrieval, not from explicit erasure.
            row = self._db.execute(
                "SELECT * FROM memories WHERE uid=? AND space=? AND project=?",
                (uid, self.space, self.project),
            ).fetchone()
            current = _public(row) if row is not None else None
            if current is None:
                return False
            if expected_revision is not None and current["revision"] != expected_revision:
                raise MemoryConflictError("Revision distinta; recupera de nuevo el recuerdo")
            cursor = self._db.execute(
                "DELETE FROM memories WHERE uid=? AND space=? AND project=? AND revision=?",
                (uid, self.space, self.project, current["revision"]),
            )
            if cursor.rowcount == 1:
                self._audit(uid, "delete", current["revision"])
                return True
            raise MemoryConflictError("Cambio concurrente; reintenta tras recuperar")

    def update(
        self,
        uid: str,
        *,
        body: str,
        title: str | None = None,
        importance: int | None = None,
        tags: list[str] | None = None,
        expected_revision: int | None = None,
    ) -> dict[str, Any] | None:
        uid = _text(uid, "id", 100)
        body = _text(body, "body", 20_000)
        if title is not None:
            if not isinstance(title, str):
                raise ValueError("title debe ser texto")
            title = _text(title, "title", 160) if title.strip() else body[:100].splitlines()[0]
        if importance is not None and (type(importance) is not int or not 1 <= importance <= 5):
            raise ValueError("importance debe estar entre 1 y 5")
        if expected_revision is not None and (type(expected_revision) is not int or expected_revision < 1):
            raise ValueError("expected_revision debe ser un entero positivo")
        with self._transaction():
            current = self.get(uid)
            if current is None:
                return None
            if expected_revision is not None and current["revision"] != expected_revision:
                raise MemoryConflictError("Revision distinta; recupera de nuevo el recuerdo")
            if title is None:
                title = current["title"]
            tags_json = json.dumps(_tags(tags) if tags is not None else current["tags"], ensure_ascii=False)
            fingerprint = self._fingerprint(current["kind"], title, body)
            key = validity.topic(current["kind"], title, json.loads(tags_json))
            if key and key != validity.HANDOFF and self._db.execute("""
                    SELECT 1 FROM memories WHERE space=? AND project=? AND topic=? AND uid<>?
                    AND (standing='conflict' OR (standing='active' AND (expires_ms IS NULL OR expires_ms>?)))
                    LIMIT 1""", (self.space, self.project, key, uid, _now_ms())).fetchone():
                raise MemoryConflictError("Ya existe una alternativa para este título")
            try:
                self._db.execute("""
                    UPDATE memories SET body=?, title=?, tags_json=?, importance=?,
                        updated_ms=?, fingerprint=?, topic=?, revision=revision+1
                    WHERE uid=? AND space=? AND project=? AND revision=?
                """, (
                    body, title, tags_json,
                    current["importance"] if importance is None else importance,
                    max(_now_ms(), current["updated_ms"] + 1), fingerprint, key, uid, self.space, self.project,
                    current["revision"],
                ))
                if self._db.execute("SELECT changes()").fetchone()[0] != 1:
                    raise MemoryConflictError("Cambio concurrente; reintenta tras recuperar")
            except sqlite3.IntegrityError as error:
                raise ValueError("Ya existe una memoria identica en este espacio") from error
            self._audit(uid, "update", current["revision"] + 1)
            if key == validity.HANDOFF:
                validity.reconcile(self._db, self.space, self.project, key, _now_ms(), newest=uid)
            return self.get(uid)

    def list_recent(self, *, limit: int = 20, kind: str | None = None) -> list[dict[str, Any]]:
        _validate_limit(limit)
        if kind is not None and kind not in KINDS:
            raise ValueError("kind invalido")
        sql = """SELECT * FROM memories WHERE space=? AND project=?
                 AND (expires_ms IS NULL OR expires_ms > ?)"""
        params: list[Any] = [self.space, self.project, _now_ms()]
        if kind is not None:
            sql += " AND kind=?"
            params.append(kind)
        sql += " ORDER BY updated_ms DESC, row_id DESC LIMIT ?"
        params.append(limit)
        with self._lock:
            rows = self._db.execute(sql, params).fetchall()
        return [_public(row) for row in rows]

    def project_context(self) -> dict[str, list[dict[str, Any]]]:
        """A bounded, read-only view of the current project's saved work."""
        excerpt_chars = 400
        live = "FROM memories WHERE space=:space AND project=:project AND (expires_ms IS NULL OR expires_ms > :now)"
        newest = "ORDER BY updated_ms DESC, row_id DESC"
        # Pick row IDs first. One SQL statement gives every category the
        # same SQLite snapshot, even when another process updates a memory.
        with self._lock:
            rows = self._db.execute(f"""
                WITH summary AS (
                    SELECT row_id {live} AND kind='summary' {newest} LIMIT 1
                ), tasks AS (
                    SELECT row_id {live} AND kind='task' {newest} LIMIT 2
                ), decisions AS (
                    SELECT row_id {live} AND kind='decision' {newest} LIMIT 2
                ), continuity AS (
                    SELECT row_id, 0 AS section FROM summary
                    UNION ALL SELECT row_id, 1 FROM tasks
                    UNION ALL SELECT row_id, 2 FROM decisions
                ), fallback AS (
                    SELECT row_id {live} {newest} LIMIT 3
                ), selected AS (
                    SELECT row_id, section FROM continuity
                    UNION ALL SELECT row_id, 3 FROM fallback WHERE NOT EXISTS (SELECT 1 FROM continuity)
                )
                SELECT m.uid AS id, m.revision, m.kind, m.title,
                       substr(CAST(m.body AS BLOB), 1, :max_bytes) AS prefix,
                       length(CAST(m.body AS BLOB)) AS body_bytes, encoding
                FROM selected JOIN memories AS m USING (row_id) CROSS JOIN pragma_encoding
                ORDER BY selected.section, m.updated_ms DESC, m.row_id DESC
            """, {"space": self.space, "project": self.project, "now": _now_ms(),
                  "max_bytes": 4 * excerpt_chars}).fetchall()
        items = []
        for row in rows:
            # At most four bytes per character in SQLite's UTF encodings. Slicing bytes in SQL
            # also preserves embedded NULs; only a trailing partial code point
            # may need discarding before applying the character budget.
            excerpt = row["prefix"].decode(row["encoding"], errors="ignore")[:excerpt_chars]
            items.append({"id": row["id"], "revision": row["revision"], "kind": row["kind"],
                          "title": row["title"], "excerpt": excerpt,
                          "truncated": len(excerpt.encode(row["encoding"])) < row["body_bytes"]})
        return {"items": items}

    def recall(self, query: str, *, limit: int = 5, max_chars: int = 4000) -> list[dict[str, Any]]:
        query = _text(query, "query", 500)
        _validate_limit(limit, 20)
        if type(max_chars) is not int or not 100 <= max_chars <= 20_000:
            raise ValueError("max_chars debe estar entre 100 y 20000")
        terms = expand_query_terms([word for word in _WORD.findall(query) if len(word) >= 2],
                                   self._synonimos)
        if not terms:
            return []
        match = " OR ".join('"' + word.replace('"', '""') + '"' for word in terms)
        now = _now_ms()
        with self._lock:
            rows = self._db.execute("""
                SELECT m.*, bm25(memory_fts, 4.0, 1.0, 1.5) AS lexical_rank
                FROM memory_fts JOIN memories AS m ON m.row_id=memory_fts.rowid
                WHERE memory_fts MATCH ?
                  AND m.space=? AND m.project=?
                  AND (m.expires_ms IS NULL OR m.expires_ms > ?)
                ORDER BY lexical_rank ASC, m.row_id ASC
                LIMIT ?
            """, (match, self.space, self.project, now, max(40, limit * 5))).fetchall()
        candidates = []
        for rank, row in enumerate(rows):
            age_days = max(0.0, (now - row["updated_ms"]) / 86_400_000)
            # Relevancia lexica domina; actualidad e importancia resuelven cercanias.
            score = 2.0 / (1.0 + rank) + row["importance"] * 0.02 + 0.10 * math.exp(-age_days / 45)
            candidates.append((score, row))
        candidates.sort(key=lambda item: item[0], reverse=True)
        result: list[dict[str, Any]] = []
        # (row_id, entry, literal body, per-result budget) for trimmed bodies.
        trimmed: list[tuple[int, dict[str, Any], str, int]] = []
        remaining = max_chars
        for score, row in candidates[:limit]:
            if remaining <= 0:
                break
            entry = _public(row)
            original = entry["body"]
            allowed = min(2000, remaining)
            entry["body"] = original[:allowed]
            entry["truncated"] = len(original) > allowed
            entry["score"] = round(score, 4)
            result.append(entry)
            remaining -= len(entry["body"])
            if entry["truncated"]:
                trimmed.append((row["row_id"], entry, original, allowed))
        if trimmed:
            self._center_excerpts_on_matches(match, trimmed)
        return result

    def _center_excerpts_on_matches(self, match: str,
                                    trimmed: list[tuple[int, dict[str, Any], str, int]]) -> None:
        """Re-slice trimmed bodies around the match FTS5 indexed in each body.

        highlight() runs on the body column with the index's own tokenizer, so
        a match far into a long body still appears in the excerpt. Bodies whose
        hit came only from the title or the tags keep their beginning, and a
        body highlight() cannot reproduce byte for byte is left untouched.
        """
        markers = _marker_pair([body for _, _, body, _ in trimmed])
        if markers is None:
            return
        open_mark, close_mark = markers
        # Column 1 of memory_fts is the body; the row ids come from the ranked
        # query above, so no other space or project can leak into this read.
        placeholders = ",".join("?" * len(trimmed))
        with self._lock:
            rows = self._db.execute(f"""
                SELECT memory_fts.rowid AS row_id,
                       highlight(memory_fts, 1, ?, ?) AS marked
                FROM memory_fts
                WHERE memory_fts MATCH ? AND memory_fts.rowid IN ({placeholders})
            """, (open_mark, close_mark, match,
                  *(row_id for row_id, _, _, _ in trimmed))).fetchall()
        marked = {row["row_id"]: row["marked"] for row in rows}
        for row_id, entry, original, allowed in trimmed:
            text = marked.get(row_id)
            if text is None:
                continue
            window = _match_window(original, text, open_mark, close_mark, allowed)
            if window is not None:
                entry["body"] = window

    def stats(self) -> dict[str, Any]:
        now = _now_ms()
        with self._lock:
            rows = self._db.execute("""
                SELECT kind, COUNT(*) as n FROM memories
                WHERE space=? AND project=? AND (expires_ms IS NULL OR expires_ms>?)
                GROUP BY kind
            """, (self.space, self.project, now)).fetchall()
        per_kind = {row["kind"]: row["n"] for row in rows}
        return {
            "space": self.space, "project": self.project,
            "count": sum(per_kind.values()), "by_kind": per_kind,
            "database": str(self.path),
        }

    def backup(self, destination: str | Path) -> str:
        """Create a consistent, private, non-overwriting backup of the whole DB.

        This is a trusted local administrator operation, NOT a per-project
        export. It is deliberately never exposed by the client broker or MCP.
        """
        dest = Path(destination).expanduser()
        if dest.resolve() == self.path.resolve():
            raise ValueError("El destino del respaldo debe ser diferente de la base de datos")
        dest = reserve_private(dest, exclusive=True)
        identity = dest.stat()
        try:
            with self._lock, closing(sqlite3.connect(dest)) as target:
                target.execute("PRAGMA synchronous=FULL")
                self._db.backup(target)
                if target.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise RuntimeError("Backup integrity check failed")
        except BaseException:
            # Do not remove a destination replaced by another process.
            try:
                now = dest.lstat()
                if (now.st_dev, now.st_ino) == (identity.st_dev, identity.st_ino):
                    dest.unlink()
            except FileNotFoundError:
                pass
            raise
        return str(dest)
