"""Portable SQLite/CLI contracts and Windows-specific ACL checks on synthetic files."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory.secureio import canonical_path, read_private, reserve_private
from synapsys_memory.store import MemoryStore


class StorePortabilityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = self.root / "fixture.sqlite3"

    def test_cli_reopen_check_and_non_overwriting_backup(self):
        def cli(db, *args, ok=True):
            cmd = [sys.executable, "-m", "synapsys_memory", "--db", str(db),
                   "--space", "lab", "--project", "portable", *map(str, args)]
            result = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if ok:
                self.assertEqual(0, result.returncode, result.stderr)
                return json.loads(result.stdout)
            self.assertNotEqual(0, result.returncode)
        saved = cli(self.db, "remember", "Local lexical search", "--title", "Portable")["memory"]
        self.assertEqual(saved, cli(self.db, "get", saved["id"]))
        self.assertEqual(saved["id"], cli(self.db, "recall", "lexical")[0]["id"])
        self.assertTrue(cli(self.db, "check")["integrity_ok"])
        backup = self.root / "backup.sqlite3"
        cli(self.db, "backup", backup)
        cli(self.db, "backup", backup, ok=False)
        self.assertEqual(saved, cli(backup, "get", saved["id"]))

    def test_private_reader_preserves_bytes_and_checks_a_single_link(self):
        path = reserve_private(self.root / "fixture.bin")
        payload = b"abc\r\n\x1aend"
        path.write_bytes(payload)
        self.assertEqual(payload, read_private(path, limit=len(payload)))
        with self.assertRaises(ValueError):
            read_private(path, limit=len(payload) - 1)
        os.link(path, self.root / "other.bin")
        with self.assertRaises(ValueError):
            read_private(path, limit=len(payload))

    @unittest.skipIf(os.name == "nt", "POSIX directory modes")
    def test_shared_sqlite_directory_rejected_before_open_or_backup(self):
        shared = self.root / "shared"
        shared.mkdir(mode=0o700)
        existing = shared / "existing.db"
        with MemoryStore(existing) as store:
            store.remember("original fixture")
        baseline = {p.name: p.read_bytes() for p in shared.iterdir()}
        with MemoryStore(self.db) as store:
            store.remember("private fixture")
            for mode in (0o770, 0o707, 0o1777):
                with self.subTest(mode=oct(mode)):
                    shared.chmod(mode)
                    with self.assertRaises(ValueError):
                        MemoryStore(existing)
                    with self.assertRaises(ValueError):
                        MemoryStore(shared / "new.db")
                    with self.assertRaises(ValueError):
                        store.backup(shared / "backup.db")
                    self.assertEqual(baseline, {p.name: p.read_bytes() for p in shared.iterdir()})

    @unittest.skipIf(os.name == "nt", "POSIX directory modes")
    def test_public_ancestor_and_sticky_parent(self):
        # The public ancestor has no private search barrier above it in this fixture.
        with tempfile.TemporaryDirectory(dir=Path("/tmp").resolve()) as temp:
            self._check_public_ancestor(Path(temp))

    def _check_public_ancestor(self, root):
        root.chmod(0o755)
        shared = root / "shared"
        shared.mkdir()
        shared.chmod(0o777)
        db = shared / "private" / "nested" / "store.db"
        try:
            with self.assertRaises(ValueError):
                MemoryStore(db)
            self.assertEqual([], list(shared.iterdir()))
            shared.chmod(0o1777)
            with MemoryStore(db) as store:
                self.assertTrue(store.check_integrity())
            self.assertEqual(0o700, db.parent.stat().st_mode & 0o777)
            self.assertEqual(0o700, db.parent.parent.stat().st_mode & 0o777)
        finally:
            root.chmod(0o700)

    @unittest.skipIf(os.name == "nt", "POSIX directory owners")
    def test_other_owner_is_rejected_even_for_private_directory_mode(self):
        directory = self.root / "foreign"
        directory.mkdir(mode=0o700)
        real_lstat = Path.lstat

        def lstat(path):
            info = real_lstat(path)
            if path == directory:
                # Simulate another POSIX owner without requiring root to chown a file.
                return os.stat_result((*info[:4], os.geteuid() + 1, *info[5:]))
            return info

        with patch.object(Path, "lstat", lstat), self.assertRaises(ValueError):
            MemoryStore(directory / "new.db")
        self.assertEqual([], list(directory.iterdir()))

    @unittest.skipIf(os.name == "nt", "POSIX directory modes")
    def test_group_writable_ancestor_requires_owner_only_search_barrier(self):
        with tempfile.TemporaryDirectory(dir=Path("/tmp").resolve()) as temp:
            home = Path(temp)
            home.chmod(0o750)
            local = home / ".local"
            local.mkdir()
            local.chmod(0o775)
            db = local / "state" / "synapsys-memory" / "fixture.db"
            with patch.dict(os.environ, {"HOME": str(home)}):
                with self.assertRaises(ValueError):
                    MemoryStore(db)
                self.assertEqual([], list(local.iterdir()))
                home.chmod(0o700)
                with MemoryStore(db) as store:
                    self.assertTrue(store.check_integrity())

    @unittest.skipIf(os.name == "nt", "POSIX directory modes")
    def test_trusted_directories_and_private_search_barrier(self):
        build = self.root / "group-build"
        build.mkdir()
        build.chmod(0o775)
        private = build / "db"
        private.mkdir(mode=0o750)
        private.chmod(0o750)  # La umask del entorno no debe romper la premisa del fixture.
        with MemoryStore(private / "fixture.db") as store:
            store.remember("trusted location")
            backup = private / "backups" / "copy.db"
            store.backup(backup)
        with MemoryStore(backup) as copy:
            self.assertEqual(1, copy.stats()["count"])

    @unittest.skipUnless(os.name == "nt", "Windows DACL")
    def test_windows_rejects_shared_database_sidecar_and_backup_parent(self):
        def grant_everyone_read(path):
            subprocess.run(["icacls.exe", str(path), "/grant", "*S-1-1-0:(R)"],
                           check=True, capture_output=True)
        with MemoryStore(self.db) as store:
            store.remember("synthetic")
            directory = self.root / "shared"
            directory.mkdir(mode=0o700)
            grant_everyone_read(directory)
            with self.assertRaises(ValueError):
                store.backup(directory / "copy.db")
            self.assertFalse((directory / "copy.db").exists())
        sidecar = reserve_private(Path(str(self.db) + "-wal"))
        grant_everyone_read(sidecar)
        with self.assertRaises(ValueError):
            MemoryStore(self.db)
        sidecar.unlink()
        grant_everyone_read(self.db)
        with self.assertRaises(ValueError):
            MemoryStore(self.db)

    @unittest.skipUnless(os.name == "nt", "Windows path aliases")
    def test_windows_refuses_alternate_streams_and_device_names(self):
        for leaf in ("fixture.db:stream", "NUL", "COM1.txt"):
            with self.subTest(leaf=leaf), self.assertRaises(ValueError):
                canonical_path(self.root / leaf)
