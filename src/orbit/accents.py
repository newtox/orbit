from .i18n import tr

# The main and the second color of each accent, per theme. The names are what the config stores.
ACCENTS = {
    "violet": {"dark": ("#9a63f5", "#c77bff"), "light": ("#7a3be8", "#b05cf0")},
    "blue": {"dark": ("#4a7dff", "#22c3ff"), "light": ("#2f62f0", "#0aa7e6")},
    "green": {"dark": ("#17a673", "#22b8cf"), "light": ("#0f8a5c", "#1597c4")},
    "pink": {"dark": ("#f0487a", "#a06bff"), "light": ("#d92f64", "#8a55f0")},
    "orange": {"dark": ("#e8680c", "#f2921a"), "light": ("#cc5503", "#e27c0c")},
}
# The color of the app icon.
DEFAULT_ACCENT = "violet"


def accent_names():
    """All accents as (name, label) for the menu."""
    return [("violet", tr("Violet")), ("blue", tr("Blue")), ("green", tr("Green")), ("pink", tr("Pink")),
            ("orange", tr("Orange"))]


def _rgb(color):
    """The red, green and blue parts of a color like "#8b6cff"."""
    return [int(color[at:at + 2], 16) for at in (1, 3, 5)]


def _mix(color, other, share):
    """Blends two colors. A share of 0.9 is mostly the other one."""
    return "#" + "".join(f"{round(x + (y - x) * share):02x}" for x, y in zip(_rgb(color), _rgb(other), strict=True))


def accent_colors(accent, theme):
    """The theme colors that depend on the accent. Unknown accents fall back to the default."""
    main, second = ACCENTS.get(accent, ACCENTS[DEFAULT_ACCENT])[theme]
    red, green, blue = _rgb(main)
    colors = {
        "accent": main,
        "accent2": second,
        "bright": _mix(main, "#ffffff", 0.18),
        "bright2": _mix(second, "#ffffff", 0.18),
        "selection": f"rgba({red}, {green}, {blue}, {0.35 if theme == 'dark' else 0.18})",
    }
    if theme == "light":
        return colors | {"hover": _mix(main, "#ffffff", 0.89), "strong": _mix(main, "#ffffff", 0.55)}
    return colors | {"hover": "#30324a", "strong": "#444763"}
