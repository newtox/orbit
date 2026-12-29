import os
import signal
import subprocess
import sys

from . import config, desktop_entry, portal, updater
from .constants import APP_ID, APP_TITLE, CONFIG_FILE, DESKTOP_ID
from .gst import GLib, Gst, has, usable
from .gst import init as init_gstreamer
from .i18n import tr

REQUIRED = ["compositor", "audiomixer", "appsink", "appsrc", "videoconvert", "videoscale", "videorate",
            "videotestsrc", "audiotestsrc", "tee", "queue", "pulsesrc"]

OPTIONAL = {
    "pipewiresrc": "pipewire-gstreamer",
    "textoverlay": "gstreamer1-plugins-base",
    "imagefreeze": "gstreamer1-plugins-good",
    "matroskamux": "gstreamer1-plugins-good",
    "flvmux": "gstreamer1-plugins-good",
    "h264parse": "gstreamer1-plugins-bad-free",
    "aacparse": "gstreamer1-plugins-good",
    "rtmp2sink": "gstreamer1-plugins-bad-free",
}


def check():
    """Prints which GStreamer elements, encoders and optional features are available.
    Returns 1 if a required element is missing.
    """
    init_gstreamer()
    from . import browser, filters

    lines = [f"GStreamer {'.'.join(str(n) for n in Gst.version()[:3])}"]
    try:
        from PySide6 import __version__ as pyside
        lines.append(f"PySide6 {pyside}")
    except ImportError:
        lines.append(tr("PySide6 missing"))
    lines.append(tr("Browser sources: available") if browser.available()
                 else tr("Browser sources: unavailable (QtWebEngine missing)"))
    lines.append(tr("Mask filter: available") if filters.available("mask")
                 else tr("Mask filter: unavailable (pycairo missing)"))
    lines.append(tr("GPU renderer: available") if has("glvideomixer") else tr("GPU renderer: unavailable"))
    from . import encoders
    video = [label for _name, label in encoders.available_video()]
    lines.append(tr("Video encoders: {list}", list=", ".join(video) if video else tr("none")))
    aac = [name for name in encoders.AAC_ENCODERS if has(name)]
    lines.append(tr("AAC encoders: {list}", list=", ".join(aac) if aac else tr("none")))
    from .gst import fallback_errors, fallback_loaded
    if fallback_loaded:
        lines.append(tr("Bundled plugins in use: {list}", list=", ".join(fallback_loaded)))
    for name, error in fallback_errors:
        lines.append(tr("Bundled plugin {name} failed: {error}", name=name, error=error))
    missing = [name for name in REQUIRED if not has(name)]
    for name, package in OPTIONAL.items():
        if not usable(name):
            lines.append(f"{name}  →  {package}")
    for name in missing:
        lines.append(tr("Missing: {name}", name=name))
    print("\n".join(lines))
    return 1 if missing else 0


def install_glib_pump(app):
    """Runs the GLib main loop from Qt's event loop, unless Qt already uses GLib.
    GStreamer's bus and PipeWire portals need it.
    """
    from PySide6.QtCore import QAbstractEventDispatcher, QTimer

    dispatcher = QAbstractEventDispatcher.instance()
    if dispatcher is not None and "Glib" in dispatcher.metaObject().className():
        return None
    context = GLib.MainContext.default()

    def pump():
        while context.pending():
            context.iteration(False)

    timer = QTimer(app)
    timer.setInterval(5)
    timer.timeout.connect(pump)
    timer.start()
    return timer


def run(argv):
    """Starts TuxStudio: checks the GStreamer elements, loads the config (backing it up first),
    shows the window and starts the hang watchdog and the control socket.
    After an update the new AppImage replaces this process. Returns the exit code.
    """
    os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--autoplay-policy=no-user-gesture-required")
    init_gstreamer()
    from PySide6 import QtGui, QtWidgets

    from .control import Controller, ControlServer
    from .ui.icons import app_icon
    from .ui.style import apply_theme
    from .ui.window import MainWindow
    from .watchdog import Watchdog

    try:
        from PySide6 import QtWebEngineCore
    except ImportError:
        QtWebEngineCore = None
    if QtWebEngineCore is not None:
        from PySide6.QtCore import QCoreApplication, Qt
        QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)

    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QtWidgets.QApplication(argv)
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_TITLE)
    app.setDesktopFileName(DESKTOP_ID)
    app.setWindowIcon(QtGui.QIcon(QtGui.QPixmap.fromImage(app_icon())))
    install_glib_pump(app)

    first_start = not CONFIG_FILE.exists()
    if not first_start:
        config.backup("start")
    cfg = config.load()
    if not cfg.get("browser_gpu", True):
        flags = os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
        os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = f"{flags} --disable-gpu --disable-gpu-compositing".strip()
    if first_start:
        cfg["scenes"][0]["name"] = tr("Scene {n}", n=1)
    apply_theme(app, cfg["theme"], cfg["accent"])

    missing = [name for name in REQUIRED if not has(name)]
    if missing:
        QtWidgets.QMessageBox.critical(
            None, APP_TITLE,
            tr("These GStreamer elements are missing:\n\n{names}\n\nInstall gstreamer1-plugins-base, -good and "
               "-bad-free.", names="\n".join(missing)))
        return 1
    optional = [f"{name}  →  {package}" for name, package in OPTIONAL.items() if not has(name)]
    if optional:
        QtWidgets.QMessageBox.warning(
            None, APP_TITLE,
            tr("Some features are unavailable because packages are missing:\n\n{names}", names="\n".join(optional)))

    appimage = desktop_entry.current_appimage()
    if appimage is not None:
        try:
            desktop_entry.prepare(appimage, lambda path: app_icon().save(path))
        except (OSError, subprocess.SubprocessError) as error:
            print(error, file=sys.stderr)
    portal.register_app(DESKTOP_ID)
    window = MainWindow(cfg)
    window.show()
    watchdog = Watchdog(app)
    watchdog.start()
    control = ControlServer(Controller(window))
    control.start()
    code = app.exec()
    control.stop()
    watchdog.stop()
    if window.restart_command:
        command = window.restart_command
        os.execve(command[0], command, updater.clean_environment(os.environ))
    return code


def main():
    return run(sys.argv)
