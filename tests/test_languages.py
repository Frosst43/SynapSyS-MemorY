"""Panel-only localization and accessibility. Never use a real profile or service."""
import importlib.util
import os
from pathlib import Path
import string
import tempfile
import time
import unittest
from unittest.mock import patch

from synapsys_memory.ui_catalog import ENGLISH

QT = importlib.util.find_spec("PySide6") is not None
if QT:
    from PySide6.QtCore import QEvent, Qt, QTimer
    from PySide6.QtGui import QAccessible, QKeyEvent
    from PySide6.QtWidgets import (QApplication, QComboBox, QDialogButtonBox, QLabel,
                                   QPlainTextEdit, QPushButton)
    from synapsys_memory import ui_language as lang
    from synapsys_memory.admin_panel import AdminPanel, _memory_view, _review_view, _MultiDestinationDialog
    from synapsys_memory.approval_dialog import ApprovalDialog
    from synapsys_memory.setup_wizard import SetupDialog


class Catalog(unittest.TestCase):
    def test_placeholders_match_and_english_is_present(self):
        def fields(t):
            return [(name, fmt, spec) for _, name, fmt, spec in string.Formatter().parse(t)
                    if name is not None]
        self.assertGreater(len(ENGLISH), 500)
        for template, translated in ENGLISH.items():
            with self.subTest(template=template):
                self.assertEqual(fields(template), fields(translated))
                self.assertTrue(translated.strip())
                self.assertEqual(template.count("\n"), translated.count("\n"))


