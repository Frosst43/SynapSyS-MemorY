"""Choose the Hermes profile that receives the optional project guide."""
from .ui_language import tr
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
    QPushButton, QVBoxLayout,
)

from .hermes_guide import set_profile_guide


class HermesGuideDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Guía de Hermes"))
        layout = QVBoxLayout(self)
        description = QLabel(tr("Añade a SOUL.md instrucciones para abrir proyectos con los permisos que elijas. "
                             "El perfil las leerá al iniciar un chat general."))
        description.setWordWrap(True)
        layout.addWidget(description)
        row = QHBoxLayout()
        label = QLabel(tr("Perfil de Hermes"))
        self.profiles = QComboBox()
        label.setBuddy(self.profiles)
        self.profiles.setAccessibleName(tr("Perfil de Hermes"))
        row.addWidget(label)
        row.addWidget(self.profiles, 1)
        browse = QPushButton(tr("Elegir carpeta…"))
        browse.clicked.connect(self._browse)
        row.addWidget(browse)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("Cerrar"))
        self.enable = buttons.addButton(tr("Activar guía"), QDialogButtonBox.ButtonRole.ActionRole)
        self.disable = buttons.addButton(tr("Retirar guía"), QDialogButtonBox.ButtonRole.ActionRole)
        self.enable.clicked.connect(lambda: self._apply(True))
        self.disable.clicked.connect(lambda: self._apply(False))
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes").expanduser()
        candidates = [self.home]
        try:
            candidates.extend(sorted((self.home / "profiles").iterdir()))
        except (FileNotFoundError, PermissionError, NotADirectoryError):
            pass
        for path in candidates:
            if not path.name.startswith(".") or path == self.home:
                if (path / "SOUL.md").is_file() and not path.is_symlink():
                    self.profiles.addItem(str(path), str(path))
        self.profiles.currentIndexChanged.connect(self._selection)
        self._selection()

    def _selection(self):
        selected = self.profiles.currentData() is not None
        self.enable.setEnabled(selected)
        self.disable.setEnabled(selected)
        self.status.setText("" if selected else tr("Elige la carpeta de un perfil de Hermes que contenga SOUL.md."))

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, tr("Carpeta del perfil de Hermes"), str(self.home))
        if path:
            index = self.profiles.findData(path)
            if index < 0:
                self.profiles.addItem(path, path)
                index = self.profiles.count() - 1
            self.profiles.setCurrentIndex(index)

    def _apply(self, enable):
        try:
            set_profile_guide(self.profiles.currentData(), enable=enable)
        except (ValueError, OSError) as exc:
            self.status.setText(tr(str(exc)))
        else:
            self.status.setText(tr("Guía activa. Abre un chat general nuevo en este perfil.") if enable
                                else tr("Guía retirada de este perfil."))
