from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

RESOURCES = (Path(__file__).resolve().parent.parent / "resources").as_posix()

THEMES = {
    "dark": {
        "window": "#17181f",
        "base": "#1f2029",
        "alt": "#242531",
        "card": "#1d1e27",
        "text": "#ececf3",
        "muted": "#9c9db0",
        "border": "#33354a",
        "strong": "#444763",
        "field": "#4b4e6a",
        "button": "#272838",
        "hover": "#30324a",
        "accent": "#8b6cff",
        "accent2": "#22c3ff",
        "green": "#2fd08a",
        "amber": "#ffb547",
        "danger": "#ef4b5c",
        "selection": "rgba(139, 108, 255, 0.35)",
        "selected": "#ffffff",
        "meter": "#13141a",
        "tick": "#5a5d78",
        "canvas": "#101116",
    },
    "light": {
        "window": "#f3f4fb",
        "base": "#ffffff",
        "alt": "#f7f7fd",
        "card": "#ffffff",
        "text": "#1c1d29",
        "muted": "#6b6d80",
        "border": "#dcdeec",
        "strong": "#bdb3f5",
        "field": "#c4c6dc",
        "button": "#ffffff",
        "hover": "#eceaff",
        "accent": "#6a4cff",
        "accent2": "#0aa7e6",
        "green": "#1fa86c",
        "amber": "#e0920f",
        "danger": "#e03e50",
        "selection": "rgba(106, 76, 255, 0.18)",
        "selected": "#1c1d29",
        "meter": "#e3e4ef",
        "tick": "#a5a8c0",
        "canvas": "#e4e5f0",
    },
}

COLORS = dict(THEMES["dark"])

STYLE = Template("""
QMainWindow, QDialog { background: $window; }
QMainWindow::separator { background: $window; width: 6px; height: 6px; }
QWidget { color: $text; font-size: 10pt; }
QLabel { background: transparent; }
QLabel#sub { color: $muted; font-size: 8pt; }
QLabel#gain { font-family: monospace; font-weight: 600; font-size: 9pt; }
QLabel#section { color: $accent; font-weight: 800; font-size: 9pt; }
QLabel#status { color: $muted; }
QLabel#live { color: $danger; font-weight: 800; }
QLabel#rec { color: $danger; font-weight: 800; }

QDockWidget { titlebar-close-icon: none; titlebar-normal-icon: none; }
QDockWidget::title { background: $window; padding: 6px 10px; text-align: left; font-weight: 800; color: $muted; }
QFrame#card { background: $card; border: 1px solid $border; border-radius: 14px; }
QFrame#panel { background: $base; border: 1px solid $border; border-radius: 12px; }
QFrame#panel QListWidget { background: transparent; border: none; border-radius: 0; }
QFrame#panelBar { background: transparent; border: none; border-top: 1px solid $border; }
QFrame#previewCard { background: $canvas; border: 1px solid $border; border-radius: 14px; }
QFrame#contextBar { background: $card; border: 1px solid $border; border-radius: 12px; }
QFrame#strip { background: $card; border: 1px solid $border; border-radius: 14px; border-top: 3px solid $accent; }
QFrame#strip[kind="output"] { border-top: 3px solid $accent2; }
QFrame#strip:hover { border-color: $strong; }
QFrame#row { background: transparent; border-radius: 8px; }

QPushButton { background: $button; color: $text; border: 1px solid $border; border-radius: 9px;
    padding: 6px 12px; min-height: 18px; }
QPushButton:hover { border-color: $accent; background: $hover; }
QPushButton:pressed { background: $accent; color: white; }
QPushButton:disabled { color: $muted; }
QPushButton#primary { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $accent, stop:1 $accent2);
    color: white; border: none; font-weight: 700; padding: 8px 18px; }
QPushButton#primary:hover { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #9b82ff, stop:1 #4dd0ff); }
QPushButton#control { font-weight: 700; padding: 9px 14px; text-align: left; }
QPushButton#control[active="true"] { background: $danger; border-color: $danger; color: white; }
QPushButton#key { font-weight: 600; padding: 5px 12px; }
QPushButton#key:focus { border-color: $accent; }
QPushButton#mute { font-weight: 800; }
QPushButton#mute:checked { background: $danger; border-color: $danger; color: white; }

QToolButton { background: $button; color: $text; border: 1px solid $border; border-radius: 8px; padding: 4px 8px; }
QToolButton:hover { border-color: $accent; background: $hover; }
QToolButton:pressed { background: $accent; color: white; }
QToolButton::menu-indicator { image: none; width: 0; }
QToolButton#flat { background: transparent; border: 1px solid transparent; padding: 3px; }
QToolButton#flat:hover { background: $hover; border-color: $border; }
QToolButton#add { font-weight: 800; }
QToolButton#add:hover { background: $accent; color: white; }

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit { background: $base; color: $text;
    border: 1px solid $border; border-radius: 8px; padding: 4px 8px; selection-background-color: $accent; }
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QPlainTextEdit:hover { border-color: $field; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus { border-color: $accent; }
QComboBox::drop-down { border: none; width: 18px; }
QComboBox::down-arrow { image: url($res/chevron-down.svg); width: 10px; height: 10px; }
QSpinBox::up-button, QSpinBox::down-button { border: none; width: 16px; background: transparent; }
QSpinBox::up-arrow { image: url($res/chevron-up.svg); width: 9px; height: 9px; }
QSpinBox::down-arrow { image: url($res/chevron-down.svg); width: 9px; height: 9px; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover { background: $hover; border-radius: 4px; }
QComboBox QAbstractItemView { background: $base; color: $text; border: 1px solid $border; padding: 4px;
    selection-background-color: $accent; selection-color: white; outline: 0; }
QComboBox QAbstractItemView::item { min-height: 24px; padding: 2px 6px; }

/* Room for the whole handle. Qt only reserves space for its own, smaller one. */
QSlider:vertical { min-width: 28px; }
QSlider:horizontal { min-height: 22px; }
QSlider::groove:vertical { width: 6px; background: $base; border: 1px solid $border; border-radius: 3px; }
QSlider::add-page:vertical { border-radius: 3px;
    background: qlineargradient(x1:0, y1:1, x2:0, y2:0, stop:0 $accent, stop:1 $accent2); }
QSlider::sub-page:vertical { background: transparent; }
QSlider::handle:vertical { background: white; border: 3px solid $accent; height: 12px; width: 18px;
    margin: 0 -9px; border-radius: 8px; }
QSlider::handle:vertical:hover { border-color: $accent2; }
QSlider::groove:horizontal { height: 6px; background: $border; border-radius: 3px; }
QSlider::sub-page:horizontal { border-radius: 3px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $accent, stop:1 $accent2); }
QSlider::handle:horizontal { background: white; border: 3px solid $accent; width: 12px; height: 12px;
    margin: -6px 0; border-radius: 9px; }

QCheckBox { spacing: 8px; }
QCheckBox::indicator, QListWidget::indicator { width: 16px; height: 16px; border-radius: 5px;
    border: 1px solid $border; background: $base; }
QCheckBox::indicator:hover, QListWidget::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked, QListWidget::indicator:checked { background: $accent; border-color: $accent;
    image: url($res/check.svg); }

QListWidget { background: $base; color: $text; border: 1px solid $border; border-radius: 12px; padding: 4px;
    outline: 0; }
QListWidget::item { padding: 6px; border-radius: 8px; }
QListWidget::item:hover { background: $hover; }
QListWidget::item:selected { background: $selection; color: $selected; }
QListWidget#scenes::item:selected { border-left: 3px solid $accent; }

QTabWidget::pane { border: 1px solid $border; border-radius: 12px; top: -1px; background: $card; }
QTabBar::tab { background: transparent; color: $muted; padding: 7px 14px; border: none; font-weight: 700; }
QTabBar::tab:selected { color: $text; border-bottom: 2px solid $accent; }
QTabBar::tab:hover { color: $text; }

QGroupBox { border: 1px solid $border; border-radius: 12px; margin-top: 16px; padding: 12px 8px 8px 8px; }
QGroupBox::title { subcontrol-origin: margin; left: 14px; padding: 0 6px; color: $accent; font-weight: 700; }

QMenuBar { background: $window; color: $text; padding: 2px; }
QMenuBar::item { padding: 5px 10px; border-radius: 6px; background: transparent; }
QMenuBar::item:selected { background: $hover; }
QMenuBar::item:pressed { background: $accent; color: white; }
QMenu { background: $base; color: $text; border: 1px solid $border; border-radius: 10px; padding: 5px; }
QMenu::item { padding: 6px 22px 6px 14px; border-radius: 6px; background: transparent; }
QMenu::item:selected { background: $accent; color: white; }
QMenu::item:disabled { color: $muted; }
QMenu::separator { height: 1px; background: $border; margin: 5px 8px; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: 4px; min-width: 30px; }
QScrollBar::handle:hover { background: $accent; }
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {
    width: 0; height: 0; background: none; }
QStatusBar { background: $window; color: $muted; }
QStatusBar::item { border: none; }
QStatusBar QLabel { color: $muted; font-size: 9pt; padding: 0 8px; }
QToolTip { background: $base; color: $text; border: 1px solid $accent; border-radius: 6px; padding: 4px; }
QMessageBox QLabel { color: $text; }
""")


