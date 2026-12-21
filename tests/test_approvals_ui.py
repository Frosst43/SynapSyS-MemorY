"""Exercise the actual review dialog against a private temporary broker."""
import importlib.util
import os
from pathlib import Path
import secrets
import tempfile
import time
import unittest

from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.broker import BrokerClient, BrokerDaemon, admin_request
from synapsys_memory.store import MemoryStore


@unittest.skipUnless(importlib.util.find_spec("PySide6") and os.getenv("WAYLAND_DISPLAY"),
                     "requires a Wayland desktop and PySide6")
class OwnerDialog(unittest.TestCase):
    def wait(self, check):
        until = time.monotonic() + 8
        while time.monotonic() < until:
            self.app.processEvents()
            if check():
                return
            time.sleep(.02)
        self.fail("Panel timeout")

    def test_owner_roundtrip(self):
        from PySide6.QtWidgets import QApplication, QPlainTextEdit
        from PySide6.QtGui import QPalette
        from synapsys_memory.admin_panel import AdminPanel, _apply_dark_theme
        from synapsys_memory.approval_dialog import ApprovalDialog
        self.app = QApplication.instance() or QApplication([])
        _apply_dark_theme(self.app)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db, data, admin = root/"test.db", root/"data.sock", root/"admin.sock"
            key = secrets.token_hex(32)
            keyfile = root/"key"
            keyfile.write_text(key)
            keyfile.chmod(0o600)
            with MemoryStore(db, space="demo", project="b") as store:
                store.remember("Original")
            with BrokerDaemon(db, data, admin, admin_key=key):
                def owner(op, **args):
                    return admin_request(admin, key, op, **args)
                a, b = [BrokerClient(data, owner("grant", session=p, client="ui-test",
                                    space="demo", project=p, rights="read")["token"]) for p in "ab"]
                owner("review_link", session="a", target_session="b")
                panel = AdminPanel(lambda: PanelClient(db, admin, keyfile))
                panel.show()
                try:
                    self.wait(lambda: panel.mode == "online")
                    for approve in (False, True):
                        task = a._op("propose", destination="b", operation="note", text="Review test")
                        self.wait(lambda: panel._approval and panel._approval.isVisible())
                        dialog = panel._approval
                        self.assertIsInstance(dialog, ApprovalDialog)
                        self.assertEqual(dialog.view["request_id"], task["request_id"])
                        self.assertEqual(dialog.findChild(QPlainTextEdit, "after").toPlainText(), "Review test")
                        self.assertTrue(dialog.cancel.isDefault())
                        self.assertFalse(dialog.allow.autoDefault())
                        self.assertLess(dialog.palette().color(QPalette.ColorRole.Window).lightness(), 55)
                        self.assertEqual(len(b.list_recent()), 1)
                        if approve:
                            dialog.allow.click()
                        else:
                            dialog.close()
                        self.wait(lambda: "review_decide" not in panel._latest)
                        result = a._op("proposal_poll", request_id=task["request_id"])
                        self.assertEqual(result["state"], "created" if approve else "cancelled")
                        self.assertEqual(len(b.list_recent()), 1 + int(approve))
                finally:
                    panel.close()
                    self.wait(lambda: not panel._thread.isRunning())
                    self.app.processEvents()
