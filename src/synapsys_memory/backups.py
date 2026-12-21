"""Private desktop snapshots. Only the authenticated owner socket may call this module."""
from contextlib import closing, contextmanager
import hashlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import time

from .secureio import canonical_path, _private_stat, _sqlite_directory, reserve_private
from .store import MemoryStore, SCHEMA_VERSION

KEEP = {"daily": 7, "manual": 5, "undo": 3, "install": 3}
NAME = re.compile(r"(\d{19})-(daily|manual|undo|install)-([a-f0-9]{64})\.sqlite3")
OLD_FIELDS = ("row_id,uid,space,project,kind,title,body,tags_json,source,importance,"
          "created_ms,updated_ms,expires_ms,fingerprint,revision")
OLD_SCHEMA = f"CREATE TABLE snapshot({OLD_FIELDS}, PRIMARY KEY(row_id), UNIQUE(uid))"
FIELDS = OLD_FIELDS + ",topic,standing,prior_expiry"
SCHEMA = f"CREATE TABLE snapshot({FIELDS}, PRIMARY KEY(row_id), UNIQUE(uid))"
INSERT = "(" + ",".join("?" for _ in FIELDS.split(",")) + ")"
DAY = 86400
RESERVE = 64 * 1024**2


def _sync(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _digest(path):
    _private_stat(path.lstat(), path=path)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _inspect(db):
    if (db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION
            or db.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL").fetchmany(2)
            not in ([(SCHEMA,)], [(OLD_SCHEMA,)])
            or db.execute("PRAGMA integrity_check(1)").fetchone() != ("ok",)):
        raise ValueError("Invalid snapshot")
    return db.execute("SELECT count(*) FROM snapshot").fetchone()[0]


@contextmanager
def _verified(path):
    match = NAME.fullmatch(path.name)
    if not match or _digest(path) != match[3]:
        raise ValueError("Invalid backup checksum")
    with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        yield db, _inspect(db)


def _room(root, size):
    if shutil.disk_usage(root).free < RESERVE + size:
        raise OSError("Insufficient disk space")


def _rows(db, table):
    cols = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
    fields = FIELDS if "standing" in cols else OLD_FIELDS + ",NULL,'active',NULL"
    return db.execute(f"SELECT {fields} FROM {table}")


def _apply(live, saved):
    # Rebuild the live FTS index through the normal triggers. Keep the local audit
    # trail and advance revisions so a pre-restore editor cannot overwrite a row.
    now = time.time_ns() // 1_000_000
    live.execute("""INSERT INTO memory_events(uid,space,project,action,revision,actor,occurred_ms)
                    SELECT uid,space,project,'delete',revision,'panel-restore',? FROM memories""", (now,))
    live.execute("DELETE FROM memories")
    live.execute("""CREATE TEMP TABLE restore_versions AS
                    SELECT uid,max(revision) AS rev FROM memory_events GROUP BY uid""")
    live.execute("CREATE UNIQUE INDEX restore_uid ON restore_versions(uid)")
    live.executemany(f"INSERT INTO memories({FIELDS}) VALUES {INSERT}",
                     _rows(saved, "snapshot"))
    live.execute("""UPDATE memories SET revision=max(revision,coalesce(
                    (SELECT rev FROM restore_versions WHERE uid=memories.uid),0))+1""")
    live.execute("""INSERT INTO memory_events(uid,space,project,action,revision,actor,occurred_ms)
                    SELECT uid,space,project,'create',revision,'panel-restore',? FROM memories""", (now,))
    from .validity import prepare
    prepare(live, now)
    live.execute("INSERT INTO memory_fts(memory_fts,rank) VALUES('integrity-check',1)")
    if live.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
        raise RuntimeError("Restore integrity failed")


class Backups:
    def __init__(self, path):
        self.db = Path(path).absolute()
        self.root = self.db.with_name(self.db.name + ".backups")
        self.flag = self.root / "daily.enabled"
        self.failed = False

    def _private(self, create=False):
        canonical_path(self.root)
        _sqlite_directory(self.root, create=create)
        info = self.root.stat()
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise PermissionError("Private backup directory required")

    def _enabled(self):
        try:
            _private_stat(self.flag.lstat(), path=self.flag)
        except FileNotFoundError:
            return False
        return True

    def _entries(self):
        for path in sorted(self.root.iterdir(), reverse=True):
            m = NAME.fullmatch(path.name)
            if m:
                info = path.lstat()
                _private_stat(info, path=path)
                yield dict(name=path.name, when=int(m[1]) / 1e9, kind=m[2], size=info.st_size)

    def _trim(self, kind, newest):
        kept = 1
        for item in self._entries():
            if item["kind"] == kind and item["name"] != newest:
                if kept >= KEEP[kind]:
                    (self.root / item["name"]).unlink()
                kept += 1
        _sync(self.root)

    def _copy(self, live, kind):
        if live.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise ValueError("Unsupported database")
        pages = live.execute("PRAGMA page_count").fetchone()[0]
        _room(self.root, pages * live.execute("PRAGMA page_size").fetchone()[0])
        with tempfile.TemporaryDirectory(dir=self.root, prefix=".writing-") as tmp:
            stage = reserve_private(Path(tmp) / "copy", exclusive=True)
            with closing(sqlite3.connect(stage)) as out:
                out.execute("PRAGMA synchronous=FULL")
                out.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
                out.execute(SCHEMA)
                out.executemany(f"INSERT INTO snapshot VALUES {INSERT}",
                                _rows(live, "memories"))
                out.commit()
                _inspect(out)
            name = f"{time.time_ns()}-{kind}-{_digest(stage)}.sqlite3"
            final = self.root / name
            os.link(stage, final)
            stage.unlink()
            _sync(self.root)
        with _verified(final):
            pass
        return name

    def _save(self, kind):
        if not self.db.exists():
            raise FileNotFoundError("No memory database")
        with MemoryStore(self.db) as store:
            name = self._copy(store._db, kind)
        self._trim(kind, name)
        return name

    def tick(self):
        """Called under the broker lock. No file creation until opt-in."""
        if not self.root.exists():
            return
        self._private()
        if not self._enabled() or not self.db.exists():
            return
        latest = next((x for x in self._entries() if x["kind"] == "daily"), None)
        if latest and 0 <= time.time() - latest["when"] < DAY:
            return
        self._save("daily")
        self.failed = False

    def run(self, command, **args):
        self._private(create=True)
        result = {}
        if command in ("verify", "restore") and set(args) == {"name"}:
            name = args["name"]
            if not isinstance(name, str) or not NAME.fullmatch(name):
                raise ValueError("Invalid backup name")
            path = self.root / name
            with _verified(path) as (saved, count):
                result["count"] = count
                if command == "restore":
                    _room(self.root, path.stat().st_size * 3)
                    with MemoryStore(self.db) as store, store._transaction():
                        undo = self._copy(store._db, "undo")
                        _apply(store._db, saved)
                    result["undo"] = undo
                    # A cleanup problem after COMMIT must not imply a failed restore.
                    try:
                        self._trim("undo", undo)
                    except (OSError, ValueError):
                        result["cleanup"] = False
        elif args:
            raise ValueError("Unexpected arguments")
        elif command == "create":
            result["created"] = self._save("manual")
        elif command == "enable":
            if not self._enabled():
                reserve_private(self.flag, exclusive=True)
                _sync(self.root)
            try:
                self.tick()
            except (OSError, ValueError, RuntimeError, sqlite3.Error):
                self.failed = True
        elif command == "disable":
            self.flag.unlink(missing_ok=True)
            _sync(self.root)
            self.failed = False
        elif command != "list":
            raise ValueError("Unknown backup action")
        return dict(result, enabled=self._enabled(), failed=self.failed,
                    items=list(self._entries())[:100], directory=str(self.root))
