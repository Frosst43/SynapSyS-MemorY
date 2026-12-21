"""Exercise package maintenance only with temporary homes and injected service operations."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from synapsys_memory import maintenance as m
from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.backups import Backups
from synapsys_memory.store import MemoryStore


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.home / "db"
        self.key = self.home / ".config/synapsys-memory/broker-admin.key"
        self.key.parent.mkdir(parents=True, mode=0o700)
        self.key.touch(mode=0o600)
        self.key.write_text("k"*60)
        self.client = PanelClient(self.db, self.home / "admin.sock", self.key)
        self.addCleanup(self.client.close)
        self.store = self.enterContext(MemoryStore(self.db, project="test"))
        self.uid = self.store.remember("archivo azul")["memory"]["id"]
        self.control = self.enterContext(patch.object(m, "_service"))
        self.delete = self.enterContext(patch.object(m, "_remove_package"))

    def test_existing_wal_is_copied_and_manual_backup_kept(self):
        b = Backups(self.db)
        saved = b.run("create")["created"]
        self.store.remember("nota en WAL")
        self.assertEqual(m._protect(self.client), 2)
        items = b.run("list")["items"]
        self.assertEqual(items[0]["kind"], "install")
        self.assertEqual(items[1]["name"], saved)
        self.store.forget(self.uid)
        b.run("restore", name=items[0]["name"])
        self.assertEqual(self.store.get(self.uid)["body"], "archivo azul")
        self.assertEqual(len(self.store.list_recent()), 2)

    def test_absent_or_future_database_not_initialized_or_migrated(self):
        self.client.db_path = self.home / "missing"
        self.assertRaises(m.MaintenanceError, m._protect, self.client)
        self.assertFalse(self.client.db_path.exists())
        self.client.db_path = self.db
        self.store._db.execute("PRAGMA user_version=65535")
        self.assertRaises(m.MaintenanceError, m._protect, self.client)
        self.assertEqual(self.store._db.execute("PRAGMA user_version").fetchone()[0], 65535)
        self.assertTrue(self.store.get(self.uid))

    def test_unmanaged_or_custom_unit_refused(self):
        self.assertRaises(m.MaintenanceError, m.manage, self.client, "remove")
        unit = m._unit(self.client)
        unit.parent.mkdir(parents=True)
        unit.touch(mode=0o600)
        unit.write_text("custom")
        with patch.object(m, "_unit_contents", return_value=b"standard"):
            self.assertRaises(m.MaintenanceError, m._check_service, self.client)
        self.assertEqual(unit.read_text(), "custom")
        self.control.assert_not_called()
        self.delete.assert_not_called()

    def test_active_links_block_removal(self):
        link = self.home / ".db.general-links" / ("b"*32)
        link.mkdir(parents=True, mode=0o700)
        link.parent.chmod(0o700)
        self.assertRaises(m.MaintenanceError, m._remove, self.client, True, False)
        self.assertTrue(link.exists())
        self.control.assert_not_called()
        self.delete.assert_not_called()

    def test_active_sessions_block_removal(self):
        with patch.object(self.client, "_rpc", return_value=[{}]):
            self.assertRaises(m.MaintenanceError, m._remove, self.client, True, True)
        self.control.assert_not_called()
        self.delete.assert_not_called()

    def test_cancelled_authorization_restores_state(self):
        self.delete.side_effect = m.MaintenanceError("cancelled")
        with patch.object(self.client, "_rpc", return_value=[]):
            self.assertRaises(m.MaintenanceError, m._remove, self.client, True, True)
        self.assertEqual([x.args[0] for x in self.control.call_args_list], ["stop","disable","enable","start"])
        self.assertFalse(m._marker(self.client).exists())
        self.assertTrue(self.store.get(self.uid))

    def test_unwritable_backup_stops_removal(self):
        with patch.object(m, "_protect", side_effect=OSError("disk full")):
            self.assertRaises(OSError, m._remove, self.client, False, False)
        self.delete.assert_not_called()
        self.control.assert_not_called()
        self.assertFalse(m._marker(self.client).exists())
        self.assertTrue(self.store.get(self.uid))

    def test_preserve_disabled_autostart_and_key(self):
        self.assertEqual(m._remove(self.client, False, False), 1)
        with patch.object(m, "_mode", return_value="registered"):
            self.assertEqual(m.reactivation(self.client), ("registered", False))
        self.control.assert_not_called()
        self.assertEqual(self.key.read_text(), "k"*60)
        self.assertTrue(self.store.get(self.uid))
        self.delete.assert_called_once_with()

    def test_unrelated_or_older_package_refused(self):
        p = self.home / "Memory.deb"
        p.touch()
        for details in ("unrelated all 8.2", "synapsys-memory all 1.0.0~rc14",
                        "synapsys-memory all "+m.DEB_VERSION, "synapsys-memory amd64 9.0"):
            with patch.object(m,"_output",return_value=details):
                self.assertRaises(m.MaintenanceError, m.candidate, p)
        with patch.object(m,"_output",return_value="synapsys-memory all 2.0.0"):
            self.assertEqual(m.candidate(p), "2.0.0")
        self.control.assert_not_called()
        self.delete.assert_not_called()
