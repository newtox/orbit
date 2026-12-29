import argparse
import sys

from . import __version__, legacy
from .config import load_language
from .constants import APP_ID, APP_TITLE
from .i18n import set_language, tr


def build_parser():
    parser = argparse.ArgumentParser(
        prog=APP_ID,
        description=tr("Scenes, screen capture, browser overlays, recording and streaming for Linux."),
    )
    parser.add_argument("--version", action="version", version=f"{APP_TITLE} {__version__}")
    parser.add_argument("--check", action="store_true", help=tr("check the installed dependencies and exit"))
    parser.epilog = tr("Control a running TuxStudio from the terminal: tuxstudio ctl --help")
    return parser


def report(text):
    """Shows a startup error on stderr and, if Qt can be loaded, in a dialog."""
    print(text, file=sys.stderr)
    try:
        from PySide6 import QtWidgets
    except ImportError:
        return
    report.app = QtWidgets.QApplication(sys.argv)
    QtWidgets.QMessageBox.critical(None, APP_TITLE, text)


def main():
    """Starts TuxStudio, runs tuxstudio ctl, or checks the dependencies with --check. Returns the exit code."""
    if not sys.platform.startswith("linux"):
        print(tr("{app} only runs on Linux.", app=APP_TITLE), file=sys.stderr)
        return 1
    set_language(load_language())
    if len(sys.argv) > 1 and sys.argv[1] == "ctl":
        from .ctl import main as ctl_main
        return ctl_main(sys.argv[2:])
    if len(sys.argv) == 1 and legacy.can_take_over():
        if legacy.old_version_running():
            report(tr("Orbit is now called TuxStudio. Please quit the running Orbit first, then your scenes and "
                      "settings are taken over."))
            return 1
        legacy.take_over()
        set_language(load_language())
    args, _rest = build_parser().parse_known_args()
    try:
        from .app import check, run
    except (ImportError, ValueError, OSError) as e:
        report(tr("Missing dependency: {error}\n\nSee the README for installation.", error=e))
        return 1
    if args.check:
        return check()
    return run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())
