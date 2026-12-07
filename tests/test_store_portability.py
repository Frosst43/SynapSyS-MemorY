"""Portable SQLite/CLI contracts and Windows-specific ACL checks on synthetic files."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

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
