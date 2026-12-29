from PySide6.QtGui import QColor, QIcon, QPixmap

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
    """A small square in the accent's color."""
    swatch = QPixmap(14, 14)
    swatch.fill(QColor(ACCENTS[name]["dark"][0]))
    return QIcon(swatch)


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
