"""Owner UI for linking an existing Harness conversation to project memories."""
from .ui_language import tr
from pathlib import Path
import sys

from PySide6.QtCore import QProcess, Qt
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout

from .harness import SESSION_ID, entry_digest, load
from .secureio import strict_json_loads


class HarnessChatDialog(QDialog):
    def __init__(self, registry, parent=None):
        super().__init__(parent)
        self.registry = Path(registry)
        self.setWindowTitle(tr("Vincular chat de Harness"))
        self.resize(620, 250)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Escribe /memory en el chat y pega aquí la línea que contiene su identificador y carpeta.")))
        form = QFormLayout()
        self.ticket = QLineEdit()
        self.ticket.setAccessibleName(tr("Datos del chat"))
        self.ticket.setMaxLength(8192)
        form.addRow(tr("Datos del chat"), self.ticket)
        self.projects = QComboBox()
        self.projects.setAccessibleName(tr("Vincular recuerdos de"))
        form.addRow(tr("Vincular recuerdos de"), self.projects)
        layout.addLayout(form)
        note = QLabel(tr("La vinculación conserva el historial, la carpeta y los permisos de archivos del chat. "
                      "El modo del chat puede reducir los permisos de Memory que aparecen junto al proyecto."))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText(tr("Cerrar"))
        role = QDialogButtonBox.ButtonRole.ActionRole
        self.bind = buttons.addButton(tr("Vincular"), role)
        self.unbind = buttons.addButton(tr("Retirar vínculo"), role)
        layout.addWidget(buttons)
        buttons.rejected.connect(self.reject)
        self.bind.clicked.connect(lambda: self._apply(True))
        self.unbind.clicked.connect(lambda: self._apply(False))
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.finished.connect(self._finished)
        self.proc.errorOccurred.connect(self._error)
        self.ticket.textChanged.connect(self._selection)
        self.projects.currentIndexChanged.connect(self._selection)
        try:
            projects = load(self.registry)["projects"]
            for path, e in sorted(projects.items()):
                self.projects.addItem(f"{e['space']} / {e['project']}   ({e['rights']}) — {path}", path)
                self.projects.setItemData(self.projects.count() - 1, entry_digest(e), Qt.ItemDataRole.UserRole + 1)
        except (OSError, ValueError, KeyError):
            self.status.setText(tr("Revisa los permisos y la configuración de Harness."))
        else:
            if not projects:
                self.status.setText(tr("Inscribe la carpeta del proyecto en este registro de Harness."))
        self._selection()

    def _chat(self):
        try:
            data = strict_json_loads(self.ticket.text())
            if (isinstance(data, dict) and set(data) == {"session", "workspace"}
                    and isinstance(data["session"], str) and SESSION_ID.fullmatch(data["session"])
                    and isinstance(data["workspace"], str) and Path(data["workspace"]).is_absolute()):
                return data
        except (ValueError, RecursionError):
            pass
        return None

    def _selection(self):
        ready = self.proc.state() == QProcess.ProcessState.NotRunning and self._chat() is not None
        self.bind.setEnabled(ready and self.projects.currentData() is not None)
        self.unbind.setEnabled(ready)

    def _apply(self, attach):
        chat = self._chat()
        if chat is None:
            return
        args = ["-I", "-m", "synapsys_memory.harness", "bind-chat" if attach else "unbind-chat",
                "--registry", str(self.registry), "--session", chat["session"], "--workspace", chat["workspace"]]
        if attach:
            args.extend(["--project-workspace", self.projects.currentData(),
                         "--expected-entry", self.projects.currentData(Qt.ItemDataRole.UserRole + 1)])
        self.proc.start(sys.executable, args)
        self.status.setText(tr("Aplicando el cambio…"))
        self._selection()

    def _finished(self, code, _status):
        self.proc.readAllStandardOutput()
        self.status.setText(tr("Cambio guardado. Vuelve al mismo chat y ejecuta /memory.") if code == 0
                            else tr("No se pudo aplicar el cambio."))
        self._selection()

    def _error(self, _error):
        self.status.setText(tr("No se pudo aplicar el cambio."))
        self._selection()

    def reject(self):
        if self.proc.state() == QProcess.ProcessState.NotRunning:
            super().reject()
