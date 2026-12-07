"""Owner-only, read-only views of active memories, including a detached offline snapshot."""

from contextlib import closing, contextmanager
import os
from pathlib import Path
import sqlite3
import stat
from tempfile import TemporaryDirectory
import time

from .secureio import _private_stat, canonical_path
from .store import SCHEMA_VERSION, _now_ms, _public, _scope, _text, _validate_limit


def _fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _source_files(path):
    """Check all SQLite paths, including sidecars that the offline reader never opens."""
    try:
        directory = path.parent.stat()
    except FileNotFoundError:
        return {}
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
            or stat.S_IMODE(directory.st_mode) & 0o027):
        raise PermissionError("Directorio de memoria no privado")
    files = {}
    for suffix in ("", "-wal", "-shm", "-journal"):
        try:
            info = Path(str(path) + suffix).lstat()
        except FileNotFoundError:
            continue
        _private_stat(info)
        files[suffix] = info
    if files and "" not in files:
        raise RuntimeError("SQLite incompleta: falta el archivo principal")
    return files


def _copy_file(src, dest, expected):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_NOATIME", 0)
    with os.fdopen(os.open(src, flags), "rb") as reader:
        info = os.fstat(reader.fileno())
        _private_stat(info)
        if _fingerprint(info) != _fingerprint(expected):
            raise RuntimeError("La base ha cambiado; repite la lectura")
        with os.fdopen(os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as writer:
            remaining = info.st_size
            while remaining:
                chunk = reader.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise RuntimeError("La base ha cambiado; repite la lectura")
                writer.write(chunk)
                remaining -= len(chunk)
        if _fingerprint(os.fstat(reader.fileno())) != _fingerprint(expected):
            raise RuntimeError("La base ha cambiado; repite la lectura")


def _page(offset, limit):
    _validate_limit(limit, 100)
    if type(offset) is not int or not 0 <= offset < 2**63:
        raise ValueError("Desplazamiento de página no válido")


class AdminReader:
    """For the owner's authenticated administration channel, never a data-client tool."""

    def __init__(self, path):
        self.path = canonical_path(path)

    @classmethod
    @contextmanager
    def offline_snapshot(cls, path):
        """Read ordinary files only on the source. SQLite builds its WAL index on the copy."""
        source = canonical_path(path)
        with TemporaryDirectory(prefix="synapsys-admin-") as directory:
            copy = Path(directory) / "memory.sqlite3"
            before = _source_files(source)
            if "-journal" in before and before["-journal"].st_size:
                raise RuntimeError("Existe un journal de rollback; la instantánea no es segura")
            for suffix in ("", "-wal"):
                if suffix in before:
                    _copy_file(Path(str(source) + suffix), Path(str(copy) + suffix), before[suffix])
            after = _source_files(canonical_path(source))
            # The WAL index is deliberately discarded. A change to its contents
            # alone can be a reader updating its read mark without changing data.
            for suffix in ("", "-wal", "-journal"):
                if ((suffix in before) != (suffix in after)
                        or (suffix in before and _fingerprint(before[suffix]) != _fingerprint(after[suffix]))):
                    raise RuntimeError("La base ha cambiado; repite la lectura")
            yield cls(copy)

    @contextmanager
    def _connection(self):
        path = canonical_path(self.path)
        if not _source_files(path):
            yield None
            return
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            deadline = time.monotonic() + 2
            db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 5000)
            if db.execute("PRAGMA user_version").fetchone()[0] > SCHEMA_VERSION:
                raise RuntimeError("Esta versión de la base requiere una versión más reciente del lector")
            db.create_function("panel_casefold", 1, str.casefold, deterministic=True)
            yield db

    def projects(self, offset=0, limit=100):
        _page(offset, limit)
        with self._connection() as db:
            if db is None:
                return []
            rows = db.execute("""
                SELECT space, project, COUNT(*) AS count FROM memories
                WHERE expires_ms IS NULL OR expires_ms > ?
                GROUP BY space, project ORDER BY space, project LIMIT ? OFFSET ?
            """, (_now_ms(), limit, offset))
            return [dict(row) for row in rows]

    def memories(self, space, project, query="", offset=0, limit=50):
        _scope(space, "space")
        _scope(project, "project", optional=True)
        _page(offset, limit)
        if not isinstance(query, str) or len(query) > 500:
            raise ValueError("El filtro admite hasta 500 caracteres")
        term = query.strip().casefold()
        with self._connection() as db:
            if db is None:
                return []
            # v0.1 rows predate the revision column. Migration would give them revision 1.
            revision = self._revision(db)
            sql = f"""
                SELECT uid AS id, title, substr(body, 1, 180) AS preview, kind,
                       {revision} AS revision, updated_ms FROM memories
                WHERE space=? AND project=? AND (expires_ms IS NULL OR expires_ms > ?)
            """
            params = [space, project, _now_ms()]
            if term:
                sql += """ AND (instr(panel_casefold(title), ?) OR instr(panel_casefold(body), ?)
                           OR instr(panel_casefold(tags_json), ?))"""
                params.extend((term, term, term))
            sql += " ORDER BY updated_ms DESC, row_id DESC LIMIT ? OFFSET ?"
            return [dict(row) for row in db.execute(sql, [*params, limit, offset])]

    @staticmethod
    def _revision(db):
        columns = {row["name"] for row in db.execute("PRAGMA table_info(memories)")}
        return "revision" if "revision" in columns else "1"

    def memory(self, space, project, uid):
        _scope(space, "space")
        _scope(project, "project", optional=True)
        uid = _text(uid, "id", 100)
        with self._connection() as db:
            if db is None:
                return None
            row = db.execute("""
                SELECT * FROM memories WHERE space=? AND project=? AND uid=?
                AND (expires_ms IS NULL OR expires_ms > ?)
            """, (space, project, uid, _now_ms())).fetchone()
            if row is None:
                return None
            record = dict(row)
            record.setdefault("revision", 1)
            return _public(record)
