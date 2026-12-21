"""Local owner interface for viewing memories and reviewing one-shot queries."""
from __future__ import annotations

from .ui_language import tr
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import pwd
import sys
import subprocess
import time
import unicodedata

from PySide6.QtCore import QObject, QProcess, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtGui import QIcon, QShortcut, QKeySequence
from . import ui_language
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from .admin_panel_client import PanelClient
from .store import MemoryConflictError
from .profile_edit import ProfileError
from .maintenance import MaintenanceError

PAGE = 30
ROLE = Qt.ItemDataRole.UserRole
PLAIN = Qt.TextFormat.PlainText
BIDI = {'LRE', 'RLE', 'LRO', 'RLO', 'PDF', 'LRI', 'RLI', 'FSI', 'PDI'}


def _text(value, *, multiline=False):
    """Keep normal Unicode legible, with visible escapes for terminal/bidi controls."""
    result = []
    for char in str(value if value is not None else ''):
        if multiline and char in '\n\t':
            result.append(char)
        elif unicodedata.category(char) in {'Cc', 'Cf', 'Cs', 'Zl', 'Zp'} or unicodedata.bidirectional(char) in BIDI:
            result.append(json.dumps(char, ensure_ascii=True)[1:-1])
        else:
            result.append(char)
    return ''.join(result)


def _date(value, *, milliseconds=False):
    if value is None:
        return '—'
    try:
        dt = datetime.fromtimestamp(value / 1000 if milliseconds else value).astimezone()
        return dt.strftime(ui_language.date_pattern() + ' · %H:%M:%S %Z')
    except (ValueError, TypeError, OSError, OverflowError):
        return '—'


def _scope_name(project):
    return _text(project) or tr('(sin proyecto)')


def _memory_view(row):
    tags = ', '.join(_text(tag) for tag in row.get('tags', [])) or '—'
    return '\n'.join([
        _text(row.get('title')) or tr('(sin título)'), '', _text(row.get('body'), multiline=True), '',
        tr('Espacio · {}').format(_text(row.get('space'))), tr('Proyecto · {}').format(_scope_name(row.get('project'))),
        f"ID · {_text(row.get('id'))}", tr('Revisión · {}').format(_text(row.get('revision'))),
        tr('Tipo · {}').format(_text(row.get('kind'))), tr('Etiquetas · {}').format(tags),
        tr('Procedencia · {}').format(_text(row.get('source')) or '—'), tr('Importancia · {}').format(_text(row.get('importance'))),
        tr('Creado · {}').format(_date(row.get('created_ms'), milliseconds=True)),
        tr('Actualizado · {}').format(_date(row.get('updated_ms'), milliseconds=True)),
        tr('Caduca · {}').format(_date(row.get('expires_ms'), milliseconds=True)),
    ])


def _review_view(row):
    if row.get('kind') == 'multi':
        lines = [tr('Consulta a varios destinos · el propietario elige qué proyectos aportan'),
                 tr('Receptor · {}').format(_scope_name(row['recipient_project'])),
                 tr('Espacio · {}').format(_text(row['space'])),
                 tr('Cliente · {}').format(_text(row.get('client'))), tr('Sesión · {}').format(_text(row.get('session'))),
                 f"UID · {_text(row.get('peer_uid'))}", tr('Petición · {}').format(_text(row['request_id'])),
                 tr('Estado · {}').format(_state(row['state'])), tr('Modo · {}').format(_text(row.get('policy_mode')))]
        suggestions = row.get('suggestions') or []
        if suggestions:
            lines.append(tr('Sugerencias del agente · ')
                         + ', '.join(_scope_name(name) for name in suggestions))
        destinations = row.get('destinations')
        if destinations:
            lines.append(tr('Destinos aprobados · ')
                         + ', '.join(_scope_name(name) for name in destinations))
            lines.append(tr('Etiqueta de origen · ')
                         + (tr('se comparte') if row.get('show_origin_labels') else tr('no se comparte')))
        candidates = row.get('candidate_projects') or []
        if candidates:
            lines.append(tr('Candidatos del espacio · ')
                         + ', '.join(_scope_name(name) for name in candidates))
    else:
        lines = [tr('Fuente · {}').format(_scope_name(row['source_project'])),
                 tr('Receptor · {}').format(_scope_name(row['recipient_project'])),
                 tr('Espacio · {}').format(_text(row['space'])),
                 tr('Cliente · {}').format(_text(row.get('client'))), tr('Sesión · {}').format(_text(row.get('session'))),
                 f"UID · {_text(row.get('peer_uid'))}", tr('Petición · {}').format(_text(row['request_id'])),
                 tr('Estado · {}').format(_state(row['state'])), tr('Modo · {}').format(_text(row.get('policy_mode')))]
    if row.get('root') is not None:
        lines.append(tr('Raíz · ') + _text(row['root']))
    if row.get('policy_mode') == 'owner-approved':
        lines.append(tr('Esta consulta puede cruzar raíces.'))
    lines.extend(['', tr('Consulta exacta (JSON)'), json.dumps(row['query'], ensure_ascii=True), '',
                  tr('Hasta {} extractos · {} bytes').format(_text(row.get('limit')), _text(row.get('max_bytes'))),
                  tr('Caduca · {}').format(_date(row.get('expires_at')))])
    return '\n'.join(lines)


