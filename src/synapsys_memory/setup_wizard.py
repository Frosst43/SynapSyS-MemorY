"""First-run desktop setup for the per-user Linux service."""

from .ui_language import tr, choose, language_button, service_error
import os
import sqlite3
import subprocess
import time

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QLabel, QVBoxLayout,
)

from .admin_panel_client import PanelClient
from .install_user_service import prepare
from .store import MemoryStore


UNIT = "synapsys-memory-broker.service"


def needs_setup() -> bool:
    client = PanelClient.default()
    return not (client.db_path.exists() and client.admin_key_file.exists())


def _systemctl(action):
    command = ["systemctl", "--user", action]
    if action != "daemon-reload":
        command.append(UNIT)
    result = subprocess.run(command, capture_output=True, text=True, timeout=30)
    if result.returncode:
        details = (result.stderr or result.stdout).strip()
        raise RuntimeError(tr("No se pudo configurar el servicio de usuario.\n") + details[:2000])


def configure_service(mode, auto_start, progress, *, resume=False):
    if os.geteuid() == 0:
        raise ValueError(tr("Abre Memory desde tu sesión de escritorio para configurarlo."))
    progress(tr("Preparando la clave privada y el servicio de Memory…"))
    client = PanelClient.default()
    if resume:
        from .maintenance import reactivation, _marker, _protect
        if not reactivation(client) or not client.admin_key_file.is_file():
            raise ValueError(tr("Revisa la configuración anterior antes de reactivar Memory."))
        progress(tr("Comprobando los recuerdos conservados…"))
        _protect(client)
    prepare(mode)
    if not client.db_path.exists():
        with MemoryStore(client.db_path):
            pass
    progress(tr("Activando Memory…"))
    _systemctl("daemon-reload")
    _systemctl("start")
    progress(tr("Comprobando la conexión con Memory…"))
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if client._try_online():
            progress(tr("Guardando la configuración del servicio…"))
            _systemctl("enable" if auto_start else "disable")
            if resume:
                _marker(client).unlink(missing_ok=True)
            return
        time.sleep(0.1)
    raise RuntimeError(tr("Memory todavía no responde. Pulsa Reintentar para comprobar el arranque."))


class SetupWorker(QObject):
    progress = Signal(str)
    done = Signal(str)

    def __init__(self, mode, auto_start, *, resume=False):
        super().__init__()
        self.mode = mode
        self.resume = resume
        self.auto_start = auto_start

    @Slot()
    def run(self):
        try:
            if self.resume:
                configure_service(self.mode, self.auto_start, self.progress.emit, resume=True)
            else:
                configure_service(self.mode, self.auto_start, self.progress.emit)
        except (OSError, ValueError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
            self.done.emit(service_error(exc))
        else:
            self.done.emit("")


class SetupDialog(QDialog):
    def __init__(self, parent=None, *, resume=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Preparar SynapSyS-MemorY"))
        self.setMinimumWidth(480)
        self.reopen_language = None
        self._thread = None
        self._error = ""
        layout = QVBoxLayout(self)
        description = QLabel(
            tr("Activa el servicio de Memory para guardar y consultar recuerdos desde el panel. "
            "Cada usuario del ordenador conserva su propia base de datos.")
        )
        description.setWordWrap(True)
        layout.addWidget(description)
        self.approvals = QCheckBox(tr("Permitir consultas a otros proyectos con mi aprobación"))
        self.approvals.setChecked(True)
        self.approvals.setToolTip(tr("Cada búsqueda entre proyectos requiere una aprobación individual en el panel."))
        layout.addWidget(self.approvals)
        self.auto_start = QCheckBox(tr("Iniciar Memory al entrar en mi sesión"))
        self.auto_start.setChecked(True)
        layout.addWidget(self.auto_start)
        self.status = QLabel(tr("Memory seguirá funcionando cuando cierres el panel."))
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.language = language_button(self, self._language)
        layout.addWidget(self.language)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        cancel = self.buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setText(tr("Cancelar"))
        cancel.setDefault(True)
        self.activate = self.buttons.addButton(tr("Activar Memory"), QDialogButtonBox.ButtonRole.AcceptRole)
        self.activate.setAutoDefault(False)
        if resume:
            self.setWindowTitle(tr("Reactivar SynapSyS-MemorY"))
            description.setText(tr("Se han conservado tus recuerdos y copias. Reactiva el servicio de "
                                "este usuario con la configuración anterior."))
            self.approvals.setChecked(resume[0] == "owner-approved")
            self.approvals.setEnabled(False)
            self.auto_start.setChecked(resume[1])
            self.activate.setText(tr("Reactivar Memory"))
        self._resume = resume
        self.activate.clicked.connect(self._start)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _language(self):
        if self._thread is None:
            self.reopen_language = choose(self)
            if self.reopen_language:
                self.reject()

    @Slot()
    def _start(self):
        if self._thread is not None:
            return
        self._error = ""
        self.language.setEnabled(False)
        self.buttons.setEnabled(False)
        self.approvals.setEnabled(False)
        self.auto_start.setEnabled(False)
        self._thread = QThread(self)
        mode = "owner-approved" if self.approvals.isChecked() else "registered"
        self._worker = SetupWorker(mode, self.auto_start.isChecked(), resume=bool(self._resume))
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.status.setText)
        self._worker.done.connect(self._result)
        self._worker.done.connect(self._thread.quit)
        self._worker.done.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._finished)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.start()

    @Slot(str)
    def _result(self, error):
        self._error = error

    @Slot()
    def _finished(self):
        self._thread = None
        self._worker = None
        if not self._error:
            self.accept()
            return
        self.status.setText(self._error)
        self.activate.setText(tr("Reintentar"))
        self.language.setEnabled(True)
        self.buttons.setEnabled(True)
        self.approvals.setEnabled(not self._resume)
        self.auto_start.setEnabled(True)

    def reject(self):
        if self._thread is None:
            super().reject()

    def closeEvent(self, event):
        if self._thread is not None:
            event.ignore()
        else:
            super().closeEvent(event)
