"""Private, synthetic databases only."""
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import backups
from synapsys_memory.backups import Backups, KEEP
from synapsys_memory.broker import BrokerDaemon, BrokerClient
from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.store import MemoryStore, MemoryConflictError


class Snapshots(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.home / "db"
        self.b = Backups(self.path)
        self.m = self.enterContext(MemoryStore(self.path, project="a"))
        self.uid = self.m.remember("naranja", tags=["fruta"])["memory"]["id"]

    def test_roundtrip_all_projects_undo_search_and_stale_edits(self):
        second = self.enterContext(MemoryStore(self.path, space="other", project="b"))
        uid2 = second.remember("kiwi", ttl_days=3)["memory"]["id"]
        saved = self.b.run("create")["created"]
        self.assertEqual(self.b.run("verify", name=saved)["count"], 2)
        self.m.update(self.uid, body="pera")
        second.forget(uid2)
        second.remember("coco")
        result = self.b.run("restore", name=saved)
        self.assertEqual(self.m.recall("naranja")[0]["tags"], ["fruta"])
        self.assertEqual(self.m.recall("pera"), [])
        self.assertEqual(second.recall("kiwi")[0]["id"], uid2)
        self.assertEqual(self.m.get(uid2), None)
        self.assertEqual(second.recall("coco"), [])
        self.assertEqual(self.m.audit(self.uid)[0]["actor"], "panel-restore")
        self.assertRaises(MemoryConflictError, self.m.forget, self.uid, expected_revision=2)
        self.b.run("restore", name=result["undo"])
        self.assertEqual(self.m.get(self.uid)["body"], "pera")
        self.assertIsNone(second.get(uid2))
        self.assertEqual(second.recall("coco")[0]["body"], "coco")
        self.assertGreater(self.m.get(self.uid)["revision"], 3)

    def test_daily_restart_off_and_missed_intervals(self):
        self.b.tick()
        self.assertFalse(self.b.root.exists())
        state = self.b.run("enable")
        self.assertTrue(state["enabled"])
        other = Backups(self.path)
        other.tick()
        self.assertEqual(len(other.run("list")["items"]), 1)
        with patch.object(backups, "DAY", 0):
            other.tick()
            other.run("disable")
            other.tick()
        self.assertEqual(len(self.b.run("list")["items"]), 2)

    def test_wait_for_first_database_then_recover_missing_file(self):
        path = self.home / "missing"
        b = Backups(path)
        self.assertEqual(b.run("enable")["items"], [])
        self.assertFalse(path.exists())
        with MemoryStore(path) as m:
            m.remember("test")
        b.tick()
        saved = b.run("list")["items"][0]["name"]
        path.rename(self.home / "detached")
        b.run("restore", name=saved)
        with MemoryStore(path) as m:
            self.assertEqual(m.list_recent()[0]["body"], "test")

    def test_independent_retention(self):
        with patch.object(backups, "DAY", 0):
            self.b.run("enable")
            for _ in range(8):
                self.b.tick()
                self.b._save("install")
                manual = self.b.run("create")["created"]
                self.b.run("restore", name=manual)
        items = self.b.run("list")["items"]
        for kind, count in KEEP.items():
            self.assertEqual(sum(r["kind"] == kind for r in items), count)
        self.assertFalse(self.b.run("disable")["enabled"])

    def test_snapshot_contains_only_memories(self):
        self.m._db.execute("CREATE TABLE secrets(token TEXT)")
        self.m._db.execute("INSERT INTO secrets VALUES('never-copy-credential')")
        self.m._db.commit()
        (self.home / "admin.key").write_text("never-copy-credential")
        saved = self.b.root / self.b.run("create")["created"]
        self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.b.root.stat().st_mode & 0o777, 0o700)
        self.assertNotIn(b"never-copy-credential", saved.read_bytes())
        self.assertNotIn(b"memory_events", saved.read_bytes())

    def test_damage_after_verification_and_unsafe_paths(self):
        name = self.b.run("create")["created"]
        self.b.run("verify", name=name)
        self.m.remember("mango")
        p = self.b.root / name
        p.write_bytes(b"bad")
        self.assertRaises(ValueError, self.b.run, "restore", name=name)
        self.assertRaises(ValueError, self.b.run, "restore", name="../db")
        p.unlink()
        p.symlink_to(self.path)
        self.assertRaises(ValueError, self.b.run, "verify", name=name)
        self.assertEqual(len(self.m.list_recent()), 2)
        self.assertFalse(list(self.b.root.glob("*-undo-*")))

    def test_directory_permissions_and_symlinks(self):
        self.b.root.symlink_to(self.home, target_is_directory=True)
        self.assertRaises(ValueError, self.b.run, "create")
        self.b.root.unlink()
        self.b.root.mkdir()
        self.b.root.chmod(0o755)
        self.assertRaises(PermissionError, self.b.run, "enable")

    def test_disk_reserve_undo_failure_and_rollback(self):
        name = self.b.run("create")["created"]
        self.m.remember("mango")
        with patch.object(backups, "RESERVE", 2**62):
            self.assertRaises(OSError, self.b.run, "create")
            self.assertRaises(OSError, self.b.run, "restore", name=name)
        with patch.object(self.b, "_copy", side_effect=OSError("disk full")):
            self.assertRaises(OSError, self.b.run, "restore", name=name)
        def fail(live, saved):
            live.execute("DELETE FROM memories")
            raise sqlite3.OperationalError("disk full")
        with patch.object(backups, "_apply", fail):
            self.assertRaises(sqlite3.OperationalError, self.b.run, "restore", name=name)
        self.assertEqual(len(self.m.list_recent()), 2)
        self.assertTrue(self.m.recall("mango"))
        self.assertEqual(self.b.run("verify", name=name)["count"], 1)

    def test_interrupted_write_before_publication(self):
        with patch.object(backups, "_inspect", side_effect=sqlite3.OperationalError("disk full")):
            self.assertRaises(sqlite3.Error, self.b.run, "create")
        self.assertEqual(list(self.b.root.iterdir()), [])

    def test_only_authenticated_admin_and_failed_tick_recovers(self):
        admin, data = self.home / "a", self.home / "s"
        key = self.home / "key"
        key.write_text("x" * 60)
        key.chmod(0o600)
        daemon = self.enterContext(BrokerDaemon(self.path, data, admin, admin_key=key.read_text()))
        owner = PanelClient(self.path, admin, key)
        self.addCleanup(owner.close)
        self.assertRaises(PermissionError, owner.backups, "list")
        self.assertEqual(owner.refresh(), "online")
        self.assertEqual(len(owner.backups("enable")["items"]), 1)
        r = owner._rpc("grant", session="test", client="cli", space="personal", project="a",
                       rights="read,write", ttl_seconds=300)
        client = BrokerClient(data, r["token"])
        self.assertRaises((PermissionError, ValueError), client._op, "panel_backups", command="create")
        with patch.object(backups, "DAY", 0):
            with patch.object(backups, "RESERVE", 2**62):
                daemon.maintain_backups()
                self.assertTrue(owner.backups("list")["failed"])
            daemon.maintain_backups()
            self.assertFalse(owner.backups("list")["failed"])
        self.assertEqual(client.get(self.uid)["body"], "naranja")
