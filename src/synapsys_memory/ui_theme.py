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