def _state(value):
    return {'pending': tr('Pendiente'), 'approved': tr('Aprobada')}.get(value, _text(value))


class _MultiDestinationDialog(QDialog):
    """Selección del propietario del conjunto exacto de destinos multi."""

    def __init__(self, parent, candidates, suggestions):
        super().__init__(parent)
        self.setWindowTitle(tr('Aprobar consulta a varios destinos'))
        layout = QVBoxLayout(self)
        intro = QLabel(tr('Elige los proyectos que aportarán recuerdos a esta consulta. '
                       'El presupuesto y la entrega son únicos para el conjunto.'))
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.boxes = {}
        if candidates:
            for name in candidates:
                box = QCheckBox(_scope_name(name))
                if name in (suggestions or []):
                    box.setChecked(True)
                layout.addWidget(box)
                self.boxes[name] = box
        else:
            hint = QLabel(tr('No hay proyectos candidatos en la base. Retira la solicitud '
                          'o inscribe recuerdos antes de aprobar una consulta multi.'))
            hint.setWordWrap(True)
            layout.addWidget(hint)
        self.labels = QCheckBox(tr('Compartir la etiqueta del proyecto de origen con cada extracto'))
        layout.addWidget(self.labels)
        buttons = QHBoxLayout()
        ok = QPushButton(tr('Continuar'))
        ok.setAutoDefault(False)
        back = QPushButton(tr('Volver'))
        ok.clicked.connect(self.accept)
        back.setDefault(True)
        back.setFocus()
        back.clicked.connect(self.reject)
        buttons.addStretch(1)
        buttons.addWidget(back)
        buttons.addWidget(ok)
        layout.addLayout(buttons)

    def choice(self):
        """(destinos, etiqueta) tras aceptar, o None si el propietario vuelve."""
        if self.exec() != QDialog.DialogCode.Accepted:
            return None
        destinations = [name for name, box in self.boxes.items() if box.isChecked()]
        if not destinations:
            return None
        return destinations, self.labels.isChecked()


class _Worker(QObject):
    finished = Signal(int, str, object, str)

    def __init__(self, factory):
        super().__init__()
        self.factory = factory
        self.client = None

    @Slot(int, str, object)
    def run(self, ticket, operation, args):
        try:
            if self.client is None:
                self.client = self.factory()
            if operation == 'status':
                mode = self.client.refresh()
                value = (mode, self.client.error)
            elif operation == 'package_action':
                from .maintenance import manage
                value = manage(self.client, **args)
            elif operation == 'package_version':
                value = self.client._rpc('capabilities').get('desktop_build')
            elif operation == 'connection_health':
                from .connection_health import inspect
                value = inspect(self.client, **args)
            elif operation == 'general_memory':
                from .general import manage_general
                value = manage_general(self.client, **args)
            elif operation == 'desktop_links':
                from .desktop_links import manage
                value = manage(self.client, **args)
            elif operation == 'projects':
                value = []
                while True:
                    page = self.client.projects(offset=len(value), limit=100)
                    value.extend(page)
                    if len(page) < 100:
                        break
            else:
                value = getattr(self.client, operation)(**args)
        except (ProfileError, MaintenanceError) as exc:
            self.finished.emit(ticket, operation, None, tr(str(exc)))
        except MemoryConflictError:
            self.finished.emit(ticket, operation, None, 'conflict')
        except Exception:
            self.finished.emit(ticket, operation, None, 'unavailable')
        else:
            self.finished.emit(ticket, operation, value, '')

    @Slot()
    def stop(self):
        try:
            if self.client is not None:
                self.client.close()
        finally:
            self.thread().quit()


_STYLE = '''
QMainWindow, QDialog, QWidget#page {background:#151619;color:#dedddd;}
QWidget {font-family:"Inter","Noto Sans",sans-serif;font-size:14px;color:#d4d4d9;}
QLabel#heading {font-size:26px;font-weight:700;color:#e5e3e1;}
QLabel#section {font-weight:600;color:#c7c7cf;}
QLabel#modeLabel {font-size:13px;font-weight:600;padding:5px 12px;border-radius:12px;background:#282a31;}
QLabel#modeLabel[mode="online"] {color:#81dcb8;background:#153b32;}
QLabel#modeLabel[mode="offline"] {color:#efc480;background:#493513;}
QLabel#modeLabel[mode="error"] {color:#ff9790;background:#451d24;}
QTabWidget::pane {border:1px solid #3b3c44;border-radius:6px;background:#1b1c21;}
QTabBar::tab {padding:8px 17px;border-bottom:3px solid transparent;color:#b5b6be;}
QTabBar::tab:selected {font-weight:700;color:#ff897f;border-bottom:3px solid #ed5a50;}
QLineEdit,QComboBox,QListWidget,QPlainTextEdit,QComboBox QAbstractItemView {background:#101115;color:#dedde0;border:1px solid #42434b;border-radius:5px;selection-background-color:#632e2a;selection-color:#f6ddd5;}
QLineEdit,QComboBox {padding:6px;min-height:20px;}
QListWidget::item {border-bottom:1px solid #30313a;padding:6px;}
QListWidget::item:selected {background:#422326;color:#f8ccbf;}
QPushButton {background:#23242b;color:#dedde0;border:1px solid #474954;padding:6px 12px;border-radius:5px;}
QPushButton:enabled:hover {background:#313139;}
QPushButton#approveRequest:enabled {background:#145443;color:#d2eddf;border-color:#206857;}
QPushButton#deleteMemory:enabled {color:#ff9188;border-color:#904743;}
QPushButton:disabled {background:#1b1b20;color:#a1a1aa;border-color:#30313a;}
QLabel:disabled,QCheckBox:disabled,QComboBox:disabled {color:#a1a1aa;}
QToolTip,QMenu {background:#23242b;color:#dedde0;border:1px solid #474954;}
QMenu::item:selected {background:#632e2a;color:#f6ddd5;}
QTabBar::tab:focus {border-bottom:3px solid #ff897f;}
QComboBox:focus,QTreeWidget:focus,QCheckBox:focus,QListWidget:focus,QPlainTextEdit:focus,
QPushButton:focus,QLineEdit:focus {border:2px solid #ffad91;border-radius:4px;}
QCheckBox:focus {padding:2px;}
'''


