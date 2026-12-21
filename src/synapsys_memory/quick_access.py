"""Quick access to shared Memory. Project-specific links stay separate."""
from .ui_language import tr
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QHBoxLayout,
                               QPushButton, QVBoxLayout, QWidget)

from .connection_wizard import label


class Switch(QCheckBox):
    def __init__(self, client):
        super().__init__()
        self.setObjectName(client + "Switch")
        self.setAccessibleName(tr("Memory en ") + client)
        self.setFixedSize(54, 32)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(.48)
        p.setPen(Qt.PenStyle.NoPen)
        if self.hasFocus():
            p.setBrush(QColor("#ff9489"))
            p.drawRoundedRect(0, 0, 54, 32, 16, 16)
        p.setBrush(QColor("#37b994" if self.isChecked() else "#575b67"))
        p.drawRoundedRect(2, 2, 50, 28, 14, 14)
        p.setBrush(QColor("#102d26" if self.isChecked() else "#f7f7fa"))
        p.drawEllipse(27 if self.isChecked() else 5, 5, 22, 22)
        p.end()


class ClientRow(QFrame):
    def __init__(self, page, key, title):
        super().__init__()
        self.setObjectName("clientRow")
        self.page, self.key, self.items = page, key, []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 10, 16, 10)
        desc = QVBoxLayout()
        heading = QHBoxLayout()
        heading.addWidget(label(title, "clientName"))
        self.status = label("", "access")
        heading.addWidget(self.status)
        heading.addStretch()
        desc.addLayout(heading)
        self.detail = label("", "hint")
        self.detail.setWordWrap(False)
        desc.addWidget(self.detail)
        layout.addLayout(desc, 1)
        self.choice = QComboBox()
        self.choice.setAccessibleName(tr("Perfil de ") + title)
        self.choice.setFixedWidth(200)
        self.choice.currentIndexChanged.connect(self.render)
        layout.addWidget(self.choice)
        self.repair = QPushButton(tr("Revisar permisos"))
        self.repair.clicked.connect(self.fix)
        layout.addWidget(self.repair)
        self.auto = QCheckBox(tr("Autoguardado"))
        self.auto.setAccessibleName(tr("Autoguardado de relevo en ") + title)
        self.auto.clicked.connect(self.change_auto)
        layout.addWidget(self.auto)
        self.toggle = Switch(key)
        self.toggle.setAccessibleDescription(tr("Activar o desactivar Memory para {}").format(title))
        self.toggle.clicked.connect(self.change)
        layout.addWidget(self.toggle)
        self.fill([])

    @staticmethod
    def profile_name(item):
        # A custom folder name may itself match a UI label.
        name = item["name"]
        return name if Path(item["folder"]).name == name else tr(name)

    def current(self):
        idx = self.choice.currentIndex()
        return self.items[idx] if 0 <= idx < len(self.items) else None

    def fill(self, items):
        prior = (self.current() or {}).get("folder")
        self.items = [x for x in items if x["client"] == self.key]
        self.choice.blockSignals(True)
        self.choice.clear()
        for item in self.items:
            name = self.profile_name(item)
            self.choice.addItem(("● " if item.get("active") else "") + name, item["folder"])
            self.choice.setItemData(self.choice.count()-1, item["folder"], Qt.ItemDataRole.ToolTipRole)
        index = self.choice.findData(prior) if prior else -1
        if index < 0:
            index = next((i for i, x in enumerate(self.items) if x.get("active")), 0)
        self.choice.setCurrentIndex(index if self.items else -1)
        self.choice.blockSignals(False)
        self.choice.setVisible(len(self.items) > 1)
        self.render()

    def render(self):
        item = self.current()
        on = bool(item and item.get("active"))
        cleanup = bool(item and item.get("identifier") and not on)
        locked = bool(item and item["protect"])
        per_folder = on and item.get("workspace_handoffs")
        self.auto.setToolTip(tr("Cada carpeta de Harness web conserva su último relevo.") if per_folder else
                             tr("Guarda el relevo en la memoria general compartida al terminar una tarea."))
        self.auto.setVisible(on)
        self.auto.setChecked(bool(on and item.get("autosave")))
        self.toggle.setChecked(on)
        self.repair.setVisible(cleanup)
        self.repair.setText(tr("Retirar entrada"))
        self.repair.setAccessibleName(tr("Retirar entrada") + " · " + self.key)
        self.toggle.setEnabled(bool(item and not cleanup and not item["problem"]))
        self.toggle.setToolTip(tr("Desactivar Memory") if on else tr("Activar Memory"))
        self.status.setText(tr("Activa") if on else tr("Sin acceso") if cleanup else tr("Desactivada") if item else tr("Sin perfil"))
        self.status.setStyleSheet("color:#86e2bd;" if on else "color:#bbbcc8;")
        if not item:
            text = tr("Abre el cliente una vez o usa la pestaña Por proyecto.")
        elif per_folder:
            text = tr("Relevos por carpeta · Notas generales compartidas")
        elif on and self.key == "harness" and Path(item["folder"]).name == "web":
            text = tr("Relevo común. Desactiva y reactiva Memory para separar carpetas.")
        elif locked:
            text = tr("Al activar, revisa los permisos de la carpeta.")
        elif cleanup:
            text = tr("Se ha revocado el acceso. Revisa la entrada pendiente.")
        else:
            text = tr(item["problem"]) or item["path"]
        home = str(Path.home()) + "/"
        if text.startswith(home):
            text = "~/" + text[len(home):]
        self.detail.setToolTip(text)
        self.detail.setText(self.detail.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, 365))
        self.choice.setToolTip((item or {}).get("folder", ""))

    def change_auto(self, enabled):
        self.auto.setChecked(not enabled)
        item = self.current()
        if not item or not item.get("active"):
            return
        per_folder = item.get("workspace_handoffs")
        if enabled and not self.page.panel._confirm(
                tr("Relevos por carpeta") if per_folder else tr("Compartir relevos automáticamente"),
                tr("Harness web guardará un resumen al terminar la tarea si lo detecta la IA. Los chats de la misma carpeta comparten el último relevo. Abre cada proyecto en su propia carpeta. Las notas generales siguen compartidas. Evita datos privados.") if per_folder else
                tr('Perfil de {} · {}\n\nAl terminar una tarea o despedirte, el asistente podrá guardar la decisión, lo hecho y el siguiente paso sin pedir permiso cada vez. Todos los perfiles de la memoria general podrán leerlos. No lo actives para trabajo privado. Depende de la IA y no se garantiza si cierras el chat de golpe.').format(self.key, self.profile_name(item)),
                tr("Activar autoguardado")):
            return
        self.page.request("auto_on" if enabled else "auto_off", item)

    def change(self, enabled):
        # The switch reflects the broker result, never an optimistic write.
        self.toggle.setChecked(not enabled)
        if enabled and self.current()["protect"]:
            self.fix()
        else:
            self.page.request("on" if enabled else "off", self.current())

    def fix(self):
        item = self.current()
        if item.get("identifier"):
            self.page.request("off", item)
        elif item["protect"]:
            paths = "\n".join(f"{p}   {mode:o} → {mode & ~0o020:o}" for p, _, _, mode in item["protect"])
            message = (tr("Estas carpetas permiten que otros miembros del grupo escriban en ellas. "
                       "Se quitará ese permiso solo en las rutas indicadas. El cambio se conserva "
                       "al desactivar Memory. No se modificarán sus archivos ni subcarpetas.\n\n") + paths)
            message += tr("\n\nDespués se comprobará el perfil y se activará Memory si es compatible.")
            if self.page.panel._confirm(tr("Proteger carpetas y activar Memory"), message, tr("Proteger y activar")):
                self.page.request("protect_on", item)


