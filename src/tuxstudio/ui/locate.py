import os
from pathlib import Path

from PySide6 import QtCore, QtGui

from ..i18n import tr


def install_path():
    """Where TuxStudio is installed: the AppImage file, or the source folder."""
    appimage = os.environ.get("APPIMAGE")
    if appimage:
        return Path(appimage)
    return Path(__file__).resolve().parent.parent


def show_location_label():
    """The menu text for showing the install location, depending on whether it runs as AppImage."""
    return tr("Show AppImage in file manager") if os.environ.get("APPIMAGE") else tr("Show installation folder")


def file_manager_show(path, method="ShowItems"):
    """Asks the file manager over D-Bus to show the file or folder.
    Returns False if there's no file manager that supports it.
    """
    try:
        from PySide6 import QtDBus
    except ImportError:
        return False
    bus = QtDBus.QDBusConnection.sessionBus()
    if not bus.isConnected():
        return False
    iface = QtDBus.QDBusInterface("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1",
                                  "org.freedesktop.FileManager1", bus)
    if not iface.isValid():
        return False
    url = QtCore.QUrl.fromLocalFile(str(path)).toString()
    reply = iface.call(method, [url], "")
    return reply.type() != QtDBus.QDBusMessage.MessageType.ErrorMessage


def reveal(path):
    """Shows the file in the file manager, or at least opens its folder."""
    path = Path(path)
    if file_manager_show(path, "ShowFolders" if path.is_dir() else "ShowItems"):
        return True
    folder = path if path.is_dir() else path.parent
    return QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))
