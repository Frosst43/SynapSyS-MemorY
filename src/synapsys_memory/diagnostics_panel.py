"""Owner-only connection diagnostics. No tool calls or automatic repairs."""
from .ui_language import date_pattern, tr
from datetime import datetime

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from .connection_wizard import CLIENTS, button, label, row

STATES = {
    "missing": ("Sin detectar", "Abre el cliente una vez. Si utiliza otra carpeta, elige el perfil en Por proyecto."),
    "detected": ("Detectado", "Hay un perfil disponible. Activa Memory en Conexiones para compartir recuerdos."),
    "review": ("Revisar perfil", "Revisa los permisos o una conexión existente en Conexiones."),
    "changed": ("Perfil modificado", "El archivo ya no coincide con la configuración aprobada. Revisa Conexiones."),
    "expired": ("Caducada", "El permiso ha vencido. Revisa la conexión antes de autorizar una sesión nueva."),
    "inactive": ("Sin sesión", "No hay un permiso activo. Comprueba el interruptor o la conexión por proyecto."),
    "invalid": ("Sin verificar", "Comprueba la versión del servicio, la configuración y los permisos del perfil."),
    "connector": ("Revisar conector", "Comprueba la instalación de Memory y vuelve a abrir el cliente."),
    "revoked": ("Revocada", "El acceso está retirado. No se volverá a activar desde esta pestaña."),
    "valid": ("Válida", "La sesión responde. Aún no se ha recibido una llamada MCP en esta sesión. "
              "Abre un chat y pide «Consulta los recuerdos recientes con memory_recent»."),
}
RESULTS = {"ok": "Correcta", "empty": "Sin datos", "review": "Revisar", "error": "Error",
           "cancelled": "Cancelada", "expired": "Caducada"}
SCOPES = {"general": "General", "project": "Proyecto", "unlinked": "—", "unknown": "—"}


