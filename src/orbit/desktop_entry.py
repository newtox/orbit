import os
import shutil
import subprocess
from pathlib import Path

from . import __version__
from .constants import APP_TITLE, DESKTOP_ID


def data_home():
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")


def entry_path():
    return data_home() / "applications" / f"{DESKTOP_ID}.desktop"


def icon_path():
    return data_home() / "icons" / "hicolor" / "256x256" / "apps" / f"{DESKTOP_ID}.png"


def current_appimage():
    path = os.environ.get("APPIMAGE")
    return Path(path) if path else None


def quote_exec(path):
    escaped = str(path).replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$")
    return f'"{escaped}"'


def render(exec_path):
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
        "Categories=AudioVideo;Video;Recorder;",
        "Keywords=obs;stream;record;screencast;broadcast;twitch;youtube;",
        f"StartupWMClass={DESKTOP_ID}",
        f"X-AppImage-Version={__version__}",
        "",
    ])


def read_entry():
    try:
        return entry_path().read_text("utf-8")
    except OSError:
        return ""


def is_installed(exec_path):
    return quote_exec(exec_path) in read_entry()


def is_appimage_entry():
    return "X-AppImage-Version=" in read_entry()


def _refresh():
    tool = shutil.which("update-desktop-database")
    if tool:
        subprocess.run([tool, str(entry_path().parent)], capture_output=True, timeout=10)


def install(exec_path, save_icon):
    icon_path().parent.mkdir(parents=True, exist_ok=True)
    save_icon(str(icon_path()))
    entry_path().parent.mkdir(parents=True, exist_ok=True)
    entry_path().write_text(render(exec_path), "utf-8")
    _refresh()
    return entry_path()


def remove():
    for path in (entry_path(), icon_path()):
        path.unlink(missing_ok=True)
    _refresh()
