import copy
import json
import math
import os
import time
import uuid
from pathlib import Path

from .accents import DEFAULT_ACCENT
from .constants import CONFIG_DIR, CONFIG_FILE

DEFAULT_AUDIO = [
    {"id": "desktop", "kind": "output", "name": "", "device": "", "gain": 0.0, "muted": False},
    {"id": "mic", "kind": "input", "name": "", "device": "", "gain": 0.0, "muted": False},
]

DEFAULTS = {
    "language": "",
    "theme": "dark",
    "accent": DEFAULT_ACCENT,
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
    "mixer": {"horizontal": False, "order": []},
    "docks_locked": False,
    "browser_docks": [],
    "preview": True,
    "browser_gpu": True,
    "menu_entry_asked": False,
    "updates": {"check": True, "skipped": ""},
    "sources": [],
    "scenes": [{"name": "Scene 1", "items": []}],
    "current_scene": 0,
    "window": {},
}

ITEM_DEFAULTS = {"x": 0, "y": 0, "w": 0, "h": 0, "visible": True, "locked": False, "rotation": 0, "flip": False}
SOURCE_DEFAULTS = {"name": "", "settings": {}, "filters": []}
AUDIO_DEFAULTS = {"device": "", "device_label": "", "gain": 0.0, "muted": False, "color": ""}
AUDIO_SOURCE_KIND = {"audio_output": "output", "audio_input": "input"}
GLOBAL_AUDIO_IDS = ("desktop", "mic")


def new_id():
    """A short random ID for sources, items and audio channels."""
    return uuid.uuid4().hex[:10]


def merge(base, data):
    """Merges the stored config over the defaults, recursively.
    Keys the defaults don't have are kept, missing ones get the default.
    """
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
    """Converts configs from older versions: the old audio settings, scenes with their own sources
    and extra audio channels, see migrate_scenes() and migrate_audio_channels().
    """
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
    migrate_scenes(data)
    migrate_audio_channels(data)
    return data


def migrate_audio_channels(data):
    """Turns extra audio channels from older versions into audio sources in every scene.
    Only desktop audio and the microphone stay global channels.
    """
    audio = data.get("audio")
    if not isinstance(audio, list):
        return data
    kinds = {kind: kind_type for kind_type, kind in AUDIO_SOURCE_KIND.items()}
    extra = [channel for channel in audio
             if isinstance(channel, dict) and channel.get("id") not in GLOBAL_AUDIO_IDS
             and channel.get("kind") in kinds]
    if not extra:
        return data
    data["audio"] = [channel for channel in audio if channel not in extra]
    sources = data.setdefault("sources", [])
    scenes = data.get("scenes")
    if not isinstance(scenes, list) or not scenes:
        scenes = data["scenes"] = copy.deepcopy(DEFAULTS["scenes"])
    for channel in extra:
        cid = channel.get("id") or new_id()
        source = {key: channel.get(key, value) for key, value in AUDIO_DEFAULTS.items()}
        source.update({
            "id": cid,
            "type": kinds[channel["kind"]],
            "kind": channel["kind"],
            "name": channel.get("name") or channel.get("device_label") or "",
            "settings": {},
            "filters": [],
        })
        sources.append(source)
        for scene in scenes:
            scene.setdefault("items", []).append({"id": new_id(), "source": cid})
    return data


def migrate_scenes(data):
    """Turns scenes from older versions, which had their own sources, into items
    that point to shared sources.
    """
    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        return data
    shared = data.setdefault("sources", [])
    known = {source.get("id") for source in shared}
    for scene in scenes:
        if "items" in scene or "sources" not in scene:
            continue
        items = []
        for old in scene.pop("sources") or []:
            sid = old.get("id") or new_id()
            if sid not in known:
                known.add(sid)
                shared.append({
                    "id": sid,
                    "type": old.get("type", "color"),
                    "name": old.get("name", ""),
                    "settings": old.get("settings", {}),
                    "filters": old.get("filters", []),
                })
            item = {"id": new_id(), "source": sid}
            item.update({key: old[key] for key in ITEM_DEFAULTS if key in old})
            items.append(item)
        scene["items"] = items
    return data


def normalize(cfg):
    """Fills in missing fields and drops what doesn't fit: items whose source is gone,
    sources no scene uses, and a current scene out of range.
    """
    if not cfg["scenes"]:
        cfg["scenes"] = copy.deepcopy(DEFAULTS["scenes"])
    for source in cfg["sources"]:
        source.setdefault("id", new_id())
        source.setdefault("type", "color")
        for key, value in SOURCE_DEFAULTS.items():
            source.setdefault(key, copy.deepcopy(value))
        if source["type"] in AUDIO_SOURCE_KIND:
            source["kind"] = AUDIO_SOURCE_KIND[source["type"]]
            for key, value in AUDIO_DEFAULTS.items():
                source.setdefault(key, value)
    known = {source["id"] for source in cfg["sources"]}
    used = set()
    for scene in cfg["scenes"]:
        scene.setdefault("name", "Scene")
        scene.setdefault("items", [])
        scene["items"] = [item for item in scene["items"] if item.get("source") in known]
        for item in scene["items"]:
            item.setdefault("id", new_id())
            for key, value in ITEM_DEFAULTS.items():
                item.setdefault(key, value)
            item.pop("refit", None)
            used.add(item["source"])
    cfg["sources"] = [source for source in cfg["sources"] if source["id"] in used]
    for channel in cfg["audio"]:
        for key, value in DEFAULT_AUDIO[0].items():
            channel.setdefault(key, value)
    cfg["current_scene"] = max(0, min(int(cfg["current_scene"]), len(cfg["scenes"]) - 1))
    return cfg


