import copy
import json
import math
import os
import uuid
from pathlib import Path

from .constants import CONFIG_DIR, CONFIG_FILE

DEFAULT_AUDIO = [
    {"id": "desktop", "kind": "output", "name": "", "device": "", "gain": 0.0, "muted": False},
    {"id": "mic", "kind": "input", "name": "", "device": "", "gain": 0.0, "muted": False},
]

DEFAULTS = {
    "language": "",
    "theme": "dark",
    "video": {"width": 1920, "height": 1080, "fps": 60, "renderer": "gpu"},
    "recording": {
        "path": str(Path.home() / "Videos"),
        "format": "mkv",
        "encoder": "auto",
        "bitrate": 12000,
    },
    "stream": {
        "server": "rtmp://live.twitch.tv/app",
        "key": "",
        "encoder": "auto",
        "bitrate": 6000,
    },
    "audio": DEFAULT_AUDIO,
    "transition": {"kind": "fade", "duration": 300},
    "hotkeys": {"enabled": False},
    "updates": {"check": True, "skipped": ""},
    "scenes": [{"name": "Scene 1", "sources": []}],
    "current_scene": 0,
    "window": {},
}

ITEM_DEFAULTS = {"x": 0, "y": 0, "w": 0, "h": 0, "visible": True, "locked": False, "filters": []}


def new_id():
    return uuid.uuid4().hex[:10]


def merge(base, data):
    if isinstance(base, dict) and isinstance(data, dict):
        out = {}
        for key, value in base.items():
            out[key] = merge(value, data[key]) if key in data else copy.deepcopy(value)
        for key, value in data.items():
            if key not in base:
                out[key] = value
        return out
    return copy.deepcopy(data)


def migrate(data):
    audio = data.get("audio")
    if isinstance(audio, dict):
        channels = []
        for key, kind in (("desktop", "output"), ("mic", "input")):
            old = audio.get(key, {})
            if old.get("enabled", True):
                volume = float(old.get("volume", 1.0))
                gain = 0.0 if volume <= 0 else round(20 * math.log10(volume), 1)
                channels.append({"id": key, "kind": kind, "name": "", "device": "", "gain": gain,
                                 "muted": bool(old.get("muted", False))})
        data["audio"] = channels
    return data


def normalize(cfg):
    if not cfg["scenes"]:
        cfg["scenes"] = copy.deepcopy(DEFAULTS["scenes"])
    for scene in cfg["scenes"]:
        scene.setdefault("name", "Scene")
        scene.setdefault("sources", [])
        for item in scene["sources"]:
            for key, value in ITEM_DEFAULTS.items():
                item.setdefault(key, value)
            item.setdefault("settings", {})
    for channel in cfg["audio"]:
        for key, value in DEFAULT_AUDIO[0].items():
            channel.setdefault(key, value)
    cfg["current_scene"] = max(0, min(int(cfg["current_scene"]), len(cfg["scenes"]) - 1))
    return cfg


def read_raw():
    try:
        return json.loads(CONFIG_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def load():
    return normalize(merge(DEFAULTS, migrate(read_raw())))


def load_language():
    value = read_raw().get("language", "")
    return value if isinstance(value, str) else ""


def save(cfg):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(cfg, handle, indent=2, ensure_ascii=False)
    os.replace(tmp, CONFIG_FILE)