def _apply_dark_theme(application):
    """Set all Qt surfaces before showing the setup wizard or the main window."""
    from PySide6.QtGui import QColor, QPalette

    application.setStyle('Fusion')
    palette = application.palette()
    role = QPalette.ColorRole
    for key, value in {
        role.Window: '#151619', role.WindowText: '#dedde0',
        role.Base: '#101115', role.AlternateBase: '#1b1c21',
        role.Text: '#dedde0', role.PlaceholderText: '#a1a1aa',
        role.Button: '#26262c', role.ButtonText: '#dedde0',
        role.ToolTipBase: '#23242b', role.ToolTipText: '#dedde0',
        role.Highlight: '#703531', role.HighlightedText: '#f6ddd5',
        role.Link: '#ff978b', role.LinkVisited: '#e5aecb',
        role.Light: '#44454e', role.Midlight: '#393a43', role.Mid: '#30313a',
        role.Dark: '#101115', role.Shadow: '#09090b', role.BrightText: '#ff978b',
    }.items():
        palette.setColor(key, QColor(value))
    for key in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, key, QColor('#a1a1aa'))
    application.setPalette(palette)
    application.setStyleSheet(_STYLE)


def _label(text, name='section'):
    label = QLabel(text)
    label.setObjectName(name)
    label.setTextFormat(PLAIN)
    return label


def _button(text, name, callback):
    button = QPushButton(text)
    button.setObjectName(name)
    button.clicked.connect(callback)
    return button


def _named(widget, name):
    widget.setObjectName(name)
    return widget