@unittest.skipUnless(QT, "PySide6 required")
class PanelLanguages(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(["memory-languages"])

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"), "HERMES_HOME": str(self.home / "test")}))
        self.addCleanup(lang.select, "es")

    def wait(self, check):
        until = time.monotonic() + 6
        while not check():
            self.app.processEvents()
            if time.monotonic() > until:
                self.fail("Panel timeout")
            time.sleep(.01)
        self.app.processEvents()

    def key(self, widget, key):
        for event in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            self.app.sendEvent(widget, QKeyEvent(event, key, Qt.KeyboardModifier.NoModifier))

    def test_system_and_explicit_choice(self):
        self.assertEqual(lang.select("system", "en_US"), "en")
        self.assertEqual(lang.date_pattern(), "%Y-%m-%d")
        self.assertEqual(lang.service_error("Ya existe una unidad diferente: /path/Cancelar"),
                         "A different unit already exists · /path/Cancelar")
        self.assertEqual(lang.select("system", "es-MX"), "es")
        self.assertEqual(lang.date_pattern(), "%d/%m/%Y")
        self.assertEqual(lang.select("system", "fr_FR"), "en")
        self.assertEqual(lang.select("es", "en_GB"), "es")
        self.assertRaises(ValueError, lang.select, "unknown")

    def test_language_choice_cancel_and_persist(self):
        old = lang.preference()
        def choose(accept):
            box = self.app.activeModalWidget()
            combo = box.findChild(QComboBox, "languageChoice")
            combo.setCurrentIndex(combo.findData("en"))
            if accept:
                box.findChild(QPushButton, "applyLanguage").click()
            else:
                box.reject()
        QTimer.singleShot(30, lambda: choose(False))
        self.assertIsNone(lang.choose(None))
        self.assertEqual(lang.preference(), old)
        QTimer.singleShot(30, lambda: choose(True))
        self.assertEqual(lang.choose(None), "en")
        self.assertEqual(lang.preference(), "en")
        self.assertTrue(Path(lang.settings().fileName()).is_relative_to(self.home))

    def test_exact_data_is_never_translated(self):
        lang.select("en")
        view = _memory_view(dict(title="Borrar", body="Cancelar\n{} <b>Revisión</b>", project="Espacio"))
        self.assertIn("Borrar\n\nCancelar\n{} <b>Revisión</b>", view)
        self.assertIn("Project · Espacio", view)
        review = _review_view(dict(source_project="Buscar", recipient_project="Proyecto", space="Demo",
            request_id="q1", query="Cancelar", state="pending", kind="one"))
        self.assertIn("Source · Buscar", review)
        self.assertIn("Recipient · Proyecto", review)
        self.assertIn('Exact query (JSON)\n"Cancelar"', review)

    def test_owner_dialogs_keyboard_and_untrusted_content(self):
        for language, cancel, allow in (("es","Cancelar","Autorizar una vez"), ("en","Cancel","Allow once")):
            lang.select(language)
            for op in ("note", "choose_note", "edit", "linked_read", "count_lines", "update"):
                data = dict(operation=op, space="demo", source="Buscar", destination="Proyecto",
                            title="Nota", text="Borrar <b>{}</b>", choices=["Buscar","Proyecto"],
                            client="harness", session="s", expires_at=time.time()+60,
                            folder="abc", filename="def", memory_id="id", revision=3)
                if op in ("edit", "count_lines", "update"):
                    data["before"] = "Anterior"
                d = ApprovalDialog(data)
                d.show()
                try:
                    self.app.processEvents()
                    self.assertTrue(d.cancel.isDefault())
                    self.assertFalse(d.allow.autoDefault())
                    self.assertEqual((d.cancel.text(), d.allow.text()), (cancel,allow))
                    if op == "choose_note":
                        self.assertFalse(d.allow.isEnabled())
                        d.choice.setCurrentIndex(2)
                        self.assertEqual(d.choice.currentData(), "Proyecto")
                        self.assertTrue(d.allow.isEnabled())
                    fields = d.findChildren(QPlainTextEdit)
                    self.assertTrue(fields)
                    for w in fields:
                        self.assertTrue(w.tabChangesFocus() and w.isReadOnly())
                        self.assertTrue(QAccessible.queryAccessibleInterface(w).text(QAccessible.Text.Name))
                        self.assertIn(w.toPlainText(), (data["text"], "Anterior"))
                    self.key(d, Qt.Key.Key_Escape if op == "note" else Qt.Key.Key_Return)
                    self.assertFalse(d.isVisible())
                    self.assertFalse(d.confirmed)
                finally:
                    d.close()
                    d.deleteLater()
            multi = _MultiDestinationDialog(None, ["a", "b"], [])
            multi.show()
            self.key(multi, Qt.Key.Key_Return)
            self.assertFalse(multi.isVisible())
            self.assertFalse(multi.result())
            multi.deleteLater()

    def test_tabs_accessibility_and_error(self):
        class Client:
            error = "Comprueba la clave privada, la ruta de la base y la versión del broker."
            def refresh(self):
                return "error"
            def close(self):
                pass
        for code, name, setup in (("es", "Recuerdos", "Activar Memory"), ("en", "Memories", "Enable Memory")):
            lang.select(code)
            p = AdminPanel(Client, poll_ms=0, package=True)
            p.show()
            try:
                self.wait(lambda: p.mode=="error")
                self.assertEqual(p.tabs.tabText(0), name)
                self.assertEqual(p.notice.text(), lang.tr(Client.error))
                self.assertEqual(p.tabs.tabText(7), lang.tr("Diagnóstico"))
                self.assertEqual(p.connections.duration.itemText(0), lang.tr("30 minutos"))
                self.assertEqual(p.language_button.shortcut().toString(), "Ctrl+L")
                for widget in (p.search, p.spaces, p.projects, p.memory_list, p.memory_detail,
                               p.request_list, p.request_detail, p.diagnostics.table, p.connections.links,
                               *p.connections.names, *p.connections.paths, *p.connections.dirs,
                               p.validity.listing, p.validity.viewer, p.backups.listing, p.backups.daily,
                               *(row.toggle for row in p.quick.rows.values())):
                    interface = QAccessible.queryAccessibleInterface(widget)
                    self.assertTrue(interface.text(QAccessible.Text.Name), widget.objectName())
                p.tabs.setCurrentIndex(2)
                p._find_memory()
                self.assertEqual(p.tabs.currentIndex(), 0)
                self.assertTrue(p.memory_detail.tabChangesFocus())
                dialog = SetupDialog()
                self.assertEqual(dialog.activate.text(), setup)
                self.assertEqual(dialog.buttons.button(QDialogButtonBox.StandardButton.Cancel).text(),
                                 lang.tr("Cancelar"))
                dialog.deleteLater()
            finally:
                p.close()
                self.wait(lambda: not p._thread.isRunning())
                p.deleteLater()

    def test_change_in_place_keeps_worker_and_discards_old_replies(self):
        class Client:
            error = ""
            def refresh(self):
                return "offline"
            def projects(self, **kwargs):
                return []
            def close(self):
                pass
        p = AdminPanel(Client, poll_ms=0)
        p.show()
        try:
            self.wait(lambda: p.mode == "offline")
            p.tabs.setCurrentIndex(2)
            worker = p._worker
            for code, title in (("en", "Connections"), ("es", "Conexiones"), ("en", "Connections")):
                old = p._counter
                with patch.object(lang, "choose", return_value=code):
                    p.language_button.click()
                self.wait(lambda: p.mode == "offline")
                self.assertIs(p._worker, worker)
                self.assertTrue(p._thread.isRunning() and p.isVisible())
                self.assertEqual(p.tabs.currentIndex(), 2)
                self.assertEqual(p.tabs.tabText(2), title)
                p._done(old, "status", ("online", ""), "")
                self.assertEqual(p.mode, "offline")
            with patch.object(lang, "choose") as chooser:
                p._busy = True
                p.language_button.click()
                chooser.assert_not_called()
        finally:
            p.close()
            self.wait(lambda: not p._thread.isRunning())
            p.deleteLater()