def read_raw():
    """The config file as it is, or an empty dict if it's missing or broken."""
    try:
        return json.loads(CONFIG_FILE.read_text("utf-8"))
    except (OSError, ValueError):
        return {}


def load():
    """Loads the config: migrated, merged over the defaults and normalized."""
    return normalize(merge(DEFAULTS, migrate(read_raw())))


def load_language():
    """The stored language, needed before the window is built."""
    value = read_raw().get("language", "")
    return value if isinstance(value, str) else ""


def save(cfg):
    """Saves the config, only readable by the user because it holds the stream key.
    Writes to a temporary file first, so a crash can't leave a half-written config.
    """
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(cfg, handle, indent=2, ensure_ascii=False)
    os.replace(tmp, CONFIG_FILE)


BACKUP_DIR = CONFIG_DIR / "backups"
BACKUP_KEEP = 20
EXPORT_FORMAT = "tuxstudio-scenes"


def backup(reason="start"):
    """Copies the config into the backup folder and keeps only the newest backups.
    Returns the backup's path, or None if there's no config yet.
    """
    if not CONFIG_FILE.exists():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S")
    target = BACKUP_DIR / f"config_{stamp}_{reason}.json"
    counter = 1
    while target.exists():
        counter += 1
        target = BACKUP_DIR / f"config_{stamp}_{reason}-{counter}.json"
    data = CONFIG_FILE.read_bytes()
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    for old in list_backups()[BACKUP_KEEP:]:
        old.unlink(missing_ok=True)
    return target


def list_backups():
    """The config backups, newest first."""
    if not BACKUP_DIR.is_dir():
        return []
    return sorted(BACKUP_DIR.glob("config_*.json"), key=lambda path: path.stat().st_mtime, reverse=True)


def scene_collection(cfg):
    """The scenes and sources for exporting, without the screen sharing tokens that only work on this computer."""
    sources = copy.deepcopy(cfg["sources"])
    for source in sources:
        source.get("settings", {}).pop("restore_token", None)
    return {
        "format": EXPORT_FORMAT,
        "version": 1,
        "canvas": [cfg["video"]["width"], cfg["video"]["height"]],
        "current_scene": cfg["current_scene"],
        "sources": sources,
        "scenes": copy.deepcopy(cfg["scenes"]),
    }


def export_scenes(cfg, path):
    """Saves the scenes and sources as a file, see scene_collection()."""
    Path(path).write_text(json.dumps(scene_collection(cfg), indent=2, ensure_ascii=False), "utf-8")


def read_scenes(path):
    """Reads scenes and sources from an export file and normalizes them.

    Returns:
        A dict with sources, scenes and current_scene.

    Raises:
        ValueError: If the file can't be read or has no scenes.
    """
    try:
        data = json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(str(exc)) from exc
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list) or not data["scenes"]:
        raise ValueError("no scenes")
    loaded = normalize(merge(DEFAULTS, migrate({key: data[key] for key in ("scenes", "sources", "current_scene")
                                                if key in data})))
    return {"sources": loaded["sources"], "scenes": loaded["scenes"], "current_scene": loaded["current_scene"]}


def merge_scenes(cfg, collection):
    """Adds imported scenes and sources to the config. IDs that are already taken get new ones,
    names that are taken get a number. Returns the added scenes.
    """
    taken_sources = {source["id"] for source in cfg["sources"]}
    taken_items = {item["id"] for scene in cfg["scenes"] for item in scene["items"]}
    names = {scene["name"] for scene in cfg["scenes"]}
    mapping = {}
    for source in collection["sources"]:
        source = copy.deepcopy(source)
        if source["id"] in taken_sources:
            mapping[source["id"]] = new_id()
            source["id"] = mapping[source["id"]]
        taken_sources.add(source["id"])
        cfg["sources"].append(source)
    added = []
    for scene in collection["scenes"]:
        scene = copy.deepcopy(scene)
        name, counter = scene["name"], 1
        while name in names:
            counter += 1
            name = f"{scene['name']} ({counter})"
        scene["name"] = name
        names.add(name)
        for item in scene["items"]:
            item["source"] = mapping.get(item["source"], item["source"])
            if item["id"] in taken_items:
                item["id"] = new_id()
            taken_items.add(item["id"])
        cfg["scenes"].append(scene)
        added.append(scene)
    return added


def replace_scenes(cfg, collection):
    """Replaces all scenes and sources with the imported ones."""
    cfg["sources"] = copy.deepcopy(collection["sources"])
    cfg["scenes"] = copy.deepcopy(collection["scenes"])
    cfg["current_scene"] = min(max(0, int(collection.get("current_scene", 0))), len(cfg["scenes"]) - 1)
