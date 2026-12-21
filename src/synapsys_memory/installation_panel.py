"""Linux package operations, restricted to the default desktop installation."""
from .ui_language import tr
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
        self.version = _label(tr("Versión instalada · ") + BUILD)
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

        self.update = row(tr("Instalar una actualización"),
            tr("Elige un .deb oficial más reciente. Memory hará una copia verificada y abrirá "
            "el instalador del sistema. Después vuelve a abrir el panel."),
            tr("Elegir paquete…"), self.choose)
        self.restart = row(tr("Aplicar la versión instalada"),
            tr("Si el servicio sigue usando la versión anterior, guarda una copia y reinícialo. "
            "Pausa antes los chats. Tendrás que volver a abrir los clientes."),
            tr("Reiniciar servicio…"), self.apply)
        self.remove = row(tr("Desinstalar y conservar datos"),
            tr("Apaga los perfiles en Conexiones y retira los vínculos de Por proyecto. "
            "Se conservan los recuerdos, las copias y la configuración privada."),
            tr("Desinstalar…"), self.uninstall)
        self.notice = _label(tr("Las copias de instalación se guardan en este equipo sin cifrar."), "hint")
        self.notice.setWordWrap(True)
        self.notice.setMinimumHeight(44)
        layout.addWidget(self.notice)

    def check(self, online):
        if online and not self.probed:
            self.probed = True
            self.panel._send("package_version")

    def version_result(self, value, error):
        if not error and value != BUILD:
            self.version.setText(tr("Panel ") + BUILD + tr(" · El servicio usa otra versión"))
            self.notice.setText(tr("Para terminar la actualización, pausa tus chats y pulsa Reiniciar servicio."))
            if not self.panel._busy:
                self.panel.tabs.setCurrentWidget(self)

    def choose(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Paquete oficial de Memory"), "", "Debian (*.deb)")
        if path and self.panel._confirm(tr("Preparar la actualización"),
                tr("Usa solo el paquete oficial que hayas verificado. El nombre y la versión no garantizan "
                "su origen. Se guardará una copia de todos los proyectos antes de abrir el instalador."),
                tr("Preparar copia")):
            self.send("prepare", path)

    def apply(self):
        if self.panel._confirm(tr("Aplicar la versión instalada"),
                tr("Se guardará una copia y se reiniciará el servicio. Se cerrarán las sesiones de "
                "Memory y caducarán los permisos temporales. Pausa los chats antes de continuar."),
                tr("Guardar y reiniciar")):
            self.send("restart")

    def uninstall(self):
        if self.panel._confirm(tr("Desinstalar SynapSyS-MemorY"),
                tr("Se detendrá tu servicio y se guardará una copia local de todos tus proyectos. "
                "El sistema pedirá permiso para retirar el programa para todos los usuarios del equipo. "
                "Se conservarán los datos y la clave privada. Al reinstalar, abre el panel para reactivarlo."),
                tr("Desinstalar y conservar")):
            self.send("remove")

    def send(self, action, path=None):
        if self.pending or self.panel._busy:
            return
        self.pending, self.path = action, path
        self.panel._busy = True
        self.panel.tabs.tabBar().setEnabled(False)
        for button in self.actions:
            button.setEnabled(False)
        self.notice.setText(tr("Comprobando la instalación y protegiendo tus recuerdos…"))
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
                tr("No se pudo completar la operación. Revisa el paquete, los permisos, el disco y el servicio."))
            self.panel._refresh()
            return
        text = tr('Copia verificada · {} registros. ').format(value['count'])
        if action == "prepare":
            if QDesktopServices.openUrl(QUrl.fromLocalFile(self.path)):
                self.notice.setText(text + tr("Completa la instalación de ") + value["version"] +
                                    tr(" en el gestor del sistema. Cierra y vuelve a abrir Memory."))
            else:
                self.notice.setText(text + tr("Abre el archivo .deb con el instalador del sistema."))
        elif action == "restart":
            self.version.setText(tr("Panel y servicio actualizados · ") + BUILD)
            self.notice.setText(text + tr("Vuelve a abrir tus clientes."))
            self.panel._refresh()
        else:
            self.panel._poll.stop()
            self.panel._review_timer.stop()
            QMessageBox.information(self, tr("Memory desinstalado"), text +
                tr("Se conservan tus datos. Al reinstalar, abre el panel para reactivar Memory."))
            self.panel.close()
