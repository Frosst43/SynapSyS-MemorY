"""Private history and conflict resolution for the authenticated desktop owner."""
from .ui_language import tr
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QHBoxLayout, QListWidgetItem, QVBoxLayout, QWidget

from .admin_panel import _button, _date, _label, _text, _scope_name

STATES = {"conflict": "En conflicto", "superseded": "Retirado", "expired": "Caducado"}
KINDS = {"decision": "Decisión", "preference": "Preferencia", "summary": "Resumen",
         "task": "Tarea", "fact": "Nota", "episode": "Episodio"}


def _key(row):
    return dict(space=row["space"], project=row["project"], uid=row["id"], revision=row["revision"])


def _place(row):
    return _text(row["space"]) + "  /  " + _scope_name(row["project"])


class ValidityPanel(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.online = self.more = False
        self.pending = self.record = self.detail = None
        self.offset = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(17, 14, 17, 14)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(_label(tr("Versiones fuera de las consultas de la IA")))
        top.addStretch()
        self.reload = _button(tr("Actualizar"), "refreshValidity", self.refresh)
        top.addWidget(self.reload)
        layout.addLayout(top)
        help_text = _label(tr("Si dos decisiones o preferencias del mismo proyecto comparten título y difieren, "
                           "ambas quedan en revisión. Elige la que debe utilizar el asistente."), "hint")
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self.listing, self.viewer = panel._split(layout, "versionList", "versionText",
                                                tr("Selecciona un recuerdo para revisar su contenido."))
        self.listing.currentItemChanged.connect(self.selected)
        self.listing.setAccessibleName(tr("Recuerdos sin vigencia"))
        self.viewer.setAccessibleName(tr("Detalle de la versión seleccionada"))
        self.notice = _label("", "hint")
        self.notice.setWordWrap(True)
        layout.addWidget(self.notice)
        row = QHBoxLayout()
        self.prev = _button(tr("Anterior"), "versionsPrevious", lambda: self.page(-30))
        self.next = _button(tr("Siguiente"), "versionsNext", lambda: self.page(30))
        self.delete = _button(tr("Borrar…"), "deleteVersion", lambda: self.decide(False))
        self.resolve = _button(tr("Usar esta versión…"), "chooseVersion", lambda: self.decide(True))
        for button in (self.prev, self.next, None, self.delete, self.resolve):
            if button is None:
                row.addStretch()
            else:
                row.addWidget(button)
        layout.addLayout(row)
        self.status(False)

    def controls(self):
        idle = self.online and not self.pending
        active = idle and self.record is not None and self.detail is not None
        self.prev.setEnabled(idle and self.offset > 0)
        self.next.setEnabled(idle and self.more)
        self.reload.setEnabled(idle)
        self.listing.setEnabled(idle)
        self.delete.setEnabled(active)
        self.resolve.setEnabled(active and self.detail["status"] == "conflict")

    def _clear(self):
        # Qt can select the next stale row while removing the current one.
        # Do not let a detail request displace the new history page.
        with QSignalBlocker(self.listing):
            self.listing.clear()
        self.record = self.detail = None
        self.viewer.clear()
        self.controls()

    def status(self, online):
        changed = online != self.online
        self.online = online
        if not online:
            self._clear()
            self.notice.setText(tr("Conecta el servicio de Memory para revisar las versiones."))
        elif changed and self.panel.tabs.currentWidget() is self:
            self.refresh()
        self.controls()

    def send(self, command, **args):
        if self.pending or not self.online:
            return
        self.pending = command
        self.controls()
        self.panel._send("validity", command=command, **args)

    def page(self, delta):
        self.offset = max(0, self.offset + delta)
        self.refresh()

    def refresh(self):
        if not self.pending and self.online:
            self._clear()
            self.send("list", offset=self.offset)

    def selected(self, item, *_):
        self.viewer.clear()
        self.record = item.data(Qt.ItemDataRole.UserRole) if item else None
        self.detail = None
        self.controls()
        if self.record:
            self.send("detail", **_key(self.record))

    def decide(self, resolve):
        row, detail = self.record, self.detail
        if not row or not detail or self.pending:
            return
        args = _key(row)
        if resolve:
            title, action = tr("Resolver conflicto"), tr("Usar esta versión")
            text = (tr('Esta versión volverá a las consultas de la IA. Las otras alternativas de este asunto quedarán retiradas ({}).').format(detail['others']))
            args["stamp"] = detail["stamp"]
        else:
            title, action = tr("Borrar del historial"), tr("Borrar")
            text = tr("Se borrará esta versión. Las copias existentes podrían conservarla.")
        summary = tr('{}\n{} · Revisión {}\n\n').format(_place(row), _text(row['title']), row['revision'])
        summary += _text(detail["body"][:320], multiline=True) + ("…" if len(detail["body"])>320 else "")
        if (self.panel._confirm(title, summary + "\n\n" + text, action)
                and self.record is row and self.detail is detail):
            self.send("resolve" if resolve else "delete", **args)

    def complete(self, value, error):
        command, self.pending = self.pending, None
        self.controls()
        if command == "archive":
            self.panel._busy = False
            self.panel._controls()
            self.panel._refresh()
            self.panel.notice.setText(tr("No se pudo retirar. Revisa la versión.") if error else
                                      tr("Recuerdo retirado. Puedes consultarlo en Vigencia."))
            return
        if not self.online:
            return
        if error:
            self.detail = None
            self.viewer.clear()
            self.notice.setText(tr("Las versiones han cambiado o el servicio no está disponible. Pulsa Actualizar."))
            self.controls()
            return
        if command == "list":
            self.more = value["more"]
            if not value["rows"] and self.offset:
                self.page(-30)
                return
            for row in value["rows"]:
                item = QListWidgetItem(tr(STATES[row["status"]]) + "   ·   " + _place(row) +
                                       "\n" + _text(row["title"]), self.listing)
                item.setData(Qt.ItemDataRole.UserRole, row)
            self.notice.setText(tr("Selecciona una versión para ver los detalles.") if value["rows"] else
                                tr("No hay conflictos ni versiones retiradas o caducadas."))
            self.controls()
            self.listing.setCurrentRow(0)
        elif command == "detail":
            if not self.record:
                return
            row = self.record
            self.detail = value
            lines = [tr(STATES[value["status"]]) + "   ·   " + _place(row),
                     tr(KINDS.get(row["kind"], row["kind"])) + "   ·   " + _text(row["title"]),
                     tr('Revisión {}   ·   ').format(row['revision']) + _date(row["updated_ms"], milliseconds=True),
                     tr("Origen · ") + _text(value["source"]), "", _text(value["body"], multiline=True)]
            if value.get("alternatives"):
                lines.extend(["", tr("Otras alternativas · vista previa"), *[
                    "• " + _text(s, multiline=True) for s in value["alternatives"]]])
            self.viewer.setPlainText("\n".join(lines))
            self.notice.setText(tr("Solo la versión elegida volverá a las consultas de este proyecto.")
                if value["status"]=="conflict" else
                tr("Esta versión queda fuera de las búsquedas y del contexto de los asistentes."))
            self.controls()
        else:
            self.panel._refresh()
            self.offset = 0
            self.refresh()
