"""Check the panel theme with the real Qt widgets and no user data."""
import importlib.util
import os
import unittest

QT = importlib.util.find_spec("PySide6") is not None
if QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QApplication, QMessageBox, QPlainTextEdit
    from synapsys_memory.admin_panel import _apply_dark_theme, _MultiDestinationDialog
    from synapsys_memory.setup_wizard import SetupDialog


@unittest.skipUnless(QT, "PySide6 required")
class PanelThemeTests(unittest.TestCase):
    def test_setup_editor_and_dialogs_are_dark(self):
        app = QApplication.instance() or QApplication([])
        old_palette, old_sheet = app.palette(), app.styleSheet()
        old_style = app.style().objectName()
        self.addCleanup(app.setStyleSheet, old_sheet)
        self.addCleanup(app.setPalette, old_palette)
        self.addCleanup(app.setStyle, old_style)
        _apply_dark_theme(app)
        role = QPalette.ColorRole
        for widget in (SetupDialog(), QMessageBox(), QPlainTextEdit(),
                       _MultiDestinationDialog(None, ["Atlas", "Boreal"], [])):
            with self.subTest(widget=type(widget).__name__):
                widget.ensurePolished()
                palette = widget.palette()
                self.assertLess(palette.color(role.Window).lightness(), 55)
                self.assertLess(palette.color(role.Base).lightness(), 55)
                self.assertGreater(palette.color(role.Text).lightness(), 180)
                widget.close()