class Diagnostics(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.online = self.pending = self.confirming = False
        self.rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(12)
        self.reload = button(tr("Comprobar ahora"), self.refresh)
        self.clock = label("", "hint")
        self.clock.setWordWrap(False)
        layout.addLayout(row(label(tr("Estado de las conexiones"), "section"), None, self.clock, self.reload))
        layout.addWidget(label(tr("Una sesión válida permite el acceso. La última llamada indica si el conector "
                               "recibió una petición de herramienta en esa sesión."), "hint"))
        self.table = QTreeWidget()
        self.table.setAccessibleName(tr("Diagnóstico por conexión de escritorio"))
        self.table.setRootIsDecorated(False)
        self.table.setMinimumHeight(190)
        self.table.setHeaderLabels([tr("Cliente"), tr("Ámbito"), tr("Sesión"), tr("Última llamada MCP"), tr("Resultado"), tr("Hora local")])
        self.table.setStyleSheet("""
            QTreeWidget {background:#121317;border:1px solid #373942;border-radius:8px;outline:0;}
            QTreeWidget::item {height:46px;padding:0 6px;}
            QTreeWidget::item:selected {background:#302d37;}
            QHeaderView::section {background:#24262d;color:#d4d7e2;border:none;padding:10px 6px;}
        """)
        header = self.table.header()
        header.setStretchLastSection(False)
        for i in range(6):
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch if i == 3 else
                                        QHeaderView.ResizeMode.ResizeToContents)
        self.table.currentItemChanged.connect(self.selected)
        layout.addWidget(self.table, 1)
        self.help = label("", "hint")
        self.cleanup = button(tr("Reparar entrada…"), self.repair)
        help_row = row(self.help, self.cleanup)
        help_row.setStretch(0, 1)
        layout.addLayout(help_row)
        layout.addWidget(label(tr("Se actualiza cada 5 segundos. El servicio conserva solo la última operación "
                               "de cada sesión, sin consultas ni respuestas."), "hint"))
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.refresh)
        self.status(False)

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start()
        self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def status(self, online):
        changed = online != self.online
        self.online = online
        if not online:
            self.rows = []
            self.table.clear()
            self.clock.clear()
            self.help.setText(tr("Inicia el servicio de Memory para comprobar las sesiones."))
        self.controls()
        if changed and online and self.isVisible():
            self.refresh()

    def controls(self):
        idle = self.online and not self.pending and not self.confirming
        self.reload.setEnabled(idle)
        self.cleanup.setEnabled(idle)
        self.cleanup.setVisible(bool(self.current().get("repair")))

    def current(self):
        i = self.table.indexOfTopLevelItem(self.table.currentItem())
        return self.rows[i] if 0 <= i < len(self.rows) else {}

    def selected(self, *_):
        item = self.current()
        self.controls()
        if not item:
            return
        text = tr(STATES[item["state"]][1])
        if item.get("repair"):
            text += tr(" Puedes retirar la entrada de Memory y conservar los demás ajustes.")
        if item["last"]:
            status = item["last"]["status"]
            text = {"error": tr("La llamada falló. Revisa los argumentos y vuelve a abrir el cliente si se repite."),
                    "review": tr("El resultado requiere revisión. Comprueba la vigencia del recuerdo o del relevo."),
                    "empty": tr("La herramienta respondió correctamente sin encontrar datos."),
                    "cancelled": tr("La petición se canceló. No se reintentará automáticamente."),
                    "expired": tr("La petición caducó. Solicítala otra vez si todavía es necesaria.")}.get(
                        status, tr("El conector atendió la llamada. Esto no confirma que la IA haya usado la respuesta."))
        self.help.setText(text)

    def refresh(self):
        if self.online and not self.pending and not self.confirming:
            self.pending = True
            self.controls()
            self.panel._send("connection_health")

    def repair(self):
        item = self.current()
        if self.pending or not self.online or not item.get("repair"):
            return
        self.confirming = True
        self.controls()
        try:
            title = self.table.currentItem().text(0)
            accepted = self.panel._confirm(tr("Reparar entrada de ") + title,
                tr("Se retirará únicamente la entrada de Memory del perfil seleccionado. "
                "Los demás ajustes y los recuerdos se conservan. El acceso seguirá revocado."),
                tr("Retirar entrada"))
        finally:
            self.confirming = False
            self.controls()
        if accepted and self.online and item is self.current():
            self.pending = True
            self.controls()
            self.panel._send("connection_health", ticket=item["repair"])

    def complete(self, value, error):
        self.pending = False
        if not self.online:
            return
        old = self.table.indexOfTopLevelItem(self.table.currentItem())
        self.rows = [] if error else value
        with QSignalBlocker(self.table):
            self.table.clear()
            counts = {}
            for item in self.rows:
                name = tr(CLIENTS.get(item["client"], tr("Desconocido")))
                counts[name] = counts.get(name, 0) + 1
                if counts[name] > 1:
                    name += f" · {counts[name]}"
                event = item["last"]
                data = [name, tr(SCOPES[item["scope"]]), tr(STATES[item["state"]][0])]
                if event:
                    data += [event["tool"], tr(RESULTS[event["status"]]),
                             datetime.fromtimestamp(event["at"]).strftime(date_pattern(short=True) + " %H:%M:%S")]
                else:
                    data += [tr("Sin llamadas") if item["state"] == "valid" else "—", "—", "—"]
                entry = QTreeWidgetItem(self.table, data)
                entry.setForeground(2, QColor("#87e6bf" if item["state"] == "valid" else "#efc480"))
                if event:
                    entry.setForeground(4, QColor("#87e6bf" if event["status"] in ("ok", "empty") else "#ffac98"))
            if self.rows:
                self.table.setCurrentItem(self.table.topLevelItem(max(0, min(old, len(self.rows)-1))))
        if error:
            self.help.setText(tr("No se pudo verificar el estado. Comprueba el servicio y actualiza la lista."))
            self.clock.clear()
        else:
            self.clock.setText(tr("Última comprobación · ") + datetime.now().strftime("%H:%M:%S"))
            self.selected()
        self.controls()
