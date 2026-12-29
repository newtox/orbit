import threading

from PySide6 import QtCore, QtGui, QtWidgets

from .. import __version__, updater
from ..constants import APP_NAME
from ..i18n import tr

NOTES_LIMIT = 600


class Bridge(QtCore.QObject):
    found = QtCore.Signal(object)
    failed = QtCore.Signal(str)
    progress = QtCore.Signal(int, int)
    installed = QtCore.Signal(str)
    download_failed = QtCore.Signal(str)


class Updater(QtCore.QObject):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.busy = False
        self.stop = threading.Event()
        self.progress = None
        self.manual = False
        self.bridge = Bridge(self)
        self.bridge.found.connect(self.on_found)
        self.bridge.failed.connect(self.on_failed)
        self.bridge.progress.connect(self.on_progress)
        self.bridge.installed.connect(self.on_installed)
        self.bridge.download_failed.connect(self.on_download_failed)

    def settings(self):
        """The update settings in the config: whether to check and which version was skipped."""
        return self.win.cfg["updates"]

    def check_now(self, manual=True):
        """Looks for a new release in the background. A manual check also reports that there is none,
        and shows releases that were skipped before.
        """
        if self.busy:
            return
        self.busy = True
        self.manual = manual
        if manual:
            self.win.statusBar().showMessage(tr("Checking for updates …"), 5000)
        threading.Thread(target=self.run_check, daemon=True).start()

    def run_check(self):
        """Fetches the latest release in a background thread and hands the result to the UI thread."""
        try:
            self.bridge.found.emit(updater.latest_release())
        except Exception as e:
            self.bridge.failed.emit(str(e) or e.__class__.__name__)

    def on_failed(self, error):
        self.busy = False
        if self.manual:
            self.win.statusBar().clearMessage()
            QtWidgets.QMessageBox.warning(self.win, tr("Check for updates"),
                                          tr("Could not check for updates: {error}", error=error))

    def on_found(self, release):
        """Offers the update if the release is newer and wasn't skipped.
        An automatic check doesn't interrupt a running stream or recording, it only shows a note in the status bar.
        """
        self.busy = False
        if not updater.is_newer(release.version):
            if self.manual:
                self.win.statusBar().clearMessage()
                QtWidgets.QMessageBox.information(self.win, tr("Check for updates"),
                                                  tr("{app} {version} is up to date.", app=APP_NAME,
                                                     version=__version__))
            return
        if not self.manual and self.settings().get("skipped") == release.version:
            return
        self.win.statusBar().showMessage(tr("{app} {version} is available", app=APP_NAME, version=release.version))
        if self.manual or not any(self.win.outputs.values()):
            self.ask(release)

    def ask(self, release):
        """Asks whether to install the update, open the download page, wait or skip this version.
        Installing is only offered when the running AppImage can be replaced, and needs stream and recording stopped.
        """
        box = QtWidgets.QMessageBox(self.win)
        box.setWindowTitle(tr("Update available"))
        box.setIcon(QtWidgets.QMessageBox.Icon.Information)
        box.setText(tr("{app} {new} is available. You have {old}.", app=APP_NAME, new=release.version,
                       old=__version__))
        current = updater.current_appimage()
        installable = bool(release.asset_url) and updater.can_install(current)
        if installable:
            info = tr("The AppImage is replaced and {app} restarts.", app=APP_NAME)
        elif current is None:
            info = tr("Update it the same way you installed it, or download the AppImage.")
        else:
            info = tr("The AppImage can't be replaced here. Download the new version instead.")
        notes = release.notes if len(release.notes) <= NOTES_LIMIT else release.notes[:NOTES_LIMIT].rstrip() + " …"
        box.setInformativeText(f"{info}\n\n{notes}" if notes else info)
        install = box.addButton(tr("Install and restart") if installable else tr("Open download page"),
                                QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Later"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
        skip = box.addButton(tr("Skip this version"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        box.setDefaultButton(install)
        box.exec()
        clicked = box.clickedButton()
        if clicked is skip:
            self.settings()["skipped"] = release.version
            self.win.schedule_save()
        elif clicked is install and installable:
            if any(self.win.outputs.values()):
                QtWidgets.QMessageBox.information(self.win, tr("Update"), tr("Stop streaming and recording first."))
                return
            self.install(release, current)
        elif clicked is install:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(release.page))

    def install(self, release, current):
        """Downloads the update in the background with a progress dialog that can cancel it."""
        self.busy = True
        self.stop.clear()
        self.progress = QtWidgets.QProgressDialog(
            tr("Downloading {app} {version} …", app=APP_NAME, version=release.version), tr("Cancel"), 0, 100,
            self.win)
        self.progress.setWindowTitle(tr("Update"))
        self.progress.setWindowModality(QtCore.Qt.WindowModality.WindowModal)
        self.progress.setMinimumDuration(0)
        self.progress.setAutoClose(False)
        self.progress.setAutoReset(False)
        self.progress.canceled.connect(self.stop.set)
        self.progress.show()
        threading.Thread(target=self.run_download, args=(release, current), daemon=True).start()

    def run_download(self, release, current):
        """Downloads and installs the update in a background thread, see updater.download()."""
        try:
            path = updater.download(release, current, self.bridge.progress.emit, self.stop.is_set)
        except updater.Cancelled:
            self.bridge.download_failed.emit("")
        except Exception as e:
            self.bridge.download_failed.emit(str(e) or e.__class__.__name__)
        else:
            self.bridge.installed.emit(str(path))

    def on_progress(self, done, total):
        if total and self.progress is not None:
            self.progress.setValue(min(100, done * 100 // total))
            self.progress.setLabelText(tr("Downloading … {done} of {total} MB", done=f"{done / 1e6:.1f}",
                                          total=f"{total / 1e6:.1f}"))

    def finish_download(self):
        """Closes the progress dialog."""
        self.busy = False
        if self.progress is not None:
            self.progress.close()
            self.progress.deleteLater()
            self.progress = None

    def on_download_failed(self, error):
        """Shows why the update failed. A cancelled download fails silently."""
        self.finish_download()
        self.win.statusBar().clearMessage()
        if error:
            QtWidgets.QMessageBox.warning(self.win, tr("Update"), tr("The update failed: {error}", error=error))

    def on_installed(self, path):
        """Closes the window so TuxStudio restarts with the new AppImage."""
        self.finish_download()
        self.win.restart_command = [path]
        self.win.close()
