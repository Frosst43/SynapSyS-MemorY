"""Confirmación de propietario fuera del entorno de Harness. Una decisión por acción."""
from __future__ import annotations

import math
import shlex
import time

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QFontDatabase, QTextOption
from PyQt6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

_HERRAMIENTAS = {
    'editar': 'modificar_archivo_externo',
    'comando': 'ejecutar_comando_externo',
}


def _validar(p):
    if p.accion not in _HERRAMIENTAS or p.herramienta != _HERRAMIENTAS[p.accion]:
        raise PermissionError('La operación solicitada no coincide con la herramienta')
    if p.accion == 'editar':
        if not str(p.detalle.ruta) or not all(isinstance(t, str) for t in (p.detalle.antes, p.detalle.nuevo)):
            raise PermissionError('Faltan datos de la edición')
    else:
        argv = p.detalle.argv
        if not isinstance(argv, tuple) or not argv or not argv[0] or not all(isinstance(v, str) for v in argv):
            raise PermissionError('Faltan datos del comando')


class DialogoAccion(QDialog):
    def __init__(self, p, alive, parent=None):
        _validar(p)
        super().__init__(parent)
        self.p = p
        self.alive = alive
        self.confirmada = False
        self.nombres = []
        edicion = p.accion == 'editar'
        self.setWindowTitle('SynapSyS-MemorY · Confirmación del propietario')
        self.setModal(True)
        font = QFont('DejaVu Sans')
        font.setPixelSize(14)
        self.setFont(font)
        self.setStyleSheet("""
            QDialog, QScrollArea, QWidget#contenido { background: #f5f7fa }
            QLabel { color: #172f42; background: transparent }
            QLabel#marca { color: #13644f; font-size: 12px; font-weight: 700; letter-spacing: 1px }
            QLabel#titulo { font-size: 22px; font-weight: 700 }
            QLabel#secundario, QLabel#tiempo { color: #455d70; font-size: 13px }
            QLabel#origen, QLabel#destino { font-size: 17px; font-weight: 700 }
            QLabel#destino, QLabel#nuevo { color: #08664d }
            QLabel#flecha { color: #527283; font-size: 22px }
            QLabel#campo, QLabel#nuevo { font-size: 14px; font-weight: 700 }
            QFrame#proyectos { background: #fff; border: 1px solid #d5dfe6; border-radius: 10px }
            QPlainTextEdit { background: #fff; color: #162e41; border: 1px solid #c8d5df;
                border-radius: 7px; padding: 5px 8px; selection-background-color: #215783;
                selection-color: #fff }
            QPlainTextEdit#despues { background: #f4fcf8; border-color: #8ebbaa }
            QPlainTextEdit:focus { border-color: #255f97 }
            QPushButton { min-height: 22px; padding: 8px 17px; font-weight: 600; border-radius: 8px;
                background: #fff; color: #152e42; border: 2px solid #b0bfce }
            QPushButton:hover { background: #e6edf6 }
            QPushButton#autorizar { background: #09634d; color: #fff; border-color: #09634d }
            QPushButton#autorizar:hover { background: #084f3e; border-color: #084f3e }
            QPushButton:focus { border-color: #245eae }
            QPushButton#autorizar:focus { border-color: #082f48 }
            QPushButton:disabled { background: #d7dfe7; color: #526071; border-color: #d7dfe7 }
        """)
        disponible = self.screen().availableGeometry()
        ancho = min(730, max(440, disponible.width() - 48))
        alto = min(653 if edicion else 480, max(360, disponible.height() - 68))
        self.resize(ancho, alto)
        self.setMinimumSize(min(490, ancho), min(360, alto))
        principal = QVBoxLayout(self)
        principal.setContentsMargins(23, 21, 23, 20)
        principal.setSpacing(12)

        def etiqueta(texto, estilo='secundario'):
            widget = QLabel(self)
            widget.setObjectName(estilo)
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setText(str(texto))
            widget.setWordWrap(True)
            widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            return widget

        principal.addWidget(etiqueta('SYNAPSYS-MEMORY    /    ' + str(p.origen.espacio), 'marca'))
        titulo = '¿Modificar este archivo en otro proyecto?' if edicion else '¿Ejecutar este comando en otro proyecto?'
        principal.addWidget(etiqueta(titulo, 'titulo'))
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        contenido = QWidget()
        contenido.setObjectName('contenido')
        cuerpo = QVBoxLayout(contenido)
        cuerpo.setContentsMargins(0, 0, 5, 0)
        cuerpo.setSpacing(10)
        scroll.setWidget(contenido)
        principal.addWidget(scroll, 1)

        proyectos = QFrame()
        proyectos.setObjectName('proyectos')
        par = QHBoxLayout(proyectos)
        par.setContentsMargins(16, 12, 16, 13)
        par.setSpacing(12)
        for estilo, leyenda, valor in (
            ('origen', 'Chat de origen', p.origen.proyecto),
            ('destino', 'Proyecto de destino', p.destino.proyecto),
        ):
            if self.nombres:
                flecha = etiqueta('→', 'flecha')
                flecha.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                flecha.setFixedWidth(56)
                flecha.setAlignment(Qt.AlignmentFlag.AlignCenter)
                par.addWidget(flecha)
            caja = QVBoxLayout()
            caja.setSpacing(4)
            caja.addWidget(etiqueta(leyenda))
            nombre = etiqueta(valor, estilo)
            nombre.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self.nombres.append(nombre)
            caja.addWidget(nombre)
            par.addLayout(caja, 1)
        cuerpo.addWidget(proyectos)
        proyectos.setMinimumHeight(74)

        def texto_plano(nombre, titulo, texto, lineas, estilo='campo'):
            cuerpo.addWidget(etiqueta(titulo, estilo))
            vista = QPlainTextEdit(self)
            vista.setObjectName(nombre)
            vista.setAccessibleName(titulo)
            vista.setReadOnly(True)
            vista.setTabChangesFocus(True)
            vista.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
            vista.setWordWrapMode(QTextOption.WrapMode.WrapAnywhere)
            mono = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
            mono.setPixelSize(14)
            vista.setFont(mono)
            vista.setPlainText(texto)
            vista.setFixedHeight(25 + lineas * vista.fontMetrics().lineSpacing())
            cuerpo.addWidget(vista, 0 if nombre == 'ruta' else 1)
            return vista

        def descripcion(titulo, texto):
            if not texto:
                return titulo + ' · Archivo vacío'
            final = 'con salto de línea final' if texto.endswith('\n') else 'sin salto de línea final'
            return f'{titulo} · {len(texto)} caracteres, {final}'

        if edicion:
            d = p.detalle
            self.ruta = texto_plano('ruta', 'Ruta en el proyecto de destino', str(d.ruta), 1)
            self.antes = texto_plano('antes', descripcion('Antes', d.antes), d.antes, 3)
            self.nuevo = texto_plano('despues', descripcion('Después', d.nuevo), d.nuevo, 3, 'nuevo')
            alcance = 'Solo se sustituirá el contenido de este archivo.'
        else:
            self.comando = texto_plano('comando', 'Comando completo', shlex.join(p.detalle.argv), 2)
            cuerpo.addWidget(etiqueta('Solo se monta una copia del archivo en /proyecto en modo de lectura '
                                      'dentro de un entorno aislado con Bubblewrap.'))
            alcance = 'El permiso sirve para una única ejecución.'

        principal.addWidget(etiqueta(alcance + ' Cualquier otra acción requiere otra confirmación.'))
        self.tiempo = etiqueta('', 'tiempo')
        principal.addWidget(self.tiempo)
        acciones = QHBoxLayout()
        acciones.setSpacing(10)
        acciones.addStretch(1)
        self.no = QPushButton('Cancelar', self)
        self.no.setDefault(True)
        self.no.clicked.connect(self.reject)
        self.si = QPushButton('Autorizar una vez', self)
        self.si.setObjectName('autorizar')
        self.si.setAutoDefault(False)
        self.si.clicked.connect(self.autorizar)
        acciones.addWidget(self.no)
        acciones.addWidget(self.si)
        principal.addLayout(acciones)
        self.no.setFocus()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.comprobar)
        self.timer.start(250)
        self.comprobar()

    def comprobar(self):
        try:
            self.alive()
            restante = math.floor(min(self.p.limite - time.monotonic(), self.p.caduca - time.time()) - 10)
            if restante > 0 and self.si.isEnabled():
                self.tiempo.setText(f'Se cancelará automáticamente en {restante // 60} min {restante % 60:02d} s.')
                return True
        except Exception:
            pass
        self.timer.stop()
        self.si.setEnabled(False)
        self.reject()
        return False

    def autorizar(self):
        if self.comprobar():
            self.confirmada = True
            self.accept()

    def decidir(self):
        if not self.comprobar():
            return 'rejected'
        try:
            res = self.exec()
        finally:
            self.timer.stop()
        return 'allowed-once' if res == QDialog.DialogCode.Accepted and self.confirmada and self.comprobar() else 'rejected'


def confirmar(control, canal, sid, alive, parent=None):
    """Desde el hilo del propietario, con el canal ya suscrito y el turno pendiente."""
    if QApplication.instance() is None:
        raise RuntimeError('Falta el cliente del propietario')
    p = control.revisar(sid)
    _validar(p)
    req = canal.esperar(sid, p.herramienta, p.motivo, alive)
    if req['callId'] != p.llamada or req['displayReason'] != {'en': p.vista, 'es': p.vista}:
        raise PermissionError('La operación no coincide con la tarjeta')

    def live():
        alive()
        if control.revisar(sid) != p:
            raise PermissionError('Solicitud retirada o modificada')

    dialogo = DialogoAccion(p, live, parent)
    try:
        choice = dialogo.decidir()
    finally:
        dialogo.deleteLater()
    live()
    control.decidir(p, choice)
    if not canal.responder(choice):
        raise RuntimeError('No consta el acuse del canal de aprobación')
    return choice

