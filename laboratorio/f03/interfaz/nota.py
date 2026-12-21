"""Confirmación privada del propietario. Este módulo nunca se monta en el entorno de Harness."""
from __future__ import annotations
import math,time
from PyQt6.QtCore import Qt,QTimer
from PyQt6.QtWidgets import QApplication,QDialog,QLabel,QFrame,QVBoxLayout,QHBoxLayout,QPushButton
from PyQt6.QtGui import QFont

class DialogoNota(QDialog):
    def __init__(self,p,alive,parent=None):
        super().__init__(parent)
        self.p=p
        self.alive=alive
        self.confirmada=False
        self.setWindowTitle("SynapSyS-MemorY · Confirmación del propietario")
        self.setMinimumWidth(570)
        self.setStyleSheet("""
            QDialog {background:#f7f9fc}
            QLabel {color:#15273d;background:transparent}
            QLabel#muted {color:#485b72}
            QLabel#brand {color:#12624e; font-weight:700; letter-spacing:1.2px}
            QLabel#title {font-size:23px;font-weight:700}
            QLabel#dest {font-size:17px;font-weight:700;color:#0d5845}
            QLabel#source {font-size:17px;font-weight:600}
            QFrame#card {background:white;border:1px solid #d5dfe9;border-radius:12px}
            QPushButton {padding:10px 18px;font-size:14px;font-weight:600;border-radius:8px;
                         background:#fff;color:#15273d;border:1px solid #97a8bb}
            QPushButton#allow {background:#09654c;color:white;border:1px solid #09654c}
            QPushButton:focus {border:2px solid #245eae}
            QPushButton#allow:focus {border:2px solid #0b3546}
            QPushButton:hover {background:#e2ebf6}
            QPushButton#allow:hover {background:#074c39}
        """)
        f=QFont('DejaVu Sans');f.setPixelSize(14);self.setFont(f)
        col=QVBoxLayout(self);col.setContentsMargins(26,24,26,24);col.setSpacing(14)
        def label(text,style='',size=0):
            w=QLabel(self);w.setTextFormat(Qt.TextFormat.PlainText);w.setText(text)
            w.setObjectName(style);w.setWordWrap(True)
            if size:
                f=QFont(self.font());f.setPixelSize(size);w.setFont(f)
            return w
        col.addWidget(label("SYNAPSYS-MEMORY    /    "+p.origen.espacio,'brand',12))
        col.addWidget(label("¿Guardar en el otro proyecto?",'title'))
        pair=QHBoxLayout();pair.setSpacing(14)
        self.nombres=[]
        for k,caption,proj in (('source','Desde el chat de',p.origen.proyecto),('dest','Se guardará en',p.destino.proyecto)):
            if self.nombres:pair.addWidget(label("→",'muted',22))
            box=QVBoxLayout();box.setSpacing(4);box.addWidget(label(caption,'muted',13))
            val=label(proj,k);self.nombres.append(val);box.addWidget(val);pair.addLayout(box,1)
        col.addLayout(pair)
        card=QFrame();card.setObjectName('card');content=QVBoxLayout(card);content.setContentsMargins(17,14,17,17);content.setSpacing(9)
        content.addWidget(label("Nota compartida",'muted',13))
        self.texto=label(p.texto,'',16)
        self.texto.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        content.addWidget(self.texto);col.addWidget(card)
        col.addWidget(label("Solo se autoriza esta nota. Cualquier otra escritura requiere una nueva confirmación.",'muted'))
        self.tiempo=label('','muted',13);col.addWidget(self.tiempo)
        actions=QHBoxLayout();actions.addStretch(1);actions.setSpacing(10)
        self.no=QPushButton('Cancelar');self.no.setDefault(True);self.no.clicked.connect(self.reject)
        self.si=QPushButton('Autorizar una vez');self.si.setObjectName('allow')
        self.si.setAutoDefault(False);self.si.clicked.connect(self.autorizar)
        for w in (self.no,self.si):actions.addWidget(w)
        col.addLayout(actions)
        self.no.setFocus()
        self.timer=QTimer(self);self.timer.timeout.connect(self.comprobar);self.timer.start(250)
        self.comprobar()
    def comprobar(self):
        try:
            self.alive()
            restante=math.floor(min(self.p.limite-time.monotonic(),self.p.caduca-time.time())-10)
            if restante>0:
                self.tiempo.setText(f'Se cancelará automáticamente en {restante//60} min {restante%60:02d} s.')
                return True
        except Exception:pass
        self.si.setEnabled(False);self.reject();return False
    def autorizar(self):
        if self.comprobar():
            self.confirmada=True
            self.accept()
    def decidir(self):
        if not self.comprobar():return 'rejected'
        res=self.exec()
        self.timer.stop()
        return 'allowed-once' if res==QDialog.DialogCode.Accepted and self.confirmada and self.comprobar() else 'rejected'

def confirmar(control,canal,sid,alive,parent=None):
    """Llamar en el hilo del propietario al recibir input-required, con Canal ya suscrito."""
    if QApplication.instance() is None:raise RuntimeError('Falta el cliente del propietario')
    p=control.revisar(sid)
    req=canal.esperar(sid,'crear_nota_con_confirmacion',p.motivo,alive)
    if req['callId']!=p.llamada or req['displayReason']!={'en':p.vista,'es':p.vista}:
        raise PermissionError('La operación no coincide con la tarjeta')
    def live():
        alive()
        if control.revisar(sid)!=p:raise PermissionError('Solicitud retirada')
    dialog=DialogoNota(p,live,parent)
    try:choice=dialog.decidir()
    finally:dialog.deleteLater()
    live()
    control.decidir(p,choice)
    if not canal.responder(choice):raise RuntimeError('No consta el acuse del canal de aprobación')
    return choice

