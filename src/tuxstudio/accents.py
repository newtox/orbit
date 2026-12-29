from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from .i18n import tr

# The main and the second color of each accent, per theme. The names are what the config stores.
ACCENTS = {
    "violet": {"dark": ("#8b6cff", "#22c3ff"), "light": ("#6a4cff", "#0aa7e6")},
    "blue": {"dark": ("#4a7dff", "#22c3ff"), "light": ("#2f62f0", "#0aa7e6")},
    "green": {"dark": ("#17a673", "#22b8cf"), "light": ("#0f8a5c", "#1597c4")},
    "pink": {"dark": ("#f0487a", "#a06bff"), "light": ("#d92f64", "#8a55f0")},
}
# The color of the app icon.
DEFAULT_ACCENT = "pink"


def accent_names():
    """All accents as (name, label) for the menu."""
    return [("violet", tr("Violet")), ("blue", tr("Blue")), ("green", tr("Green")), ("pink", tr("Pink"))]


def accent_icon(name):
    """A dot in the accent's color. The checked one has a tick, because Qt shows an entry's icon
    instead of its check mark. The white ring keeps the dot visible on a selected entry.
    """
    icon = QIcon()
    for state in (QIcon.State.Off, QIcon.State.On):
        dot = QPixmap(64, 64)
        dot.fill(Qt.GlobalColor.transparent)
        p = QPainter(dot)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor("white"), 6))
        p.setBrush(QColor(ACCENTS[name]["dark"][0]))
        p.drawEllipse(5, 5, 54, 54)
        if state == QIcon.State.On:
            p.setPen(QPen(QColor("white"), 8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                          Qt.PenJoinStyle.RoundJoin))
            p.drawPolyline([QPoint(20, 33), QPoint(29, 42), QPoint(45, 23)])
        p.end()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
            icon.addPixmap(dot, mode, state)
    return icon


def _mix(color, other, share):
    """Blends two colors. A share of 0.9 is mostly the other one."""
    a, b = QColor(color), QColor(other)
    channels = zip((a.red(), a.green(), a.blue()), (b.red(), b.green(), b.blue()), strict=True)
    return QColor(*(round(x + (y - x) * share) for x, y in channels)).name()


def accent_colors(accent, theme):
    """The theme colors that depend on the accent. Unknown accents fall back to the default."""
    main, second = ACCENTS.get(accent, ACCENTS[DEFAULT_ACCENT])[theme]
    c = QColor(main)
    colors = {
        "accent": main,
        "accent2": second,
        "bright": _mix(main, "#ffffff", 0.18),
        "bright2": _mix(second, "#ffffff", 0.18),
        "selection": f"rgba({c.red()}, {c.green()}, {c.blue()}, {0.35 if theme == 'dark' else 0.18})",
    }
    if theme == "light":
        return colors | {"hover": _mix(main, "#ffffff", 0.89), "strong": _mix(main, "#ffffff", 0.55)}
    return colors | {"hover": "#30324a", "strong": "#444763"}
