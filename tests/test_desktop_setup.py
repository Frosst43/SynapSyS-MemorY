"""First-run setup, retries and preservation of an existing installation."""

import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch


QT = sys.platform == "linux" and importlib.util.find_spec("PySide6") is not None
if QT:
    from PySide6.QtWidgets import QApplication, QDialog
    from synapsys_memory import setup_wizard


@unittest.skipUnless(QT, "requiere Linux y el extra panel")
class DesktopSetupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["desktop-setup-test"])

    def wait_for(self, condition):
        until = time.monotonic() + 5
        while not condition():
            self.app.processEvents()
            if time.monotonic() > until:
                self.fail("El asistente no completó la operación")
            time.sleep(0.005)

    def test_existing_database_and_key_open_panel_without_configuration(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            client = Mock(db_path=root / "memory.sqlite3", admin_key_file=root / "owner.key")
            with patch.object(setup_wizard.PanelClient, "default", return_value=client):
                self.assertTrue(setup_wizard.needs_setup())
                client.db_path.touch()
                self.assertTrue(setup_wizard.needs_setup())
                client.admin_key_file.touch()
                self.assertFalse(setup_wizard.needs_setup())

    def test_start_then_authenticate_before_enabling_autostart(self):
        events = []
        client = Mock()
        client._try_online.side_effect = lambda: events.append("authenticate") or True
        with (patch.object(setup_wizard, "prepare", side_effect=lambda mode: events.append(mode)),
              patch.object(setup_wizard, "_systemctl", side_effect=events.append),
              patch.object(setup_wizard.PanelClient, "default", return_value=client),
              patch.object(setup_wizard.os, "geteuid", return_value=1000)):
            setup_wizard.configure_service("owner-approved", True, Mock())
        self.assertEqual(["owner-approved", "daemon-reload", "start", "authenticate", "enable"], events)

    def test_preexisting_unit_conflict_never_starts_or_changes_a_service(self):
        with (patch.object(setup_wizard, "prepare", side_effect=ValueError("Unidad diferente")),
              patch.object(setup_wizard, "_systemctl") as control,
              patch.object(setup_wizard.os, "geteuid", return_value=1000)):
            with self.assertRaisesRegex(ValueError, "Unidad diferente"):
                setup_wizard.configure_service("owner-approved", True, Mock())
        control.assert_not_called()

    def test_new_database_is_initialized_before_the_service_starts(self):
        from synapsys_memory.store import MemoryStore

        if os.geteuid() == 0:
            self.skipTest("El primer arranque requiere una sesión de usuario")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "memory.sqlite3"
            client = Mock(db_path=path)
            client._try_online.return_value = True
            def control(action):
                if action == "start":
                    with MemoryStore(path) as store:
                        self.assertTrue(store.check_integrity())
            with (patch.object(setup_wizard, "prepare"),
                  patch.object(setup_wizard, "_systemctl", side_effect=control),
                  patch.object(setup_wizard.PanelClient, "default", return_value=client)):
                setup_wizard.configure_service("owner-approved", True, Mock())
            self.assertTrue(path.is_file())

    def test_failed_authentication_does_not_enable_autostart(self):
        client = Mock()
        client._try_online.side_effect = PermissionError("Clave diferente")
        with (patch.object(setup_wizard, "prepare"),
              patch.object(setup_wizard, "_systemctl") as control,
              patch.object(setup_wizard.PanelClient, "default", return_value=client),
              patch.object(setup_wizard.os, "geteuid", return_value=1000)):
            with self.assertRaises(PermissionError):
                setup_wizard.configure_service("registered", True, Mock())
        self.assertEqual(["daemon-reload", "start"], [call.args[0] for call in control.call_args_list])

    def test_wizard_can_retry_after_failure_and_preserves_the_selected_options(self):
        dialog = setup_wizard.SetupDialog()
        self.addCleanup(dialog.deleteLater)
        dialog.auto_start.setChecked(False)
        dialog.approvals.setChecked(False)
        with patch.object(
            setup_wizard, "configure_service", side_effect=[RuntimeError("Servicio ocupado"), None]
        ) as configure:
            dialog.activate.click()
            self.wait_for(lambda: dialog._thread is None)
            self.assertIn("Servicio ocupado", dialog.status.text())
            self.assertTrue(dialog.activate.isEnabled())
            self.assertEqual("Reintentar", dialog.activate.text())
            dialog.activate.click()
            self.wait_for(lambda: dialog._thread is None)
        self.assertEqual(QDialog.DialogCode.Accepted, dialog.result())
        self.assertEqual(2, configure.call_count)
        for call in configure.call_args_list:
            self.assertEqual(("registered", False), call.args[:2])
