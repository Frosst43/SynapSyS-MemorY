"""Linux package operations, restricted to the default desktop installation."""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from .admin_panel import _button, _label
from .maintenance import BUILD


class Installation(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.pending = self.path = None
        self.probed = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(14)
        self.version = _label("Versión instalada · " + BUILD)
        layout.addWidget(self.version)
        self.actions = []
        def row(title, text, action, callback):
            box = QHBoxLayout()
            column = QVBoxLayout()
            column.addWidget(_label(title))
            description = _label(text, "hint")
            description.setWordWrap(True)
            column.addWidget(description)
            box.addLayout(column, 1)
            button = _button(action, "package" + str(len(self.actions)), callback)
            button.setMinimumWidth(210)
            self.actions.append(button)
            box.addWidget(button)
            layout.addLayout(box, 1)
            return button

        self.update = row("Instalar una actualización",
            "Elige un .deb oficial más reciente. Memory hará una copia verificada y abrirá "
            "el instalador del sistema. Después vuelve a abrir el panel.",
            "Elegir paquete…", self.choose)
        self.restart = row("Aplicar la versión instalada",
            "Si el servicio sigue usando la versión anterior, guarda una copia y reinícialo. "
            "Pausa antes los chats. Tendrás que volver a abrir los clientes.",
            "Reiniciar servicio…", self.apply)
        self.remove = row("Desinstalar y conservar datos",
            "Apaga los perfiles en Conexiones y retira los vínculos de Por proyecto. "
            "Se conservan los recuerdos, las copias y la configuración privada.",
            "Desinstalar…", self.uninstall)
        self.notice = _label("Las copias de instalación se guardan en este equipo sin cifrar.", "hint")
        self.notice.setWordWrap(True)
        self.notice.setMinimumHeight(44)
        layout.addWidget(self.notice)

    def check(self, online):
        if online and not self.probed:
            self.probed = True
            self.panel._send("package_version")

    def version_result(self, value, error):
        if not error and value != BUILD:
            self.version.setText("Panel " + BUILD + " · El servicio usa otra versión")
            self.notice.setText("Para terminar la actualización, pausa tus chats y pulsa Reiniciar servicio.")
            if not self.panel._busy:
                self.panel.tabs.setCurrentWidget(self)

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, "Paquete oficial de Memory", "", "Debian (*.deb)")
        if path and self.panel._confirm("Preparar la actualización",
                "Usa solo el paquete oficial que hayas verificado. El nombre y la versión no garantizan "
                "su origen. Se guardará una copia de todos los proyectos antes de abrir el instalador.",
                "Preparar copia"):
            self.send("prepare", path)

    def apply(self):
        if self.panel._confirm("Aplicar la versión instalada",
                "Se guardará una copia y se reiniciará el servicio. Se cerrarán las sesiones de "
                "Memory y caducarán los permisos temporales. Pausa los chats antes de continuar.",
                "Guardar y reiniciar"):
            self.send("restart")

    def uninstall(self):
        if self.panel._confirm("Desinstalar SynapSyS-MemorY",
                "Se detendrá tu servicio y se guardará una copia local de todos tus proyectos. "
                "El sistema pedirá permiso para retirar el programa para todos los usuarios del equipo. "
                "Se conservarán los datos y la clave privada. Al reinstalar, abre el panel para reactivarlo.",
                "Desinstalar y conservar"):
            self.send("remove")

    def send(self, action, path=None):
        if self.pending or self.panel._busy:
            return
        self.pending, self.path = action, path
        self.panel._busy = True
        self.panel.tabs.tabBar().setEnabled(False)
        for button in self.actions:
            button.setEnabled(False)
        self.notice.setText("Comprobando la instalación y protegiendo tus recuerdos…")
        self.panel._controls()
        self.panel._send("package_action", action=action, path=path)

    def complete(self, value, error):
        action, self.pending = self.pending, None
        self.panel._busy = False
        self.panel.tabs.tabBar().setEnabled(True)
        for button in self.actions:
            button.setEnabled(True)
        self.panel._controls()
        if error:
            self.notice.setText(error if error != "unavailable" else
                "No se pudo completar la operación. Revisa el paquete, los permisos, el disco y el servicio.")
            self.panel._refresh()
            return
        text = f"Copia verificada · {value['count']} registros. "
        if action == "prepare":
            if QDesktopServices.openUrl(QUrl.fromLocalFile(self.path)):
                self.notice.setText(text + "Completa la instalación de " + value["version"] +
                                    " en el gestor del sistema. Cierra y vuelve a abrir Memory.")
            else:
                self.notice.setText(text + "Abre el archivo .deb con el instalador del sistema.")
        elif action == "restart":
            self.version.setText("Panel y servicio actualizados · " + BUILD)
            self.notice.setText(text + "Vuelve a abrir tus clientes.")
            self.panel._refresh()
        else:
            self.panel._poll.stop()
            self.panel._review_timer.stop()
            QMessageBox.information(self, "Memory desinstalado", text +
                "Se conservan tus datos. Al reinstalar, abre el panel para reactivar Memory.")
            self.panel.close()
