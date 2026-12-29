import json
import os
import shutil
import socket

from .accents import DEFAULT_ACCENT
from .constants import APP_ID, CONFIG_DIR, CONFIG_FILE, DATA_DIR
from .control import socket_path

# Orbit was called TuxStudio in versions 0.7 and 0.8, and Orbit before that.
OLD_ID = "tuxstudio"
# Shows that everything was copied. The settings alone don't, because they may still be the ones from Orbit 0.6.
MARKER = ".taken-over"


def old_version_running():
    """Whether TuxStudio is still running. Its settings can only be copied after it has saved them."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(1)
            client.connect(os.path.join(os.path.dirname(socket_path()),
                                        os.path.basename(socket_path()).replace(APP_ID, OLD_ID)))
    except OSError:
        return False
    return True


def can_take_over():
    """Whether there are settings from TuxStudio that weren't copied yet."""
    return (CONFIG_DIR.with_name(OLD_ID) / CONFIG_FILE.name).is_file() and not (CONFIG_DIR / MARKER).exists()


def _put_aside(folder):
    """Keeps a folder from Orbit 0.6 under another name, so its files don't mix with the newer ones.
    If that was already done, the folder is what an interrupted copy left behind.
    """
    aside = folder.with_name(f"{folder.name}-0.6")
    if aside.exists():
        shutil.rmtree(folder, ignore_errors=True)
    elif folder.is_dir():
        folder.rename(aside)


def take_over():
    """Copies the settings, backups and browser logins from TuxStudio. The old folders stay as they are."""
    browser = DATA_DIR.with_name(OLD_ID) / "browser"
    if browser.is_dir():
        _put_aside(DATA_DIR / "browser")
        shutil.copytree(browser, DATA_DIR / "browser",
                        ignore=shutil.ignore_patterns("cache", "Singleton*", "*.lock"))
    _put_aside(CONFIG_DIR)
    shutil.copytree(CONFIG_DIR.with_name(OLD_ID), CONFIG_DIR)
    _use_new_accent()
    (CONFIG_DIR / MARKER).touch()


def _use_new_accent():
    """Pink was the default while it was the color of the icon. Now the icon and the default are violet."""
    try:
        data = json.loads(CONFIG_FILE.read_text("utf-8"))
        if data["accent"] == "pink":
            data["accent"] = DEFAULT_ACCENT
            CONFIG_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), "utf-8")
    except (OSError, ValueError, KeyError, TypeError):
        pass
