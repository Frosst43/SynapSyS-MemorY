"""Panel-only language selection. Never translate memory contents or protocol values."""
from pathlib import Path

from PySide6.QtCore import QLocale, QSettings, QStandardPaths
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QMessageBox,
                               QPushButton, QVBoxLayout)

from .ui_catalog import ENGLISH

LANGUAGES = ("system", "es", "en")
_language = "es"


def settings():
    root = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.ConfigLocation))
    return QSettings(str(root / "synapsys-memory-ui.ini"), QSettings.Format.IniFormat)


def preference():
    value = settings().value("ui/language", "system")
    return value if value in LANGUAGES else "system"


def select(choice, locale=None):
    """Select the catalog before constructing a new widget tree."""
    global _language
    if choice not in LANGUAGES:
        raise ValueError("Unsupported language")
    if choice == "system":
        name = (locale or QLocale.system().name()).split("_")[0].split("-")[0].lower()
        choice = "es" if name in ("es", "c") else "en"
    _language = choice
    return choice


def tr(template):
    return ENGLISH.get(template, template) if _language == "en" else template


def date_pattern(*, short=False):
    if _language == "en":
        return "%Y-%m-%d"
    return "%d/%m" if short else "%d/%m/%Y"


def service_error(error):
    # Localize only fixed service messages. Keep OS diagnostics and paths literal.
    message = str(error)
    for prefix in ("No se encuentra el ejecutable del entorno", "Ya existe una unidad con este nombre",
                   "El directorio debe pertenecer al usuario actual",
                   "El directorio de la clave requiere permisos 0700", "Ya existe una unidad diferente"):
        if message.startswith(prefix + ": "):
            return tr(prefix) + " · " + message[len(prefix)+2:]
    return tr(message)


def announce(widget, message):
    # Announce status changes only, never memory bodies or the countdown timer.
    from PySide6.QtGui import QAccessible
    if QAccessible.isActive():
        try:
            from PySide6.QtGui import QAccessibleAnnouncementEvent
        except ImportError:
            return
        QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(widget, message))


def language_button(parent, callback):
    button = QPushButton("Idioma / Language", parent)
    button.setObjectName("interfaceLanguage")
    button.setAccessibleName(tr("Cambiar idioma"))
    button.setToolTip(tr("Cambiar idioma (Ctrl+L)"))
    button.setShortcut("Ctrl+L")
    button.clicked.connect(callback)
    return button


def choose(parent):
    dialog = QDialog(parent)
    dialog.setWindowTitle(tr("Idioma de la interfaz"))
    layout = QVBoxLayout(dialog)
    label = QLabel(tr("Idioma de la interfaz"))
    combo = QComboBox()
    combo.setObjectName("languageChoice")
    combo.setAccessibleName(tr("Selector de idioma"))
    label.setBuddy(combo)
    combo.addItem(tr("Usar el idioma del sistema"), "system")
    combo.addItem("Español", "es")
    combo.addItem("English", "en")
    current = preference()
    combo.setCurrentIndex(combo.findData(current))
    layout.addWidget(label)
    layout.addWidget(combo)
    hint = QLabel(tr("Se actualizará la interfaz. Los cambios sin guardar en los formularios se perderán. Tus recuerdos y permisos se conservan."))
    hint.setWordWrap(True)
    hint.setMinimumWidth(360)
    layout.addWidget(hint)
    actions = QHBoxLayout()
    actions.addStretch()
    cancel = QPushButton(tr("Cancelar"))
    cancel.setDefault(True)
    cancel.clicked.connect(dialog.reject)
    apply = QPushButton(tr("Aplicar"))
    apply.setObjectName("applyLanguage")
    apply.setAutoDefault(False)
    apply.clicked.connect(dialog.accept)
    actions.addWidget(cancel)
    actions.addWidget(apply)
    layout.addLayout(actions)
    combo.setFocus()
    accepted = dialog.exec()
    dialog.deleteLater()
    if not accepted or combo.currentData() == current:
        return None
    choice = combo.currentData()
    prefs = settings()
    prefs.setValue("ui/language", choice)
    prefs.sync()
    if prefs.status() != QSettings.Status.NoError:
        QMessageBox.warning(parent, tr("Idioma"), tr("No se pudo guardar el idioma. Comprueba los permisos de configuración."))
        return None
    return choice
