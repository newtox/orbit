import json

from orbit import config


def test_merge_keeps_user_values_and_adds_defaults():
    merged = config.merge(config.DEFAULTS, {"video": {"fps": 30}})
    assert merged["video"] == {"width": 1920, "height": 1080, "fps": 30, "renderer": "gpu"}
    assert merged["transition"]["kind"] == "fade"


def test_migrate_old_audio_layout():
    data = config.migrate({"audio": {"desktop": {"enabled": True, "volume": 0.5, "muted": True},
                                     "mic": {"enabled": False}}})
    assert [c["id"] for c in data["audio"]] == ["desktop"]
    assert data["audio"][0]["kind"] == "output"
    assert data["audio"][0]["muted"] is True
    assert -6.1 < data["audio"][0]["gain"] < -5.9


def test_normalize_fills_item_defaults():
    cfg = config.merge(config.DEFAULTS, {"scenes": [{"name": "A", "sources": [{"id": "x", "type": "text"}]}],
                                         "current_scene": 7})
    config.normalize(cfg)
    item = cfg["scenes"][0]["sources"][0]
    assert item["locked"] is False and item["visible"] is True and item["settings"] == {}
    assert cfg["current_scene"] == 0


def test_save_and_load_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    cfg = config.load()
    cfg["stream"]["key"] = "secret"
    config.save(cfg)
    assert (tmp_path / "config.json").stat().st_mode & 0o777 == 0o600
    assert json.loads((tmp_path / "config.json").read_text())["stream"]["key"] == "secret"
    assert config.load()["stream"]["key"] == "secret"
