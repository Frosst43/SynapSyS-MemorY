"""Dark, owner-facing connection wizard embedded in the administration panel."""
from .ui_language import date_pattern, tr
from datetime import datetime
import os
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from .profile_edit import FILES

CLIENTS = {"harness": "Harness", "hermes": "Hermes", "opencode": "OpenCode",
           "opencode-flat": "OpenCode · formato plano"}


def label(text="", name=""):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(name)
    w.setWordWrap(True)
    return w


def button(text, fn, primary=False):
    w = QPushButton(text)
    if primary:
        w.setObjectName("connectPrimary")
    w.clicked.connect(fn)
    return w


def row(*items):
    layout = QHBoxLayout()
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def when(timestamp):
    return datetime.fromtimestamp(timestamp).strftime(date_pattern(short=True) + " · %H:%M")


class Connections(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.entries = []
        self.pending = None
        self.options = self.preview = None
        self.online = False
        self.setStyleSheet("""
            QLabel#step {color:#ff9489;font-size:12px;font-weight:700;}
            QLabel#title {font-size:22px;font-weight:700;color:#f2eff0;}
            QLabel#hint {color:#b7b9c5;}
            QLabel#summary {background:#121317;border:1px solid #393b43;border-radius:8px;
                            padding:12px;color:#e5e6eb;}
            QLabel#problem {color:#ffae98;}
            QPushButton#connectPrimary:enabled {background:#175345;color:#dafff1;
                                                border:1px solid #368771;font-weight:600;}
            QPushButton#connectPrimary:hover {background:#246958;}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 14, 22, 12)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.message = label("", "problem")
        outer.addWidget(self.message)
        home = self.page(tr("MEMORY   /   ACCESO LOCAL"), tr("Conecta tus asistentes"),
                         tr("Vincula un perfil a cada proyecto. Puedes retirar su acceso desde aquí."))
        self.links = QListWidget()
        self.links.setAccessibleName(tr("Conexiones por proyecto"))
        self.links.currentRowChanged.connect(self.selected)
        home.addWidget(self.links, 1)
        self.details = label(tr("Todavía no tienes perfiles vinculados con el asistente."), "hint")
        home.addWidget(self.details)
        self.new = button(tr("Nueva conexión"), self.begin, True)
        self.remove = button(tr("Desconectar…"), self.confirm_remove)
        self.reload = button(tr("Actualizar"), self.refresh)
        home.addLayout(row(self.reload, self.remove, None, self.new))
        start = self.page(tr("01   /   ASISTENTE"), tr("Elige el cliente y el acceso"),
                          tr("Memory conserva el modelo, el proveedor y las demás conexiones del perfil."))
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.client = QComboBox()
        for key, name in CLIENTS.items():
            self.client.addItem(tr(name), key)
        self.space = QLineEdit("personal")
        self.client.setAccessibleName(tr("Cliente"))
        self.space.setAccessibleName(tr("Espacio de Memory"))
        self.duration = QComboBox()
        self.duration.setAccessibleName(tr("Duración del acceso"))
        for seconds, name in [(1800, tr("30 minutos")), (14400, tr("4 horas")), (28800, tr("8 horas")), (86400, tr("24 horas"))]:
            self.duration.addItem(name, seconds)
        self.dual = QCheckBox(tr("Vincular dos proyectos y solicitar confirmaciones entre ellos"))
        self.files = QCheckBox(tr("Permitir propuestas de edición de texto y recuento de líneas"))
        self.dual.toggled.connect(self.files.setVisible)
        self.files.hide()
        form.addRow(tr("Cliente"), self.client)
        form.addRow(tr("Espacio de Memory"), self.space)
        form.addRow(tr("Duración del acceso"), self.duration)
        start.addLayout(form)
        start.addWidget(self.dual)
        start.addWidget(self.files)
        start.addWidget(label(tr("Un solo perfil permite consultar recuerdos. Para dos proyectos necesitas "
                              "dos perfiles distintos. Cada chat usa el proyecto de su perfil. Las lecturas "
                              "cruzadas y las notas propuestas requieren autorización individual."), "hint"))
        start.addStretch()
        self.next = button(tr("Elegir perfiles"), self.select_profiles, True)
        start.addLayout(row(button(tr("Cancelar"), self.home), None, self.next))
        profiles = self.page(tr("02   /   PERFILES"), tr("Asigna cada perfil a su proyecto"), "")
        self.help = label("", "hint")
        profiles.addWidget(self.help)
        self.groups, self.names, self.paths, self.dirs, self.dir_rows = [], [], [], [], []
        for i in range(2):
            box = QWidget()
            layout = QVBoxLayout(box)
            layout.setContentsMargins(0, 0, 0, 0)
            project = QLineEdit()
            project.setAccessibleName(tr("Proyecto ") + str(i+1))
            project.setPlaceholderText(tr("Nombre en Memory"))
            layout.addLayout(row(label(tr("Proyecto ") + str(i+1), "section"), project))
            self.names.append(project)
            for title, collection in [(tr("Perfil"), self.paths), (tr("Archivos"), self.dirs)]:
                field = QLineEdit()
                field.setReadOnly(True)
                field.setAccessibleName(title + " · " + tr("Proyecto ") + str(i+1))
                field.setPlaceholderText(tr("Selecciona la carpeta del perfil") if collection is self.paths
                                         else tr("Carpeta privada del proyecto"))
                collection.append(field)
                line = QWidget()
                line.setLayout(row(field, button(tr("Elegir ") + title.lower() + "…",
                                                lambda _, f=field: self.browse(f))))
                line.findChild(QPushButton).setAccessibleName(
                    tr("Elegir ") + title.lower() + " · " + tr("Proyecto ") + str(i+1))
                line.layout().setContentsMargins(0, 0, 0, 0)
                layout.addWidget(line)
            self.dir_rows.append(line)
            self.groups.append(box)
            profiles.addWidget(box)
        profiles.addStretch()
        self.review = button(tr("Revisar conexión"), self.review_options, True)
        profiles.addLayout(row(button(tr("Atrás"), lambda: self.go(1)), button(tr("Cancelar"), self.home), None, self.review))
        check = self.page(tr("03   /   REVISIÓN"), tr("Comprueba los cambios antes de guardar"),
                          tr("Cierra los perfiles seleccionados. Las conversaciones de cada perfil compartirán un proyecto."))
        self.summary = label("", "summary")
        self.summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        check.addWidget(self.summary)
        self.note = label("", "hint")
        check.addWidget(self.note)
        check.addStretch()
        self.apply = button(tr("Guardar conexión"), self.commit, True)
        check.addLayout(row(button(tr("Atrás"), lambda: self.go(2)), button(tr("Cancelar"), self.home), None, self.apply))
        done = self.page(tr("CONFIGURACIÓN GUARDADA"), tr("Perfiles vinculados a Memory"),
                         tr("El servicio ha verificado el acceso. Abre de nuevo los perfiles en tu cliente."))
        self.result = label("", "summary")
        done.addWidget(self.result)
        done.addWidget(label(tr("Prueba en el chat «Consulta memory_context y dime dónde lo dejamos». "
                             "Si el cliente pregunta, permite la conexión de Memory. Mantén el panel abierto "
                             "para recibir confirmaciones."), "hint"))
        done.addStretch()
        self.finish = button(tr("Ver conexiones"), self.home, True)
        done.addLayout(row(None, self.finish))
        self.selected(-1)

    def page(self, step, title, hint):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        layout.addWidget(label(step, "step"))
        layout.addWidget(label(title, "title"))
        if hint:
            layout.addWidget(label(hint, "hint"))
        self.stack.addWidget(page)
        return layout

    def go(self, index):
        self.message.clear()
        self.stack.setCurrentIndex(index)

    def begin(self):
        for field in [*self.names, *self.paths, *self.dirs]:
            field.clear()
        self.files.setChecked(False)
        self.dual.setChecked(False)
        self.go(1)

    def home(self):
        self.go(0)
        self.refresh()

    def status(self, online):
        changed = self.online != online
        self.online = online
        self.stack.setEnabled(online and not self.pending)
        if not online:
            self.message.setText(tr("Inicia Memory y comprueba que esté en línea para gestionar las conexiones."))
        elif changed:
            self.message.clear()
            if self.isVisible():
                self.refresh()

    def refresh(self):
        if self.online and self.stack.currentIndex() == 0 and not self.pending:
            self.request("list")

    def request(self, action, **args):
        if self.pending or not self.online:
            return
        self.pending = action
        self.stack.setEnabled(False)
        self.message.setText(tr("Comprobando…") if action in ("list", "preview") else tr("Aplicando cambios…"))
        self.panel._send("desktop_links", action=action, **args)

    def select_profiles(self):
        layout = self.client.currentData()
        if getattr(self, "last_client", None) != layout:
            for field in self.paths:
                field.clear()
        self.last_client = layout
        filename = tr("opencode.json o opencode.jsonc") if layout.startswith("opencode") else FILES[layout]
        self.help.setText(tr("Elige la carpeta de configuración de ") + tr(CLIENTS[layout]) +
                          tr(" que contiene ") + filename + tr(". Si falta el archivo, Memory puede crearlo.")
                          + (tr(" Las carpetas de archivos deben ser privadas.") if self.files_allowed() else ""))
        self.groups[1].setVisible(self.dual.isChecked())
        for line in self.dir_rows:
            line.setVisible(self.files_allowed())
        self.go(2)

    def files_allowed(self):
        return self.dual.isChecked() and self.files.isChecked()

    def browse(self, field):
        layout = self.client.currentData()
        home = Path.home()
        hint = {"harness": os.environ.get("DSH_HOME", home / ".dsh"),
                "hermes": os.environ.get("HERMES_HOME", home / ".hermes")}.get(
                    layout, Path(os.environ.get("XDG_CONFIG_HOME", home / ".config")) / "opencode")
        start = field.text() or (str(hint) if field in self.paths and Path(hint).is_dir() else str(home))
        from PySide6.QtCore import QDir
        dialog = QFileDialog(self, tr("Elige una carpeta"), start)
        dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
        dialog.setFileMode(QFileDialog.FileMode.Directory)
        dialog.setOption(QFileDialog.Option.ShowDirsOnly, True)
        dialog.setFilter(dialog.filter() | QDir.Filter.Hidden)
        if dialog.exec():
            field.setText(dialog.selectedFiles()[0])

    def review_options(self):
        n = 2 if self.dual.isChecked() else 1
        self.options = dict(layout=self.client.currentData(), space=self.space.text().strip(),
                            ttl=self.duration.currentData(), projects=[w.text().strip() for w in self.names[:n]],
                            profiles=[w.text() for w in self.paths[:n]],
                            folders=[w.text() if self.files_allowed() else "" for w in self.dirs[:n]])
        if not all(self.options["profiles"] + self.options["projects"]) or (
                self.files_allowed() and not all(self.options["folders"])):
            self.message.setText(tr("Completa cada nombre y selecciona las carpetas."))
            return
        self.request("preview", options=self.options)

    def commit(self):
        self.request("apply", options=self.options, checked=self.preview)

    def selected(self, idx):
        valid = 0 <= idx < len(self.entries)
        self.remove.setEnabled(valid)
        if valid:
            opt = self.entries[idx]["options"]
            self.details.setText("  ·  ".join(f"{p} → {f}" for p, f in zip(opt["projects"], opt["profiles"])))
        else:
            self.details.setText(tr("Elige Nueva conexión para empezar."))

    def confirm_remove(self):
        link = self.entries[self.links.currentRow()]
        if self.panel._confirm(tr("Desconectar perfiles"), self.details.text() +
                tr("\nSe revocará el acceso y se retirarán las entradas de Memory si el perfil sigue intacto."),
                tr("Desconectar")):
            self.request("remove", identifier=link["id"])

    def complete(self, value, error):
        action, self.pending = self.pending, None
        self.stack.setEnabled(self.online)
        if error:
            self.message.setText(error if error != "unavailable" else
                tr("No se pudo completar. Comprueba el servicio, los permisos y las carpetas de los perfiles."))
            return
        self.message.clear()
        if action == "list":
            self.entries = value
            self.links.clear()
            for item in value:
                opt = item["options"]
                status = tr("Hasta ") + when(item["expires"]) if item["active"] else tr("Sin acceso · desconecta para renovar")
                self.links.addItem("    ·    ".join([tr(CLIENTS[opt["layout"]]), opt["space"],
                                                    " ↔ ".join(opt["projects"]), status]))
            self.links.setCurrentRow(0 if value else -1)
            self.selected(self.links.currentRow())
        elif action == "preview":
            self.preview = value
            lines = [self.client.currentText() + "    ·    " + self.options["space"] +
                     "    ·    " + self.duration.currentText()]
            for project, path, stamp, folder in zip(self.options["projects"], value["paths"],
                                                    value["files"], self.options["folders"]):
                lines.append(project + (tr("   ·   Añadir a ") if stamp is not None else tr("   ·   Crear ")) + path)
                if folder:
                    lines.append(tr("Archivos   ·   ") + folder)
            self.summary.setText("\n\n".join(lines))
            self.note.setText(tr("Acceso de lectura. ") + (tr("Confirma cada acción. Si una nota no indica destino, lo eliges tú. ")
                if self.dual.isChecked() else "") + (tr("Los archivos están desactivados. ")
                if not self.files_allowed() else tr("Solo textos privados y recuentos de líneas. ")) +
                tr("Podrás desconectar los perfiles desde este panel."))
            self.go(3)
        elif action == "apply":
            self.result.setText(self.client.currentText() + "   ·   " + " ↔ ".join(self.options["projects"])
                                + tr("\n\nAcceso hasta ") + when(value["expires"]) +
                                tr(" o hasta que se reinicie el servicio."))
            self.go(4)
        elif action == "remove":
            self.home()
