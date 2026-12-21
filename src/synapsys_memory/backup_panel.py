"""Owner-only desktop controls for local snapshots."""
from .ui_language import tr
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from .admin_panel import _button, _date, _label, _text
from .quick_access import Switch

KINDS = {"manual": "Manual", "daily": "Diaria", "undo": "Antes de restaurar", "install": "Instalación"}


class BackupPanel(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.online = self.ready = False
        self.pending = self.checked = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(11)
        top = QHBoxLayout()
        self.daily = Switch("dailyBackup")
        self.daily.setAccessibleName(tr("Copia automática cada 24 horas"))
        self.daily.clicked.connect(self.toggle)
        top.addWidget(self.daily)
        top.addWidget(_label(tr("Copia automática cada 24 horas")))
        top.addStretch()
        self.refresh_button = _button(tr("Actualizar"), "refreshBackups", self.refresh)
        self.create = _button(tr("Crear copia"), "createBackup", lambda: self.send("create"))
        top.addWidget(self.refresh_button)
        top.addWidget(self.create)
        layout.addLayout(top)
        help_text = _label(tr("Incluye los recuerdos de todos los proyectos. Las copias locales son privadas y "
                           "sin cifrar. Se conservan las últimas 7 diarias, 5 manuales, 3 de instalación y 3 previas a restauraciones."), "hint")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self.schedule = _label("")
        layout.addWidget(self.schedule)
        self.listing = QListWidget()
        self.listing.setAccessibleName(tr("Copias disponibles"))
        self.listing.currentItemChanged.connect(self.selected)
        layout.addWidget(self.listing, 1)
        self.folder = _label("", "hint")
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.folder.setWordWrap(True)
        layout.addWidget(self.folder)
        bottom = QHBoxLayout()
        self.notice = _label("", "hint")
        self.notice.setWordWrap(True)
        bottom.addWidget(self.notice, 1)
        self.verify = _button(tr("Verificar"), "verifyBackup", self.check)
        self.restore = _button(tr("Restaurar…"), "restoreBackup", self.confirm)
        bottom.addWidget(self.verify)
        bottom.addWidget(self.restore)
        layout.addLayout(bottom)
        self.status(False)

    def status(self, online):
        changed = self.online != online
        self.online = online
        if not online:
            self.ready = False
            self.listing.clear()
            self.folder.clear()
            self.daily.setChecked(False)
            self.schedule.setText(tr("Conecta el servicio de escritorio para administrar las copias."))
        elif changed and self.panel.tabs.currentWidget() is self:
            self.refresh()
        self.controls()

    def controls(self):
        idle = self.online and not self.pending
        active = idle and self.ready
        self.refresh_button.setEnabled(idle)
        for widget in (self.daily, self.create, self.listing):
            widget.setEnabled(active)
        self.verify.setEnabled(active and self.listing.currentItem() is not None)
        self.restore.setEnabled(active and self.checked is not None)

    def selected(self, *_):
        self.checked = None
        self.notice.setText(tr("Verifica la copia antes de restaurar.") if self.listing.currentItem() else "")
        self.controls()

    def toggle(self, enabled):
        self.daily.setChecked(not enabled)
        if enabled and not self.panel._confirm(
                tr("Activar copias diarias"),
                tr("El servicio hará copias locales aunque cierres esta ventana. Los recuerdos borrados "
                "pueden seguir en copias anteriores. Desactivar las copias no elimina las existentes."),
                tr("Activar copias")):
            return
        self.send("enable" if enabled else "disable")

    def refresh(self):
        self.send("list")

    def send(self, command, **args):
        if not self.online or self.pending:
            return
        self.pending = command
        self.checked = None
        self.controls()
        self.notice.setText(tr("Operación en curso…"))
        self.panel._send("backups", command=command, **args)

    def check(self):
        self.send("verify", name=self.listing.currentItem().data(Qt.ItemDataRole.UserRole))

    def confirm(self):
        if not self.checked:
            return
        name, count = self.checked
        label = self.listing.currentItem().text()
        if self.panel._confirm(tr("Restaurar todos los proyectos"),
                tr('{}\n\nSe reemplazarán los recuerdos de todos los proyectos por los {} registros de esta copia. Podrían reaparecer recuerdos borrados. Pausa tus chats antes de continuar. Memory guardará una copia del estado actual para que puedas volver atrás.').format(label, count),
                tr("Restaurar todos")) and self.checked == (name, count):
            self.send("restore", name=name)

    def complete(self, value, error):
        command, self.pending = self.pending, None
        if error or not self.online:
            self.ready = False
            self.schedule.setText(tr("Estado sin confirmar. Pulsa Actualizar para volver a consultar el servicio."))
            self.notice.setText(tr("Revisa la integridad de la copia, los permisos y el espacio disponible. "
                                "Comprueba el estado antes de repetir la operación."))
            self.controls()
            return
        self.ready = True
        self.daily.setChecked(value["enabled"])
        self.folder.setText(_text(value["directory"]))
        latest = next((i for i in value["items"] if i["kind"] == "daily"), None)
        if value["failed"]:
            status = tr("Falló la copia diaria. Revisa los permisos y el espacio disponible.")
        elif not value["enabled"]:
            status = tr("Copias automáticas desactivadas")
        elif not latest:
            status = tr("Primera copia pendiente de datos")
        else:
            status = tr("Última copia diaria · ") + _date(latest["when"])
        self.schedule.setText(status)
        if command == "verify":
            name = self.listing.currentItem().data(Qt.ItemDataRole.UserRole)
            self.checked = (name, value["count"])
            self.notice.setText(tr('Copia verificada · {} registros').format(value['count']))
        else:
            self.listing.clear()
            for item in value["items"]:
                title = f"{_date(item['when'])}     ·     {tr(KINDS[item['kind']])}     ·     {item['size']/1024:,.0f} KiB"
                row = QListWidgetItem(title, self.listing)
                row.setData(Qt.ItemDataRole.UserRole, item["name"])
            self.listing.setCurrentRow(0)
            if not self.listing.count():
                self.notice.setText(tr("Todavía no hay copias. Activa la copia diaria o crea una manual."))
            if command == "restore":
                self.panel._refresh()
                self.notice.setText(tr("Restauración completada. Para deshacerla, verifica la copia previa.") if
                                    value.get("cleanup", True) else tr("Restaurado. Revisa las copias antiguas."))
            if command == "create":
                self.notice.setText(tr("Copia manual creada y comprobada."))
        self.controls()
