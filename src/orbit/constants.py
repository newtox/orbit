import os
from pathlib import Path

APP_NAME = "Orbit"
APP_TITLE = "Orbit"
APP_ID = "orbit"
DESKTOP_ID = "de.newtox.Orbit"
OLD_DESKTOP_ID = "de.newtox.TuxStudio"
REPO_URL = "https://github.com/newtox/orbit"
CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_ID
CONFIG_FILE = CONFIG_DIR / "config.json"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / APP_ID
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / APP_ID
HANG_DIR = STATE_DIR / "hangs"

SAMPLE_RATE = 48000
PREVIEW_FPS = 30
BROWSER_CSS = "body { background-color: rgba(0, 0, 0, 0); margin: 0px auto; overflow: hidden; }"
