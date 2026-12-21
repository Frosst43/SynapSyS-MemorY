"""One owner decision per exact cross-project operation."""
from .ui_language import tr
import math
import time

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget)


class ApprovalDialog(QDialog):
    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view
        self.confirmed = False
        self.setObjectName("projectApproval")
        self.setWindowTitle(tr("SynapSyS-MemorY · Confirmación del propietario"))
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setMinimumWidth(560)
        self.resize(650, 540)
        self.setStyleSheet("""
            QDialog#projectApproval {background:#151619;}
            QLabel#brand {color:#ff978b;font-weight:700;font-size:12px;}
            QWidget#scope {background:#22242a;border:1px solid #393b43;border-radius:8px;}
            QLabel#project {color:#f4f2ef;font-size:18px;font-weight:700;}
            QLabel#muted {color:#b7bac5;font-size:13px;}
            QLabel#action {color:#efefef;font-weight:700;font-size:22px;}
            QPlainTextEdit {background:#101115;color:#dedde0;padding:7px;}
            QPushButton {padding:9px 16px;}
            QPushButton#approveRequest:enabled:hover {background:#1c6b56;}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 21, 24, 20)
        layout.setSpacing(10)

        def label(value, name="muted", target=layout):
            widget = QLabel()
            widget.setObjectName(name)
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setWordWrap(True)
            widget.setText(value)
            target.addWidget(widget)
            return widget

        def field(name, content):
            widget = QPlainTextEdit()
            widget.setObjectName(name)
            widget.setReadOnly(True)
            widget.setTabChangesFocus(True)
            widget.setAccessibleName({"before": tr("Texto original"), "query": tr("Consulta exacta"),
                                      "after": tr("Texto propuesto")}[name])
            widget.setPlainText(content)
            widget.setMinimumHeight(78)
            layout.addWidget(widget, 1)

        op = view["operation"]
        label("SYNAPSYS-MEMORY    /    " + view["space"], "brand")
        label({"choose_note": tr("¿En qué proyecto guardamos esta nota?"),
               "linked_read": tr("Consultar recuerdos del proyecto vinculado"),
               "note": tr("Crear una nota en otro proyecto"), "update": tr("Corregir un recuerdo en otro proyecto"),
               "edit": tr("Modificar un archivo en otro proyecto"),
               "count_lines": tr("Contar líneas en otro proyecto")}[op], "action")
        route = QWidget()
        route.setObjectName("scope")
        cols = QHBoxLayout(route)
        for key, title in (("source", tr("Origen")), ("destination", tr("Destino"))):
            block = QVBoxLayout()
            if op == "linked_read":
                title = tr("Chat que recibe") if key == "source" else tr("Proyecto consultado")
            label(title, target=block)
            if op == "choose_note" and key == "destination":
                self.choice = QComboBox()
                self.choice.setAccessibleName(tr("Proyecto de destino"))
                self.choice.addItem(tr("Elige un proyecto…"), None)
                for project in view["choices"]:
                    self.choice.addItem(project, project)
                block.addWidget(self.choice)
            else:
                label(view[key], "project", block)
            cols.addLayout(block, 1)
            if key == "source":
                label("→", "brand", cols)
        layout.addWidget(route)
        label(tr('Cliente · {}    /    Sesión de origen · {}').format(view['client'], view['session']))
        if op == "linked_read":
            label(tr("Consulta exacta"), "section")
        elif op in ("note", "update", "choose_note"):
            label(view["title"], "section")
            if op == "update":
                label(tr('ID · {}    /    Revisión · {}').format(view['memory_id'], view['revision']))
        else:
            label(view["folder"] + "/" + view["filename"], "section")
        if "before" in view:
            label(tr("Contenido que recibirá wc por entrada estándar") if op == "count_lines" else tr("Antes"))
            field("before", view["before"])
        if op == "linked_read":
            field("query", view["text"])
            label(tr("Se enviarán al chat de origen hasta 3 extractos con un presupuesto "
                  "de 2048 bytes. Pueden permanecer en su historial."))
        elif op == "count_lines":
            label(tr("/usr/bin/wc -l    ·    Solo se devolverá el número de saltos de línea."), "section")
        else:
            label(tr("Texto de la nota") if op in ("note", "choose_note") else tr("Después"))
            field("after", view["text"])
        self.countdown = label("")
        buttons = QHBoxLayout()
        self.cancel = QPushButton(tr("Cancelar"))
        self.cancel.setObjectName("cancelReview")
        self.cancel.setDefault(True)
        self.cancel.setAccessibleDescription(tr("Cerrar sin aprobar"))
        self.cancel.clicked.connect(self.reject)
        self.allow = QPushButton(tr("Autorizar una vez"))
        self.allow.setObjectName("approveRequest")
        self.allow.setAutoDefault(False)
        self.allow.setAccessibleDescription(tr("Revisar el proyecto y autorizar solo esta acción."))
        if op == "choose_note":
            self.allow.setEnabled(False)
            self.choice.currentIndexChanged.connect(
                lambda _: self.allow.setEnabled(self.choice.currentData() in view["choices"]))
        self.allow.clicked.connect(self._approve)
        buttons.addStretch()
        buttons.addWidget(self.cancel)
        buttons.addWidget(self.allow)
        layout.addLayout(buttons)
        self.cancel.setFocus()
        self.clock = QTimer(self)
        self.clock.timeout.connect(self._tick)
        self.clock.start(250)
        self._tick()

    def _tick(self):
        left = math.ceil(self.view["expires_at"] - time.time())
        if left <= 0:
            self.allow.setEnabled(False)
            self.reject()
            return False
        self.countdown.setText(tr('Solo para esta acción. Se cancelará en {} s.').format(left))
        return True

    def _approve(self):
        if self.isVisible() and self.allow.isEnabled() and self._tick():
            self.confirmed = True
            self.accept()
