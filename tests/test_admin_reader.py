"""Owner reader tests use only generated databases in private temporary directories."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import admin_reader
from synapsys_memory.admin_reader import AdminReader
from synapsys_memory.store import MemoryStore


class AdminReaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "fixture.sqlite3"

    def test_scoped_navigation_search_and_expiry(self):
        with MemoryStore(self.db, space="lab", project="A") as a:
            one = a.remember("A" * 300, title="Diagnóstico", tags=["término"])["memory"]
            two = a.remember("Prueba con 100% y _", title="Segunda")["memory"]
            with patch("synapsys_memory.store._now_ms", return_value=1000):
                a.remember("Fila expirada", ttl_days=1)
        with MemoryStore(self.db, space="lab", project="B") as b:
            foreign = b.remember("Fila de B")["memory"]
        r = AdminReader(self.db)
        self.assertEqual([{"space": "lab", "project": "B", "count": 1}], r.projects(offset=1, limit=1))
        self.assertEqual(2, r.projects()[0]["count"])
        self.assertEqual([two["id"], one["id"]], [e["id"] for e in r.memories("lab", "A")])
        self.assertEqual(one["id"], r.memories("lab", "A", offset=1, limit=1)[0]["id"])
        for term in ("DIAGNÓSTICO", "TÉRMINO"):
            item, = r.memories("lab", "A", query=term)
            self.assertEqual({"id", "title", "kind", "revision", "updated_ms", "preview"}, set(item))
            self.assertEqual("A" * 180, item["preview"])
        self.assertEqual([two["id"]], [e["id"] for e in r.memories("lab", "A", query="%")])
        self.assertEqual(one, r.memory("lab", "A", one["id"]))
        self.assertIsNone(r.memory("lab", "A", foreign["id"]))
        for kw in (dict(offset=-1), dict(limit=True), dict(limit=101), dict(query="x" * 501)):
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                r.memories("lab", "A", **kw)

    def test_missing_is_empty_and_never_initialized(self):
        for path in (self.db, self.root / "absent-parent" / "fixture.db"):
            with AdminReader.offline_snapshot(path) as offline:
                for reader in (AdminReader(path), offline):
                    self.assertEqual([], reader.projects())
                    self.assertEqual([], reader.memories("lab", ""))
                    self.assertIsNone(reader.memory("lab", "", "missing"))
            self.assertFalse(path.exists())
        self.assertEqual([], list(self.root.iterdir()))

    def test_offline_snapshot_includes_uncheckpointed_wal_and_never_touches_origin(self):
        with MemoryStore(self.db, space="lab", project="A") as store:
            store._db.execute("PRAGMA wal_autocheckpoint=0")
            store._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            saved = store.remember("Esta fila existe solo en WAL")["memory"]
            uri = self.db.as_uri() + "?mode=ro&immutable=1"
            with closing(sqlite3.connect(uri, uri=True)) as raw_main:
                self.assertEqual(0, raw_main.execute("SELECT COUNT(*) FROM memories").fetchone()[0])
            closed_image = self.root / "separate"
            closed_image.mkdir(mode=0o700)
            base = closed_image / "snapshot.sqlite3"
            # Simulate a stopped process leaving a WAL and no SHM. These are fixture copies.
            for src, dst in ((self.db, base), (Path(str(self.db) + "-wal"), Path(str(base) + "-wal"))):
                dst.write_bytes(src.read_bytes())
                dst.chmod(0o600)
            def image():
                return {p.name: (p.stat().st_ino, p.stat().st_mtime_ns, p.stat().st_ctime_ns,
                                 p.read_bytes()) for p in closed_image.iterdir()}
            before = image()
            with AdminReader.offline_snapshot(base) as reader:
                self.assertEqual(saved, reader.memory("lab", "A", saved["id"]))
                self.assertEqual([{"space": "lab", "project": "A", "count": 1}], reader.projects())
                detached = reader.path
                self.assertEqual(before, image())
            self.assertEqual(before, image())
            self.assertFalse(detached.exists())
            self.assertFalse(Path(str(base) + "-shm").exists())

    def test_legacy_revision_and_empty_project_without_migration(self):
        with MemoryStore(self.db, space="personal", project="") as s:
            saved = s.remember("Persistido por una versión anterior")["memory"]
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("ALTER TABLE memories DROP COLUMN revision")
            db.execute("PRAGMA user_version=0")
        with AdminReader.offline_snapshot(self.db) as r:
            self.assertEqual([{"space": "personal", "project": "", "count": 1}], r.projects())
            self.assertEqual(1, r.memories("personal", "")[0]["revision"])
            self.assertEqual(saved, r.memory("personal", "", saved["id"]))
        with closing(sqlite3.connect(self.db)) as check:
            self.assertEqual(0, check.execute("PRAGMA user_version").fetchone()[0])
            self.assertNotIn("revision", [c[1] for c in check.execute("PRAGMA table_info(memories)")])

    def test_unsafe_sidecars_journal_and_changed_source_refused(self):
        with MemoryStore(self.db) as store:
            store.remember("Dato sintético")
        journal = Path(str(self.db) + "-journal")
        journal.write_bytes(b"synthetic rollback journal")
        journal.chmod(0o600)
        with self.assertRaises(RuntimeError), AdminReader.offline_snapshot(self.db):
            pass
        journal.unlink()
        for suffix in ("-wal", "-shm", "-journal"):
            side = Path(str(self.db) + suffix)
            side.symlink_to(self.db)
            with self.subTest(suffix=suffix), self.assertRaises(ValueError), AdminReader.offline_snapshot(self.db):
                pass
            side.unlink()
        copy_file = admin_reader._copy_file
        def copy_then_change(src, dst, info):
            copy_file(src, dst, info)
            os.utime(src, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000))
        with patch.object(admin_reader, "_copy_file", side_effect=copy_then_change):
            with self.assertRaises(RuntimeError), AdminReader.offline_snapshot(self.db):
                pass
