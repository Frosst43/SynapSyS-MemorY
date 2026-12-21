"""Exercise the actual Linux panel and one-profile workflow on a native desktop."""
import importlib.util
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from synapsys_memory.admin_panel_client import PanelClient
from synapsys_memory.broker import BrokerDaemon, admin_request


@unittest.skipUnless(os.getenv("WAYLAND_DISPLAY") and importlib.util.find_spec("PySide6")
                     and importlib.util.find_spec("yaml"), "Requires native Wayland and the panel extra")
class Wizard(unittest.TestCase):
    def test_single_profile(self):
        from PySide6.QtWidgets import QApplication
        from PySide6.QtGui import QPalette
        from synapsys_memory.admin_panel import AdminPanel, _apply_dark_theme
        app = QApplication.instance() or QApplication([])
        _apply_dark_theme(app)

        def wait(predicate):
            end = time.monotonic() + 6
            while time.monotonic() < end:
                app.processEvents()
                if predicate():
                    return
                time.sleep(.02)
            self.fail("Panel timeout")

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            profile = root / "client"
            profile.mkdir(mode=0o700)
            db, data, admin = root / "db", root / "data.sock", root / "admin.sock"
            key = root / "key"
            key.write_text("x" * 64)
            key.chmod(0o600)
            with BrokerDaemon(db, data, admin, admin_key=key.read_text()), patch(
                    "synapsys_memory.desktop_links._entry", return_value=Path("/usr/bin/true")):
                panel = AdminPanel(lambda: PanelClient(db, admin, key), poll_ms=0)
                panel.show()
                try:
                    wait(lambda: panel.mode == "online")
                    panel.tabs.setCurrentWidget(panel.connections)
                    ui = panel.connections
                    wait(lambda: not ui.pending)
                    self.assertLess(ui.palette().color(QPalette.ColorRole.Window).lightness(), 55)
                    ui.new.click()
                    ui.client.setCurrentIndex(ui.client.findData("opencode"))
                    ui.next.click()
                    self.assertFalse(ui.groups[1].isVisible())
                    ui.review.click()
                    self.assertTrue(ui.message.text())
                    ui.names[0].setText("atlas")
                    ui.paths[0].setText(str(profile))
                    ui.review.click()
                    wait(lambda: not ui.pending)
                    self.assertEqual(ui.stack.currentIndex(), 3)
                    self.assertEqual(admin_request(admin, key.read_text(), "sessions"), [])
                    self.assertFalse((profile / "opencode.json").exists())
                    ui.apply.click()
                    wait(lambda: not ui.pending)
                    self.assertEqual(ui.stack.currentIndex(), 4)
                    ui.finish.click()
                    wait(lambda: not ui.pending)
                    self.assertTrue(ui.entries[0]["active"])
                    with patch.object(panel, "_confirm", return_value=False):
                        ui.remove.click()
                    self.assertTrue((profile / "opencode.json").exists())
                    with patch.object(panel, "_confirm", return_value=True):
                        ui.remove.click()
                    wait(lambda: not ui.pending)
                    self.assertEqual(ui.entries, [])
                    self.assertFalse((profile / "opencode.json").exists())
                    self.assertEqual(admin_request(admin, key.read_text(), "sessions"), [])
                finally:
                    panel.close()
                    wait(lambda: not panel._thread.isRunning())
                    app.processEvents()