class QuickAccess(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.online = False
        self.pending = None
        self.setStyleSheet("""
            QLabel#quickTitle {font-size:23px;font-weight:700;color:#f5f2f1;}
            QLabel#clientName {font-size:17px;font-weight:600;color:#f2eff0;}
            QLabel#hint {color:#b6b9c5;font-size:13px;}
            QLabel#access {font-size:13px;font-weight:600;padding-left:9px;}
            QLabel#change {color:#93e5c4;}
            QFrame#clientRow {background:#202127;border:1px solid #393b44;border-radius:10px;}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 18, 24, 12)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(label(tr("Memoria general"), "quickTitle"), 1)
        self.reload = QPushButton(tr("Actualizar"))
        self.reload.clicked.connect(self.refresh)
        diagnostics = QPushButton(tr("Diagnóstico"))
        diagnostics.clicked.connect(lambda: self.panel.tabs.setCurrentWidget(self.panel.diagnostics))
        top.addWidget(diagnostics)
        top.addWidget(self.reload)
        layout.addLayout(top)
        layout.addWidget(label(tr("Los asistentes que actives podrán consultar y guardar notas en una misma "
                               "memoria. Al desactivarlos, tus recuerdos se conservan."), "hint"))
        self.rows = {}
        for key, title in (("harness", "Harness"), ("hermes", "Hermes"), ("opencode", "OpenCode")):
            item = ClientRow(self, key, title)
            self.rows[key] = item
            layout.addWidget(item)
        self.message = label("", "change")
        layout.addWidget(self.message)
        layout.addStretch()
        layout.addWidget(label(tr("Reabre el cliente tras cambiar las opciones. Puedes cerrar esta ventana. Prueba «continúa» en un chat nuevo. "
                               "Para separar proyectos, usa Por proyecto."), "hint"))
        self.timer = QTimer(self)
        self.timer.setInterval(60000)
        self.timer.timeout.connect(self.maintain)
        self.timer.start()
        self.status(False)

    def status(self, online):
        changed = self.online != online
        self.online = online
        self.setEnabled(online and not self.pending)
        if not online:
            self.message.setText(tr("Inicia Memory para comprobar las conexiones."))
        elif changed:
            self.message.clear()
            self.maintain()

    def maintain(self):
        if self.online and not self.pending:
            self.request("scan" if self.isVisible() else "maintain")

    def refresh(self):
        self.request("scan")

    def request(self, action, item=None):
        if not self.online or self.pending:
            return
        self.pending = action
        self.setEnabled(False)
        if action != "maintain":
            self.message.setText(tr("Comprobando perfiles…") if action == "scan" else tr("Aplicando cambios…"))
        self.panel._send("general_memory", action=action, item=item)

    def complete(self, value, error):
        operation, self.pending = self.pending, None
        self.setEnabled(self.online)
        if error:
            self.message.setStyleSheet("color:#ffac98;")
            self.message.setText(error if error != "unavailable" else
                tr("No se pudo completar. Comprueba los permisos y pulsa Actualizar."))
            return
        if operation == "maintain":
            if self.isVisible():
                self.refresh()
            return
        for row in self.rows.values():
            row.fill(value)
        self.message.setStyleSheet("color:#93e5c4;")
        self.message.setText({"auto_on": tr("Autoguardado compartido activado. Vuelve a abrir el cliente."),
                              "auto_off": tr("Autoguardado desactivado. Se conservan los relevos anteriores."),
                              "on": tr("Memory activada. Prueba «Recuerda que mi color favorito es el azul»."),
                              "off": tr("Memory desactivada. Se ha retirado el acceso."),
                              "protect_on": tr("Permisos actualizados y Memory activada.")}.get(operation, ""))