class AdminPanel(QMainWindow):
    dispatch = Signal(int, str, object)
    shutdown = Signal()

    def __init__(self, client_factory=PanelClient.default, *, allow_service_start=False, poll_ms=6000, harness_registry=None, package=False):
        super().__init__()
        self.setWindowTitle(tr('SynapSyS-MemorY · Administración'))
        self.resize(990, 650)
        self.package = package
        self.installation = None
        self.allow_start = allow_service_start
        self.harness_registry = harness_registry
        self.mode = 'loading'
        self._counter = 0
        self._latest = {}
        self._manual = True
        self._busy = False
        self._closing = False
        self._project_rows = []
        self._record = self._review = None
        self._offset = 0
        self._has_next = False
        self._starter = None
        self._build()
        self._thread = QThread(self)
        self._worker = _Worker(client_factory)
        self._worker.moveToThread(self._thread)
        self.dispatch.connect(self._worker.run)
        self.shutdown.connect(self._worker.stop)
        self._worker.finished.connect(self._done)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.close)
        self._thread.start()
        self._approval = None
        self._review_timer = QTimer(self)
        self._review_timer.timeout.connect(self._check_review)
        if poll_ms > 0:
            self._review_timer.start(800)
        self._poll = QTimer(self)
        self._poll.timeout.connect(self._poll_status)
        if poll_ms > 0:
            self._poll.start(poll_ms)
        self._search_delay = QTimer(self)
        self._search_delay.setInterval(240)
        self._search_delay.setSingleShot(True)
        self._search_delay.timeout.connect(self._load_memories)
        self._controls()
        self._poll_status()

    def _build(self):
        root = _named(QWidget(), 'page')
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(22, 18, 22, 12)
        outer.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(_label('SynapSyS-MemorY', 'heading'))
        top.addStretch()
        self.mode_label = _label(tr('Conectando…'), 'modeLabel')
        top.addWidget(self.mode_label)
        self.start_button = _button(tr('Iniciar Memory'), 'startMemory', self._start_service)
        top.addWidget(self.start_button)
        if self.harness_registry is not None:
            top.addWidget(_button(tr('Vincular chat de Harness…'), 'bindHarnessChat', self._bind_harness_chat))
        top.addWidget(_button(tr('Guía de Hermes…'), 'hermesGuide', self._hermes_guide))
        refresh = _button(tr('Actualizar'), 'refreshPanel', self._refresh)
        refresh.setShortcut("F5")
        refresh.setToolTip(tr("Actualizar panel (F5)"))
        top.addWidget(refresh)
        outer.addLayout(top)
        self.tabs = _named(QTabWidget(), 'panelTabs')
        self.tabs.setAccessibleName(tr("Pestañas de administración"))
        outer.addWidget(self.tabs, 1)
        memory = QWidget()
        layout = QVBoxLayout(memory)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(10)
        filters = QHBoxLayout()
        self.spaces = _named(QComboBox(), 'spaceBox')
        self.projects = _named(QComboBox(), 'projectBox')
        self.search = _named(QLineEdit(), 'memorySearch')
        self.search.setPlaceholderText(tr('Título o contenido…'))
        self.search.setClearButtonEnabled(True)
        for title, control, weight in [(tr('Espacio'), self.spaces, 1), (tr('Proyecto'), self.projects, 1), (tr('Buscar'), self.search, 2)]:
            group = QVBoxLayout()
            group.setSpacing(3)
            caption = _label(title)
            caption.setBuddy(control)
            control.setAccessibleName(title)
            group.addWidget(caption)
            group.addWidget(control)
            filters.addLayout(group, weight)
        self.search.setToolTip(tr("Buscar recuerdos (Ctrl+F)"))
        self.search.setAccessibleDescription(tr("Buscar en los recuerdos del proyecto seleccionado"))
        self.find_shortcut = QShortcut(QKeySequence("Ctrl+F"), root)
        self.find_shortcut.activated.connect(self._find_memory)
        layout.addLayout(filters)
        self.memory_list, self.memory_detail = self._split(layout, 'memoryList', 'memoryDetail', tr('Selecciona un recuerdo para ver su contenido.'))
        footer = QHBoxLayout()
        self.prev = _button(tr('Anterior'), 'previousPage', lambda: self._page(-1))
        self.next = _button(tr('Siguiente'), 'nextPage', lambda: self._page(1))
        self.page_label = _label('')
        for widget in (self.prev, self.next, self.page_label):
            footer.addWidget(widget)
        footer.addStretch()
        self.delete = _button(tr('Borrar recuerdo…'), 'deleteMemory', self._forget)
        self.archive = _button(tr('Retirar…'), 'archiveMemory', self._archive)
        footer.addWidget(self.archive)
        footer.addWidget(self.delete)
        layout.addLayout(footer)
        self.tabs.addTab(memory, tr('Recuerdos'))
        requests = QWidget()
        request_layout = QVBoxLayout(requests)
        request_layout.setContentsMargins(14, 14, 14, 12)
        self.request_list, self.request_detail = self._split(request_layout, 'requestList', 'requestDetail', tr('Selecciona una solicitud para revisar la consulta exacta.'))
        actions = QHBoxLayout()
        actions.addStretch()
        self.deny = _button(tr('Denegar…'), 'denyRequest', lambda: self._decide('deny'))
        self.cancel = _button(tr('Cancelar solicitud…'), 'cancelRequest', lambda: self._decide('cancel'))
        self.approve = _button(tr('Aprobar consulta…'), 'approveRequest', lambda: self._decide('approve'))
        for widget in (self.deny, self.cancel, self.approve):
            actions.addWidget(widget)
        request_layout.addLayout(actions)
        self.tabs.addTab(requests, tr('Solicitudes'))
        from .connection_wizard import Connections
        self.connections = Connections(self)
        from .quick_access import QuickAccess
        self.quick = QuickAccess(self)
        self.tabs.addTab(self.quick, tr('Conexiones'))
        self.tabs.addTab(self.connections, tr('Por proyecto'))
        from .backup_panel import BackupPanel
        self.backups = BackupPanel(self)
        self.tabs.addTab(self.backups, tr('Copias'))
        if self.package:
            from .installation_panel import Installation
            self.installation = Installation(self)
            self.tabs.addTab(self.installation, tr('Instalación'))
        from .validity_panel import ValidityPanel
        self.validity = ValidityPanel(self)
        self.tabs.addTab(self.validity, tr('Vigencia'))
        from .diagnostics_panel import Diagnostics
        self.diagnostics = Diagnostics(self)
        self.tabs.addTab(self.diagnostics, tr('Diagnóstico'))
        self.connections.status(False)
        self.notice = _label('', 'notice')
        self.notice.setWordWrap(True)
        bottom = QHBoxLayout()
        bottom.addWidget(self.notice, 1)
        self.language_button = ui_language.language_button(self, self._language)
        bottom.addWidget(self.language_button)
        outer.addLayout(bottom)
        self.spaces.currentIndexChanged.connect(self._space_changed)
        self.projects.currentIndexChanged.connect(self._project_changed)
        self.search.textChanged.connect(self._search_changed)
        self.memory_list.currentItemChanged.connect(self._record_selected)
        self.request_list.currentItemChanged.connect(self._request_selected)
        self.tabs.currentChanged.connect(self._tab_changed)

    def _language(self):
        if (self._busy or self._closing or self._starter or self._approval or "review_decide" in self._latest or
                any(page.pending for page in (self.connections, self.quick, self.validity, self.backups))
                or (self.installation and self.installation.pending)):
            self.notice.setText(tr("Espera a que termine la operación en curso."))
            return
        choice = ui_language.choose(self)
        if not choice or self._closing:
            return
        # Keep the application, service client and worker alive. In-flight reads
        # for the old widgets can no longer satisfy a new request ticket.
        index = self.tabs.currentIndex()
        self._search_delay.stop()
        self._latest.clear()
        self._record = self._review = None
        self._has_next = False
        self._offset = 0
        self._project_rows = []
        self._manual = True
        self.mode = "loading"
        previous = self.takeCentralWidget()
        previous.hide()
        previous.deleteLater()
        ui_language.select(choice)
        self.setWindowTitle(tr("SynapSyS-MemorY · Administración"))
        self._build()
        self.tabs.setCurrentIndex(index)
        self.centralWidget().show()
        self.language_button.setFocus()
        self._controls()
        self._poll_status()

    def _find_memory(self):
        self.tabs.setCurrentIndex(0)
        self.search.setFocus()
        self.search.selectAll()

    def _split(self, layout, list_name, detail_name, placeholder):
        splitter = QSplitter(Qt.Orientation.Horizontal)
        listing = _named(QListWidget(), list_name)
        detail = _named(QPlainTextEdit(), detail_name)
        names = {
            'memoryList': (tr('Lista de recuerdos'), tr('Contenido del recuerdo')),
            'requestList': (tr('Solicitudes entre proyectos'), tr('Detalles de la solicitud')),
        }
        if list_name in names:
            listing.setAccessibleName(names[list_name][0])
            detail.setAccessibleName(names[list_name][1])
        detail.setReadOnly(True)
        detail.setTabChangesFocus(True)
        detail.setAccessibleDescription(tr('Solo lectura. Pulsa Tab para pasar al siguiente control.'))
        detail.setPlaceholderText(placeholder)
        detail.document().setDocumentMargin(12)
        splitter.addWidget(listing)
        splitter.addWidget(detail)
        splitter.setChildrenCollapsible(False)
        splitter.setSizes([320, 570])
        layout.addWidget(splitter, 1)
        return listing, detail

    def _send(self, op, **args):
        if not self._closing:
            self._counter += 1
            self._latest[op] = self._counter
            self.dispatch.emit(self._counter, op, args)

    def _check_review(self):
        if (self.mode == 'online' and not self._busy and 'review_next' not in self._latest
                and 'review_decide' not in self._latest
                and (self._approval is not None or QApplication.activeModalWidget() is None)):
            self._send('review_next')

    def _show_approval(self, view):
        from .approval_dialog import ApprovalDialog
        if self._approval is not None:
            if not view or self._approval.view['request_id'] != view['request_id']:
                self._approval.reject()
            return
        if (not view or view['expires_at'] <= time.time() or self.mode != 'online'
                or self._busy or QApplication.activeModalWidget() is not None):
            return
        dialog = ApprovalDialog(view, self)
        self._approval = dialog

        def finish(result):
            dialog.clock.stop()
            self._approval = None
            accept = bool(dialog.confirmed and result == QDialog.DialogCode.Accepted
                          and time.time() < view['expires_at'])
            extra = {}
            if accept and view["operation"] == "choose_note":
                extra["destination"] = dialog.choice.currentData()
            self._send('review_decide', request_id=view['request_id'],
                       review_key=view['review_key'], accept=accept, **extra)
            dialog.deleteLater()

        dialog.finished.connect(finish)
        dialog.open()
        if self.isMinimized():
            self.showNormal()
        dialog.raise_()

    def _poll_status(self):
        if 'status' not in self._latest and not self._busy:
            self._send('status')

    def _invalidate_lists(self):
        for key in ('projects', 'memories', 'get', 'requests', 'review'):
            self._latest.pop(key, None)
        self.memory_list.clear()
        self.request_list.clear()
        self._reset_record()
        self._reset_request()

    def _refresh(self):
        self._manual = True
        # A previous decision may already have queued a list reply. Do not let
        # it repopulate stale, selectable rows while status is being refreshed.
        self._invalidate_lists()
        self._poll_status()

    def _reset_record(self):
        self._latest.pop('get', None)
        self._record = None
        self.memory_detail.clear()
        self._controls()

    def _reset_request(self):
        self._latest.pop('review', None)
        self._review = None
        self.request_detail.clear()
        self._controls()

    def _controls(self):
        active = self.mode == 'online' and not self._busy
        self.start_button.setVisible(self.allow_start and self.mode == 'offline')
        self.start_button.setEnabled(self._starter is None)
        self.delete.setEnabled(active and self._record is not None)
        self.archive.setEnabled(active and self._record is not None and not self.validity.pending)
        state = self._review['state'] if self._review else None
        self.approve.setEnabled(active and state == 'pending')
        self.deny.setEnabled(active and state == 'pending')
        self.cancel.setEnabled(active and state in ('pending', 'approved'))
        self.prev.setEnabled(self._offset > 0)
        self.next.setEnabled(self._has_next)

    def _mode(self, mode, reason):
        self.mode = mode
        if mode != 'online' and self._approval is not None:
            self._approval.reject()
        self.mode_label.setText({'online': tr('En línea'), 'offline': tr('Sin conexión · solo lectura'), 'error': tr('Error de acceso')}.get(mode, tr('Conectando…')))
        self.mode_label.setProperty('mode', mode)
        self.mode_label.style().unpolish(self.mode_label)
        self.mode_label.style().polish(self.mode_label)
        self.tabs.setTabEnabled(1, mode == 'online')
        self.connections.status(mode == 'online')
        self.quick.status(mode == 'online')
        self.backups.status(mode == 'online')
        self.validity.status(mode == 'online')
        self.diagnostics.status(mode == 'online')
        if self.installation:
            self.installation.check(mode == 'online')
        if mode == 'error':
            self.notice.setText(_text(tr(reason)) or tr('No se pudo acceder a Memory.'))
        self._controls()

    @Slot(int, str, object, str)
    def _done(self, ticket, op, value, error):
        if self._closing or self._latest.get(op) != ticket:
            return
        self._latest.pop(op, None)
        if op == 'package_version':
            self.installation.version_result(value, error)
            return
        if op == 'package_action':
            self.installation.complete(value, error)
            return
        if op == 'connection_health':
            self.diagnostics.complete(value, error)
            return
        if op == 'validity':
            self.validity.complete(value, error)
            self._controls()
            return
        if op == 'backups':
            self.backups.complete(value, error)
            return
        if op == 'general_memory':
            self.quick.complete(value, error)
            return
        if op == 'desktop_links':
            self.connections.complete(value, error)
            return
        if op == 'review_next':
            self._show_approval(None if error else value)
            return
        if op == 'review_decide':
            self.notice.setText(tr('Solicitud caducada o no disponible.') if error else
                                tr('Autorización enviada. Comprueba el resultado en el chat.')
                                if value['accepted'] else tr('Operación cancelada.'))
            if not error and value['accepted']:
                QTimer.singleShot(900, self, self._refresh)
            return
        if op == 'status':
            mode, reason = ('error', '') if error else value
            changed = self.mode != mode
            self._mode(mode, reason)
            if changed:
                ui_language.announce(self.mode_label, self.mode_label.text())
            if changed or self._manual:
                self._manual = False
                self._invalidate_lists()
                if mode in ('online', 'offline'):
                    self.notice.clear()
                    self._send('projects')
                    if mode == 'online' and self.tabs.currentIndex() == 1:
                        self._send('requests')
                else:
                    self._set_projects([])
            return
        if op in ('forget', 'approve', 'deny', 'cancel'):
            self._busy = False
            self._controls()
            if op == 'forget' and (error == 'conflict' or (not error and not value)):
                self.notice.setText(tr('El recuerdo cambió o dejó de existir. Selecciónalo de nuevo para revisar su versión.'))
            elif error:
                self.notice.setText(tr('La operación no se pudo confirmar. Revisa el estado y los datos antes de repetirla.'))
            else:
                self.notice.setText({'forget': tr('Recuerdo borrado.'), 'approve': tr('Consulta aprobada.'), 'deny': tr('Solicitud denegada.'), 'cancel': tr('Solicitud cancelada.')}[op])
            if op == 'forget':
                self._load_memories()
                self._send('projects')
            else:
                self._load_requests()
            self._poll_status()
            return
        if self._manual:
            # A fresh status result will request the matching lists.
            return
        if error:
            self.notice.setText(tr('No se pudo completar la lectura. Actualiza el panel para reintentarlo.'))
            self._poll_status()
            return
        if op == 'projects':
            self._set_projects(value)
        elif op == 'memories':
            self._has_next = len(value) > PAGE
            if not value and self._offset:
                self._page(-1)
                return
            self.memory_list.clear()
            for row in value[:PAGE]:
                self._item(self.memory_list, (_text(row['title']) or _text(row['preview']) or tr('(sin título)')) + '\n' + _date(row['updated_ms'], milliseconds=True), row['id'])
            self.page_label.setText(f'{self._offset + 1}–{self._offset + min(PAGE, len(value))}' if value else tr('Sin recuerdos'))
            self._controls()
        elif op == 'get' and value:
            self._record = value
            self.memory_detail.setPlainText(_memory_view(value))
            self._controls()
        elif op == 'requests':
            self.request_list.clear()
            for row in value:
                origin = (tr('Varios destinos') if row.get('kind') == 'multi'
                          else _scope_name(row.get('source_project')))
                self._item(self.request_list, origin + ' → ' + _scope_name(row['recipient_project']) + '\n' + _state(row['state']), row['request_id'])
            if not value:
                self.request_detail.setPlaceholderText(tr('No hay solicitudes pendientes ni aprobadas.'))
        elif op == 'review':
            self._review = value
            self.request_detail.setPlainText(_review_view(value))
            self._controls()

    @staticmethod
    def _item(widget, text, key):
        item = QListWidgetItem(text)
        item.setData(ROLE, key)
        widget.addItem(item)

    def _set_projects(self, rows):
        previous = self.spaces.currentData()
        self._project_rows = rows
        self.spaces.blockSignals(True)
        self.spaces.clear()
        for name in dict.fromkeys(row['space'] for row in rows):
            self.spaces.addItem(_text(name), name)
        idx = self.spaces.findData(previous) if previous is not None else -1
        self.spaces.setCurrentIndex(max(0, idx) if rows else -1)
        self.spaces.blockSignals(False)
        self._space_changed()

    def _space_changed(self):
        old = self.projects.currentData()
        self.projects.blockSignals(True)
        self.projects.clear()
        for row in self._project_rows:
            if row['space'] == self.spaces.currentData():
                self.projects.addItem(_scope_name(row['project']), row['project'])
        idx = self.projects.findData(old) if old is not None else -1
        self.projects.setCurrentIndex(max(0, idx) if self.projects.count() else -1)
        self.projects.blockSignals(False)
        self._project_changed()

    def _project_changed(self):
        self._offset = 0
        self._load_memories()

    def _search_changed(self):
        self._offset = 0
        self._latest.pop('memories', None)
        self.memory_list.clear()
        self._reset_record()
        self._has_next = False
        self._controls()
        self._search_delay.start()

    def _page(self, direction):
        self._offset = max(0, self._offset + direction * PAGE)
        self._load_memories()

    def _scope(self):
        return {'space': self.spaces.currentData(), 'project': self.projects.currentData()}

    def _load_memories(self):
        self._latest.pop('memories', None)
        self.memory_list.clear()
        self._reset_record()
        self._has_next = False
        self.page_label.clear()
        self._controls()
        if self.projects.currentIndex() >= 0 and self.mode in ('online', 'offline'):
            self._send('memories', **self._scope(), query=self.search.text(), offset=self._offset, limit=PAGE + 1)

    def _record_selected(self, item, _old):
        self._reset_record()
        if item is not None:
            self._send('get', **self._scope(), uid=item.data(ROLE))

    def _request_selected(self, item, _old):
        self._reset_request()
        if item is not None and self.mode == 'online':
            self._send('review', request_id=item.data(ROLE))

    def _tab_changed(self, idx):
        if self.tabs.widget(idx) is self.validity:
            self.validity.refresh()
        if self.tabs.widget(idx) is self.backups:
            self.backups.refresh()
        if idx == 2:
            self.quick.refresh()
        if idx == 3:
            self.connections.refresh()
        if idx == 1:
            self._load_requests()

    def _load_requests(self):
        self.request_list.clear()
        self._reset_request()
        self.request_detail.setPlaceholderText(tr('Selecciona una solicitud para revisar la consulta exacta.'))
        if self.mode == 'online':
            self._send('requests')

    def _confirm(self, title, text, action):
        box = QMessageBox(self)
        box.setWindowTitle(title)
        box.setIcon(QMessageBox.Icon.Question)
        box.setTextFormat(PLAIN)
        box.setText(text)
        button = box.addButton(action, QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton(tr('Volver'), QMessageBox.ButtonRole.RejectRole)
        if title != tr('Cancelar solicitud'):
            cancel.setText(tr('Cancelar'))
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        cancel.setFocus()
        box.exec()
        return box.clickedButton() is button

    def _archive(self):
        row = self._record
        if self.mode != 'online' or self._busy or row is None or self.validity.pending:
            return
        summary = (tr('¿Retirar «{}» de {} / {}? Se conservará en Vigencia y dejará de aparecer en las consultas de la IA. Retirarlo no recuperará ninguna versión anterior.').format(_text(row['title']), _text(row['space']), _scope_name(row['project'])))
        if (self._confirm(tr('Retirar de las consultas'), summary, tr('Retirar')) and self._record is row
                and self.mode == 'online' and not self.validity.pending):
            self._busy = True
            self._reset_record()
            self.validity.send('archive', space=row['space'], project=row['project'],
                               uid=row['id'], revision=row['revision'])

    def _forget(self):
        row = self._record
        if self.mode != 'online' or self._busy or row is None:
            return
        summary = (tr('¿Borrar «{}» de {}?\n\nEspacio · {}\nID · {}\nRevisión · {}').format(_text(row.get('title')) or tr('(sin título)'), _scope_name(row['project']), _text(row['space']), _text(row['id']), row['revision']))
        if self._confirm(tr('Borrar recuerdo'), summary, tr('Borrar recuerdo')) and self._record is row and self.mode == 'online':
            self._busy = True
            self._reset_record()
            self._send('forget', space=row['space'], project=row['project'], uid=row['id'], expected_revision=row['revision'])

    def _decide(self, op):
        row = self._review
        if self.mode != 'online' or self._busy or row is None:
            return
        label = {'approve': tr('Aprobar consulta'), 'deny': tr('Denegar solicitud'), 'cancel': tr('Cancelar solicitud')}[op]
        text = _review_view(row)
        destinations = show_labels = None
        if op == 'approve':
            text += tr('\n\nEl chat receptor podrá conservar los extractos, aunque la coincidencia solo aparezca en el título o las etiquetas.')
            if row.get('kind') == 'multi' and row['state'] == 'pending':
                # El propietario fija el conjunto exacto y la etiqueta de origen.
                dialog = _MultiDestinationDialog(self, row.get('candidate_projects') or [],
                                                 row.get('suggestions') or [])
                choice = dialog.choice()
                if choice is None or self._review is not row or self.mode != 'online':
                    return
                destinations, show_labels = choice
                text += (tr('\n\nDestinos elegidos · ')
                         + ', '.join(_scope_name(name) for name in destinations)
                         + tr('\nEtiqueta de origen · ')
                         + (tr('se comparte') if show_labels else tr('no se comparte')))
        if self._confirm(label, text, label) and self._review is row and self.mode == 'online':
            self._busy = True
            self._reset_request()
            args = {'request_id': row['request_id']}
            if op == 'approve':
                args['review_digest'] = row['review_digest']
                if destinations is not None:
                    args['destinations'] = destinations
                    args['show_origin_labels'] = show_labels
            self._send(op, **args)

    def _bind_harness_chat(self):
        from .harness_dialog import HarnessChatDialog
        HarnessChatDialog(self.harness_registry, self).exec()

    def _hermes_guide(self):
        from .hermes_guide_dialog import HermesGuideDialog
        HermesGuideDialog(self).exec()

    def _start_service(self):
        if self._starter is not None or not self.allow_start or self.mode != 'offline':
            return
        if not self._confirm(tr('Iniciar Memory'), tr('¿Iniciar el broker de memoria del usuario?'), tr('Iniciar Memory')) or self.mode != 'offline':
            return
        self._starter = QProcess(self)
        self._starter.finished.connect(self._service_done)
        self._starter.errorOccurred.connect(self._service_done)
        self._starter.start('/usr/bin/systemctl', ['--user', 'start', 'synapsys-memory-broker.service'])
        self._controls()

    def _service_done(self, *args):
        if self._starter is None or self._starter.state() != QProcess.ProcessState.NotRunning:
            return
        ok = (not (args and isinstance(args[0], QProcess.ProcessError))
              and self._starter.exitStatus() == QProcess.ExitStatus.NormalExit
              and self._starter.exitCode() == 0)
        self._starter.deleteLater()
        self._starter = None
        self._controls()
        self.notice.setText(tr('Inicio solicitado.') if ok else tr('No se pudo iniciar el servicio de usuario.'))
        self._refresh()

    def closeEvent(self, event):
        if self.installation and self.installation.pending:
            event.ignore()
            return
        if self._thread.isRunning():
            event.ignore()
            if not self._closing:
                self._review_timer.stop()
                if self._approval is not None:
                    self._approval.reject()
                self._closing = True
                self._poll.stop()
                self._search_delay.stop()
                self.setEnabled(False)
                self.shutdown.emit()
        else:
            super().closeEvent(event)


def main(argv=None):
    parser = argparse.ArgumentParser(description=tr('Panel de administración de SynapSyS-MemorY'))
    parser.add_argument('--db', type=Path)
    parser.add_argument('--admin-socket', type=Path)
    parser.add_argument('--admin-key-file', type=Path)
    parser.add_argument('--harness-registry', type=Path, help=tr('Registro privado de proyectos de este perfil de Harness'))
    args = parser.parse_args(argv)
    paths = (args.db, args.admin_socket, args.admin_key_file)
    if any(paths) and not all(paths):
        parser.error(tr('Para un entorno personalizado, indica --db, --admin-socket y --admin-key-file'))
    application = QApplication.instance() or QApplication([sys.argv[0]])
    _apply_dark_theme(application)
    ui_language.select(ui_language.preference())
    application.setDesktopFileName('org.synapsys.MemoryPanel')
    application.setWindowIcon(QIcon(str(Path(__file__).with_name('assets') / 'org.synapsys.MemoryPanel.png')))
    factory = (lambda: PanelClient(*paths)) if all(paths) else PanelClient.default
    uid = os.geteuid()
    runtime = Path(f'/run/user/{uid}')
    local_defaults = (not any(paths) and Path.home() == Path(pwd.getpwuid(uid).pw_dir)
                      and Path(os.environ.get('XDG_RUNTIME_DIR', runtime)) == runtime
                      and Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) == Path.home() / '.config')
    from .maintenance import installed, reactivation
    from .setup_wizard import SetupDialog, needs_setup
    package = False
    if not any(paths):
        try:
            package = local_defaults and installed()
            client = PanelClient.default()
            resume = reactivation(client) if package else None
            if resume or needs_setup() or (package and not (client.admin_key_file.parent.parent /
                    'systemd/user/synapsys-memory-broker.service').exists()):
                saved = None
                while True:
                    dialog = SetupDialog(resume=resume)
                    if saved:
                        dialog.approvals.setChecked(saved[0])
                        dialog.auto_start.setChecked(saved[1])
                    result = dialog.exec()
                    if not dialog.reopen_language:
                        if result != SetupDialog.DialogCode.Accepted:
                            return 0
                        break
                    saved = (dialog.approvals.isChecked(), dialog.auto_start.isChecked())
                    ui_language.select(dialog.reopen_language)
                    dialog.deleteLater()
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError):
            QMessageBox.warning(None, tr('Instalación de Memory'),
                tr('No se pudo verificar la instalación. Comprueba el paquete y la configuración del servicio.'))
            return 1
    from .harness import DEFAULT_REGISTRY
    registry = args.harness_registry or (DEFAULT_REGISTRY if not any(paths) and DEFAULT_REGISTRY.is_file() else None)
    panel = AdminPanel(factory, allow_service_start=local_defaults, harness_registry=registry, package=package)
    panel.show()
    return application.exec()


if __name__ == '__main__':
    raise SystemExit(main())
