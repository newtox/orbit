import os
import shutil
import socket

from .constants import APP_ID, CONFIG_DIR, CONFIG_FILE, DATA_DIR
from .control import socket_path

# TuxStudio was called Orbit up to version 0.6.
OLD_ID = "orbit"


def old_version_running():
    """Whether Orbit is still running. Its settings can only be copied after it has saved them."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(1)
            client.connect(os.path.join(os.path.dirname(socket_path()),
                                        os.path.basename(socket_path()).replace(APP_ID, OLD_ID)))
    except OSError:
        return False
    return True


def can_take_over():
    """Whether this is the first start and there are settings from Orbit."""
    return not CONFIG_FILE.exists() and (CONFIG_DIR.with_name(OLD_ID) / CONFIG_FILE.name).is_file()


def take_over():
    """Copies the settings, backups and browser logins from Orbit. The old folders stay as they are."""
    browser = DATA_DIR.with_name(OLD_ID) / "browser"
    if browser.is_dir():
        shutil.copytree(browser, DATA_DIR / "browser", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("cache", "Singleton*", "*.lock"))
    shutil.copytree(CONFIG_DIR.with_name(OLD_ID), CONFIG_DIR, dirs_exist_ok=True)