def resolve_theme(name, app=None):
    """The theme to use: dark or light as named, or for system the desktop's color scheme.
    Falls back to dark if Qt can't tell.
    """
    if name in THEMES:
        return name
    app = app or QApplication.instance()
    hints = app.styleHints() if app is not None else None
    if not hasattr(hints, "colorScheme"):
        return "dark"
    return "light" if hints.colorScheme() == Qt.ColorScheme.Light else "dark"


def apply_theme(app, name="dark"):
    """Applies the theme's colors to the palette and the stylesheet of the whole app."""
    COLORS.clear()
    COLORS.update(THEMES[resolve_theme(name, app)])
    app.setStyle("Fusion")
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: COLORS["window"],
        QPalette.ColorRole.WindowText: COLORS["text"],
        QPalette.ColorRole.Base: COLORS["base"],
        QPalette.ColorRole.AlternateBase: COLORS["alt"],
        QPalette.ColorRole.Text: COLORS["text"],
        QPalette.ColorRole.Button: COLORS["button"],
        QPalette.ColorRole.ButtonText: COLORS["text"],
        QPalette.ColorRole.Highlight: COLORS["accent"],
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: COLORS["base"],
        QPalette.ColorRole.ToolTipText: COLORS["text"],
        QPalette.ColorRole.PlaceholderText: COLORS["muted"],
        QPalette.ColorRole.Link: COLORS["accent"],
        QPalette.ColorRole.Mid: COLORS["border"],
    }
    for role, value in roles.items():
        palette.setColor(role, QColor(value))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(COLORS["muted"]))
    app.setPalette(palette)
    app.setStyleSheet(STYLE.substitute(COLORS, res=RESOURCES))
