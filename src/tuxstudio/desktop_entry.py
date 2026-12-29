import os
import shutil
import subprocess
from pathlib import Path

from . import __version__
from .constants import APP_TITLE, DESKTOP_ID, OLD_DESKTOP_ID


def data_home():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def entry_path():
    return data_home() / "applications" / f"{DESKTOP_ID}.desktop"


def icon_path():
    return data_home() / "icons" / "hicolor" / "256x256" / "apps" / f"{DESKTOP_ID}.png"


def current_appimage():
    """The path of the running AppImage, or None if TuxStudio doesn't run as an AppImage."""
    path = os.environ.get("APPIMAGE")
    return Path(path) if path else None


def quote_exec(path):
    """Quotes a path for the Exec line of a .desktop file, escaping what the spec requires."""
    escaped = str(path).replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return f'"{escaped}"'


def render(exec_path, hidden=False):
    """The content of the app menu entry that starts the given program."""
    return "\n".join([
        "[Desktop Entry]",
        "Type=Application",
        f"Name={APP_TITLE}",
        "GenericName=Recording & Streaming",
        "GenericName[de]=Aufnahme & Streaming",
        "Comment=Scenes, screen capture, browser overlays, recording and streaming",
        "Comment[de]=Szenen, Bildschirmaufnahme, Browser-Overlays, Aufnahme und Streaming",
        f"Exec={quote_exec(exec_path)}",
        f"Icon={DESKTOP_ID}",
        "Terminal=false",
        *(["NoDisplay=true"] if hidden else []),
        "Categories=AudioVideo;Video;Recorder;",
        "Keywords=obs;orbit;stream;record;screencast;broadcast;twitch;youtube;",
        f"StartupWMClass={DESKTOP_ID}",
        f"X-AppImage-Version={__version__}",
        "",
    ])


def read_entry():
    """The content of the app menu entry, empty if there is none."""
    try:
        return entry_path().read_text("utf-8")
    except OSError:
        return ""


def is_installed(exec_path):
    """Whether the app menu shows an entry that points to this program."""
    return quote_exec(exec_path) in read_entry() and not is_hidden()


def is_hidden():
    """Whether there is only the entry from prepare(), which the app menu doesn't show."""
    return "NoDisplay=true" in read_entry().splitlines()


def is_appimage_entry():
    """Whether the menu entry was made for an AppImage, rather than by a package."""
    return "X-AppImage-Version=" in read_entry() and not is_hidden()


def _refresh():
    """Updates the desktop database, so the menu picks up the change. Optional, if the tool is installed."""
    tool = shutil.which("update-desktop-database")
    if tool:
        subprocess.run([tool, str(entry_path().parent)], capture_output=True, timeout=10)


def prepare(exec_path, save_icon):
    """Makes sure there is an entry that points to the running AppImage, because the desktop portal
    only accepts our app ID with one. Without a visible entry it's hidden from the app menu.
    An entry that wasn't made for an AppImage is left alone. One from before the program was renamed is replaced.
    """
    old = entry_path().with_name(f"{OLD_DESKTOP_ID}.desktop")
    old_text = old.read_text("utf-8") if old.is_file() else ""
    if "X-AppImage-Version=" in old_text:
        install(exec_path, save_icon, hidden="NoDisplay=true" in old_text.splitlines())
        old.unlink()
        icon_path().with_name(f"{OLD_DESKTOP_ID}.png").unlink(missing_ok=True)
        return
    if quote_exec(exec_path) in read_entry() or read_entry() and "X-AppImage-Version=" not in read_entry():
        return
    install(exec_path, save_icon, hidden=not is_appimage_entry())


def install(exec_path, save_icon, hidden=False):
    """Adds TuxStudio to the app menu, or only for the desktop portal if hidden, see prepare().
    save_icon writes the icon to the given path. Returns the path of the menu entry.
    """
    icon_path().parent.mkdir(parents=True, exist_ok=True)
    save_icon(str(icon_path()))
    entry_path().parent.mkdir(parents=True, exist_ok=True)
    entry_path().write_text(render(exec_path, hidden), "utf-8")
    _refresh()
    return entry_path()


def remove():
    for path in (entry_path(), icon_path()):
        path.unlink(missing_ok=True)
    _refresh()
