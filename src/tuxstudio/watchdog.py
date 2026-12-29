import faulthandler
import platform
import sys
import threading
import time
from datetime import datetime

from PySide6.QtCore import QObject, QTimer

from . import __version__
from .constants import HANG_DIR

KEEP = 10


def prune(folder, keep=KEEP):
    """Keeps only the newest hang reports."""
    files = sorted(folder.glob("hang-*.txt"), key=lambda path: path.stat().st_mtime, reverse=True)
    for path in files[keep:]:
        try:
            path.unlink()
        except OSError:
            pass


def write_dump(folder, stalled, started, path=None):
    """Writes a hang report with the stack of every thread, so a freeze can be traced.

    Args:
        folder: Where reports go.
        stalled: How long the main thread hasn't responded, in seconds.
        started: When TuxStudio started, from time.monotonic().
        path: Append to this report instead of starting a new one.

    Returns:
        The report's path.
    """
    folder.mkdir(parents=True, exist_ok=True)
    if path is None:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        path = folder / f"hang-{stamp}.txt"
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(f"TuxStudio {__version__}, Python {platform.python_version()}, {platform.platform()}\n")
        handle.write(f"Running for {int(time.monotonic() - started)} s, main thread stalled for {stalled:.1f} s\n")
        names = {thread.ident: thread.name for thread in threading.enumerate()}
        handle.write("Threads: " + ", ".join(f"{hex(ident)}={name}" for ident, name in names.items()) + "\n\n")
        handle.flush()
        faulthandler.dump_traceback(file=handle, all_threads=True)
        handle.write("\n")
    prune(folder)
    return path


class Watchdog(QObject):
    def __init__(self, parent=None, threshold=10.0, again=60.0, folder=HANG_DIR):
        super().__init__(parent)
        self.threshold = threshold
        self.again = again
        self.folder = folder
        self.started = time.monotonic()
        self.beat = self.started
        self.path = None
        self.dumps = 0
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._tick)
        self.running = False
        self.thread = threading.Thread(target=self._watch, name="tuxstudio-watchdog", daemon=True)

    def start(self):
        self.running = True
        self.timer.start()
        self.thread.start()

    def stop(self):
        self.running = False
        self.timer.stop()

    def _tick(self):
        """Heartbeat from the main thread. If it stops, the main thread hangs."""
        self.beat = time.monotonic()

    def _watch(self):
        """Checks the heartbeat every second from its own thread. Writes a report once the main thread
        has hung for threshold seconds and a second one after again seconds, then notes when it responds again.
        """
        while self.running:
            time.sleep(1.0)
            stalled = time.monotonic() - self.beat
            if stalled < self.threshold:
                if self.path is not None:
                    self._note(f"Main thread responded again after {stalled:.1f} s\n")
                self.path = None
                self.dumps = 0
                continue
            due = self.threshold if self.dumps == 0 else self.again
            if self.dumps < 2 and stalled >= due:
                try:
                    self.path = write_dump(self.folder, stalled, self.started, self.path)
                    print(f"TuxStudio is not responding, wrote {self.path}", file=sys.stderr)
                except OSError:
                    pass
                self.dumps += 1

    def _note(self, text):
        """Appends a line to the current hang report."""
        try:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(text)
        except OSError:
            pass
