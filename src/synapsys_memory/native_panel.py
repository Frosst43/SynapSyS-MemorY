"""Standalone desktop for a local, opt-in notebook. No edits to client profiles."""
import argparse
import json
import os
from pathlib import Path
import sys

from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QHBoxLayout, QLabel,
                               QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
                               QVBoxLayout, QWidget)

from .client_layout import fragment
from .native_owner import Owner
from .ui_language import announce, choose, language_button, preference, select, tr
from .ui_theme import _apply_dark_theme


def connector():
    # GUI entry points can run under pythonw.exe. Use the sibling console entry point.
    filename = "synapsys-memory-native" + (".exe" if os.name == "nt" else "")
    return Path(sys.argv[0]).resolve().with_name(filename)


class Panel(QMainWindow):
    def __init__(self, owner, command):
        super().__init__()
        self.owner = owner
        self.command = command
        self.resize(750, 560)
        self.build(0)

    def build(self, index):
        self.setWindowTitle("SynapSyS-MemorY · " + tr("Panel portátil"))
        page = QWidget()
        page.setObjectName("page")
        box = QVBoxLayout(page)
        box.setContentsMargins(26, 22, 26, 22)
        box.setSpacing(14)
        top = QHBoxLayout()
        heading = QLabel(tr("Memoria compartida"))
        heading.setObjectName("heading")
        top.addWidget(heading)
        top.addStretch()
        top.addWidget(language_button(self, self.language))
        box.addLayout(top)
        description = QLabel(tr("Los asistentes autorizados comparten un cuaderno local independiente. "
                                "Mantén el panel abierto. Al cerrarlo se pausa el acceso hasta que vuelvas a abrirlo."))
        description.setWordWrap(True)
        box.addWidget(description)
        row = QHBoxLayout()
        self.client = QComboBox()
        for name, key in (("Harness", "harness"), ("Hermes", "hermes"), ("OpenCode", "opencode"),
                          (tr("OpenCode clásico"), "opencode-flat"), (tr("Otro cliente MCP"), "stdio")):
            self.client.addItem(name, key)
        self.client.setCurrentIndex(index)
        self.client.setAccessibleName(tr("Asistente"))
        label = QLabel(tr("Asistente"))
        label.setBuddy(self.client)
        row.addWidget(label)
        row.addWidget(self.client, 1)
        self.state = QLabel()
        self.state.setObjectName("modeLabel")
        row.addWidget(self.state)
        box.addLayout(row)
        actions = QHBoxLayout()
        self.write = QCheckBox(tr("Permitir guardar notas y relevos"))
        actions.addWidget(self.write)
        actions.addStretch()
        self.action = QPushButton()
        self.action.clicked.connect(self.toggle)
        actions.addWidget(self.action)
        box.addLayout(actions)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setAccessibleName(tr("Configuración MCP"))
        self.preview.setPlaceholderText(tr("Autoriza al asistente para ver su configuración. El acceso inicial es de solo lectura."))
        hint = QLabel(tr("Incorpora este fragmento a la configuración MCP del asistente y reinícialo. "
                         "Conserva las demás conexiones. Revocar el permiso invalida el fragmento anterior."))
        hint.setWordWrap(True)
        box.addWidget(hint)
        box.addWidget(self.preview, 1)
        footer = QHBoxLayout()
        self.message = QLabel()
        self.message.setWordWrap(True)
        footer.addWidget(self.message, 1)
        self.copy = QPushButton(tr("Copiar configuración"))
        self.copy.clicked.connect(self.copy_config)
        footer.addWidget(self.copy)
        box.addLayout(footer)
        self.client.currentIndexChanged.connect(self.refresh)
        self.setCentralWidget(page)
        self.refresh()
        self.client.setFocus()

    def language(self):
        choice = choose(self)
        if choice:
            select(choice)
            self.build(self.client.currentIndex())

    def notice(self, value):
        self.message.setText(value)
        announce(self.message, value)

    def copy_config(self):
        QApplication.clipboard().setText(self.preview.toPlainText())
        self.notice(tr("Configuración copiada."))

    def refresh(self):
        client = self.client.currentData()
        link = self.owner.link(client)
        write = bool(link and self.owner.grants[link.stem]["write"])
        self.preview.clear()
        self.write.setChecked(write)
        self.write.setEnabled(not link)
        self.action.setText(tr("Revocar acceso") if link else tr("Autorizar acceso"))
        self.action.setObjectName("deleteMemory" if link else "approveRequest")
        self.state.setText((tr("Lectura y creación") if write else tr("Solo lectura")) if link else tr("Sin permiso"))
        self.state.setProperty("mode", "online" if link else "offline")
        for widget in (self.state, self.action):
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        self.message.clear()
        try:
            if not self.command.is_file():
                raise ValueError
            config = fragment(client, str(self.command), ["--link", str(link or self.owner.root)])
            if link:
                self.preview.setPlainText(json.dumps(config, indent=2, ensure_ascii=False))
            self.action.setEnabled(True)
        except (ValueError, OSError):
            self.action.setEnabled(bool(link))
            self.notice(tr("Comprueba la instalación y la ruta del conector."))
        self.copy.setEnabled(bool(self.preview.toPlainText()))

    def toggle(self):
        client = self.client.currentData()
        try:
            if self.owner.link(client):
                self.owner.revoke(client)
                status = tr("Acceso revocado. Se conservan los recuerdos.")
            else:
                self.owner.allow(client, self.write.isChecked())
                status = tr("Permiso guardado. Configura el asistente para conectarlo.")
        except (OSError, ValueError):
            status = tr("No se pudo cambiar el permiso. Revisa la carpeta privada.")
        self.refresh()
        self.notice(status)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--portable", action="store_true")
    parser.parse_args(argv)
    app = QApplication.instance() or QApplication([])
    _apply_dark_theme(app)
    select(preference())
    try:
        owner = Owner()
    except Exception:
        QMessageBox.critical(None, "SynapSyS-MemorY", tr("Comprueba si ya hay un panel abierto y si la carpeta de datos es privada y local."))
        return 1
    try:
        panel = Panel(owner, connector())
        panel.show()
        return app.exec()
    finally:
        owner.close()
