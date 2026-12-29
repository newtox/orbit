import json

import pytest

from tuxstudio import config


def collection_cfg():
    cfg = config.merge(config.DEFAULTS, {
        "sources": [{"id": "cam", "type": "webcam", "name": "Cam", "settings": {"device": "Kiyo"}},
                    {"id": "scr", "type": "screen", "name": "Screen", "settings": {"restore_token": "secret"}}],
        "scenes": [{"name": "Game", "items": [{"id": "i1", "source": "cam"}, {"id": "i2", "source": "scr"}]},
                   {"name": "Chat", "items": [{"id": "i3", "source": "cam"}]}],
        "current_scene": 1,
        "stream": {"key": "live_123"},
    })
    return config.normalize(cfg)


def test_export_contains_scenes_but_no_secrets(tmp_path):
    path = tmp_path / "scenes.json"
    config.export_scenes(collection_cfg(), path)
    data = json.loads(path.read_text("utf-8"))
    assert data["format"] == config.EXPORT_FORMAT
    assert [scene["name"] for scene in data["scenes"]] == ["Game", "Chat"]
    assert "stream" not in data and "live_123" not in path.read_text("utf-8")
    assert "restore_token" not in data["sources"][1]["settings"]


def test_import_replace_roundtrip(tmp_path):
    path = tmp_path / "scenes.json"
    config.export_scenes(collection_cfg(), path)
    cfg = config.normalize(config.merge(config.DEFAULTS, {}))
    config.replace_scenes(cfg, config.read_scenes(path))
    assert [scene["name"] for scene in cfg["scenes"]] == ["Game", "Chat"]
    assert cfg["current_scene"] == 1
    assert {source["id"] for source in cfg["sources"]} == {"cam", "scr"}


def test_import_merge_renames_and_remaps(tmp_path):
    path = tmp_path / "scenes.json"
    config.export_scenes(collection_cfg(), path)
    cfg = collection_cfg()
    added = config.merge_scenes(cfg, config.read_scenes(path))
    assert [scene["name"] for scene in cfg["scenes"]] == ["Game", "Chat", "Game (2)", "Chat (2)"]
    ids = [source["id"] for source in cfg["sources"]]
    assert len(ids) == len(set(ids)) == 4
    items = [item for scene in cfg["scenes"] for item in scene["items"]]
    assert len({item["id"] for item in items}) == len(items)
    assert all(item["source"] in ids for item in items)
    assert added[1]["items"][0]["source"] == added[0]["items"][0]["source"]


def test_old_full_config_can_be_imported(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(json.dumps({"scenes": [{"name": "A", "sources": [{"id": "t", "type": "text", "name": "Hi"}]}]}))
    collection = config.read_scenes(path)
    assert collection["scenes"][0]["items"][0]["source"] == "t"


def test_invalid_files_are_rejected(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("{}")
    with pytest.raises(ValueError):
        config.read_scenes(path)
    path.write_text("not json")
    with pytest.raises(ValueError):
        config.read_scenes(path)


def test_backups_rotate(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(config, "BACKUP_KEEP", 3)
    assert config.backup() is None
    (tmp_path / "config.json").write_text("{}")
    for _ in range(5):
        config.backup()
    backups = config.list_backups()
    assert len(backups) == 3
    assert all(oct(path.stat().st_mode)[-3:] == "600" for path in backups)
