"""Real, headless Qt panel, separate Unix broker and synthetic owner decisions."""
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from synapsys_memory.broker import BrokerClient, admin_request
from synapsys_memory.store import MemoryStore


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "requires the panel extra")
class AdminPanelRoundtrip(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"})
        env.start()
        self.addCleanup(env.stop)
        from PySide6.QtWidgets import QApplication
        self.app = QApplication.instance() or QApplication(["panel-test"])
        tmp = tempfile.TemporaryDirectory(prefix="symem-ui-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = self.root / "fixture.sqlite3"
        self.data, self.admin = self.root / "d.sock", self.root / "a.sock"
        self.key = secrets.token_urlsafe(48)
        self.keyfile = self.root / "fixture.key"
        with os.fdopen(os.open(self.keyfile, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
            f.write(self.key)

    def wait_for(self, condition, message):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            self.app.processEvents()
            if condition():
                return
            time.sleep(0.005)
        self.fail(message)

    def start_fixture(self):
        args = [sys.executable, "-m", "synapsys_memory.broker_cli", "--socket", str(self.data),
                "--admin-socket", str(self.admin), "--admin-key-file", str(self.keyfile),
                "serve", "--db", str(self.db), "--cross-query-mode", "owner-approved"]
        env = {"HOME": str(self.root), "PATH": os.defpath, "LANG": "C.UTF-8",
               "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
               "PYTHONDONTWRITEBYTECODE": "1"}
        self.broker = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        def stop():
            if self.broker.poll() is None:
                self.broker.terminate()
            self.broker.wait(timeout=5)
        self.addCleanup(stop)
        self.wait_for(lambda: self.admin.is_socket() or self.broker.poll() is not None, "Broker no arrancó")
        self.assertIsNone(self.broker.poll())

    def decision(self, button, *, accept):
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QMessageBox
        self.assertTrue(button.isEnabled())
        seen = {}
        def answer():
            box = self.app.activeModalWidget()
            if not isinstance(box, QMessageBox):
                return
            seen["text"] = box.text()
            seen["safe_default"] = box.buttonRole(box.defaultButton()) == QMessageBox.ButtonRole.RejectRole
            role = QMessageBox.ButtonRole.AcceptRole if accept else QMessageBox.ButtonRole.RejectRole
            matches = [b for b in box.buttons() if box.buttonRole(b) == role]
            if len(matches) == 1:
                matches[0].click()
            else:
                box.reject()
        QTimer.singleShot(0, answer)
        button.click()
        self.assertTrue(seen.get("safe_default"), "El diálogo real debe abrir con la opción segura")
        return seen["text"]

    def test_owner_panel_offline_online_and_broker_lifetime(self):
        from PySide6.QtWidgets import QPushButton
        from synapsys_memory.admin_panel import AdminPanel, ROLE
        from synapsys_memory.admin_panel_client import PanelClient

        space, source, recipient = "Laboratorio", "Archivo-editorial", "Edicion"
        body = "El catálogo de diciembre se exportará en JSONL con un registro por línea."
        with MemoryStore(self.db, space=space, project=source) as a:
            source_row = a.remember(body, title="Formato de exportación", kind="decision",
                                    tags=["catálogo", "formatos"])["memory"]
            a.remember("Lucía revisa las fichas antes de publicar.", title="Revisión de fichas")
            a.remember("Las ilustraciones se entregan en PNG.", title="Entrega de ilustraciones")
        with MemoryStore(self.db, space=space, project=recipient) as b:
            draft = b.remember("Revisar el borrador.", title="Borrador de prueba")["memory"]

        panel = AdminPanel(lambda: PanelClient(self.db, self.admin, self.keyfile),
                           allow_service_start=False, poll_ms=0)
        panel.show()
        def close_panel():
            panel.close()
            self.wait_for(lambda: not panel.isVisible() and not panel._thread.isRunning(), "Panel no cerró")
        self.addCleanup(close_panel)
        refresh = panel.findChild(QPushButton, "refreshPanel")
        def select(widget, key):
            def index():
                return next((i for i in range(widget.count()) if widget.item(i).data(ROLE) == key), None)
            self.wait_for(lambda: index() is not None, "La fila esperada no aparece")
            widget.setCurrentRow(index())

        self.wait_for(lambda: panel.mode == "offline" and panel.memory_list.count() == 3,
                      "Faltan recuerdos de la instantánea offline")
        select(panel.memory_list, source_row["id"])
        self.wait_for(lambda: body in panel.memory_detail.toPlainText(), "Falta el detalle offline")
        self.assertFalse(panel.delete.isEnabled())
        self.assertFalse(panel.tabs.isTabEnabled(1))
        self.assertFalse(self.admin.exists())

        self.start_fixture()
        refresh.click()
        self.wait_for(lambda: panel.mode == "online" and panel.memory_list.count() == 3,
                      "El panel no recuperó la conexión")
        select(panel.memory_list, source_row["id"])
        self.wait_for(lambda: panel.delete.isEnabled() and body in panel.memory_detail.toPlainText(),
                      "Falta el detalle online")
        screenshot = os.environ.get("SYMEM_PANEL_TEST_SCREENSHOT")
        if screenshot:
            self.assertTrue(panel.grab().save(screenshot))

        def owner(action, **kw):
            return admin_request(self.admin, self.key, action, **kw)
        granted = owner("grant", session="edicion-lab", space=space, project=recipient,
                        client="cliente-lab", rights="read,write")
        client = BrokerClient(self.data, granted["token"])
        query = 'formato de exportación "\u202eJSONL"'
        def new_request():
            req = client.cross_query_request(source, query, limit=1, max_bytes=1024)
            self.assertRaises(PermissionError, client.cross_query_collect, req["request_id"])
            return req["request_id"]
        def review(rid):
            refresh.click()
            select(panel.request_list, rid)
            self.wait_for(lambda: rid in panel.request_detail.toPlainText() and panel.cancel.isEnabled(),
                          "No está visible la revisión precisa")

        rid = new_request()
        panel.tabs.setCurrentIndex(1)
        review(rid)
        rejected = self.decision(panel.approve, accept=False)
        self.assertIn(json.dumps(query, ensure_ascii=True), rejected)
        self.assertRaises(PermissionError, client.cross_query_collect, rid)
        approved = self.decision(panel.approve, accept=True)
        for expected in (source, recipient, space, "cliente-lab", "edicion-lab", rid,
                         json.dumps(query, ensure_ascii=True), "1024", "owner-approved", "Caduca"):
            self.assertIn(expected, approved)
        self.assertNotIn("\u202e", approved)
        self.wait_for(lambda: "aprobada" in panel.notice.text().lower(), "Falta confirmación de aprobación")
        self.assertEqual({"extracts": [body]}, client.cross_query_collect(rid))
        self.assertRaises(PermissionError, client.cross_query_collect, rid)

        for action in ("deny", "cancel"):
            next_id = new_request()
            review(next_id)
            self.assertIn(next_id, self.decision(getattr(panel, action), accept=True))
            self.wait_for(lambda: not panel._busy, "La decisión no terminó")
            self.assertNotIn(next_id, [r["request_id"] for r in owner("cross_query_list")])
            self.assertRaises(PermissionError, client.cross_query_collect, next_id)

        panel.tabs.setCurrentIndex(0)
        panel.projects.setCurrentIndex(panel.projects.findData(recipient))
        def select_draft():
            select(panel.memory_list, draft["id"])
            self.wait_for(lambda: draft["id"] in panel.memory_detail.toPlainText() and panel.delete.isEnabled(),
                          "Falta detalle para confirmar el borrado")
        select_draft()
        self.assertIn(draft["id"], self.decision(panel.delete, accept=False))
        self.assertEqual(draft, client.get(draft["id"]))
        client.update(draft["id"], body="Segunda revisión sintética", expected_revision=1)
        stale = self.decision(panel.delete, accept=True)
        self.assertIn("Revisión · 1", stale)
        self.wait_for(lambda: not panel._busy and "cambió" in panel.notice.text(), "Falta aviso de conflicto")
        self.assertEqual(2, client.get(draft["id"])["revision"])
        select_draft()
        confirmed = self.decision(panel.delete, accept=True)
        self.assertIn("Revisión · 2", confirmed)
        self.wait_for(lambda: not panel._busy and "borrado" in panel.notice.text(), "Falta confirmación de borrado")
        self.assertIsNone(client.get(draft["id"]))
        self.assertEqual("delete", client.audit(draft["id"])[0]["action"])
        close_panel()
        self.assertIsNone(self.broker.poll())
        self.assertEqual(recipient, client.profile()["project"])
        self.assertEqual(source_row, owner("panel_get", space=space, project=source, uid=source_row["id"]))
