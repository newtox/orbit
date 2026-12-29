import json

from tuxstudio import config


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
    cfg = config.merge(config.DEFAULTS, {"sources": [{"id": "x", "type": "text"}],
                                         "scenes": [{"name": "A", "items": [{"id": "i", "source": "x"}]}],
                                         "current_scene": 7})
    config.normalize(cfg)
    item = cfg["scenes"][0]["items"][0]
    assert item["locked"] is False and item["visible"] is True and item["rotation"] == 0
    assert cfg["sources"][0]["settings"] == {} and cfg["sources"][0]["filters"] == []
    assert cfg["current_scene"] == 0


def test_old_scenes_become_shared_sources():
    data = config.migrate({"scenes": [
        {"name": "A", "sources": [{"id": "cam", "type": "webcam", "name": "Cam", "settings": {"device": "Kiyo"},
                                   "filters": [{"id": "f", "type": "crop"}], "x": 5, "w": 640, "locked": True}]},
        {"name": "B", "sources": [{"id": "txt", "type": "text", "name": "Hi"}]},
    ]})
    cfg = config.normalize(config.merge(config.DEFAULTS, data))
    assert [s["id"] for s in cfg["sources"]] == ["cam", "txt"]
    assert cfg["sources"][0]["settings"] == {"device": "Kiyo"}
    assert cfg["sources"][0]["filters"][0]["type"] == "crop"
    item = cfg["scenes"][0]["items"][0]
    assert item["source"] == "cam" and item["x"] == 5 and item["w"] == 640 and item["locked"] is True
    assert "settings" not in item and "sources" not in cfg["scenes"][0]
    assert cfg["scenes"][1]["items"][0]["source"] == "txt"


def test_unused_sources_and_dangling_items_are_dropped():
    cfg = config.merge(config.DEFAULTS, {"sources": [{"id": "a", "type": "text"}, {"id": "b", "type": "text"}],
                                         "scenes": [{"name": "A", "items": [{"id": "1", "source": "a"},
                                                                            {"id": "2", "source": "gone"}]}]})
    config.normalize(cfg)
    assert [s["id"] for s in cfg["sources"]] == ["a"]
    assert [i["id"] for i in cfg["scenes"][0]["items"]] == ["1"]


def test_save_and_load_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")
    cfg = config.load()
    cfg["stream"]["key"] = "secret"
    config.save(cfg)
    assert (tmp_path / "config.json").stat().st_mode & 0o777 == 0o600
    assert json.loads((tmp_path / "config.json").read_text())["stream"]["key"] == "secret"
    assert config.load()["stream"]["key"] == "secret"


def test_mixer_channels_become_sources_in_every_scene():
    data = {
        "audio": [
            {"id": "desktop", "kind": "output", "name": "", "device": "", "gain": 0.0, "muted": False},
            {"id": "spot", "kind": "output", "name": "Spotify", "device": "tuxstudio-app:spotify",
             "device_label": "Spotify", "gain": -6.0, "muted": True, "color": "#ff0000"},
            {"id": "mic2", "kind": "input", "name": "", "device": "alsa_input.usb", "device_label": "Rode",
             "gain": 0.0, "muted": False},
        ],
        "scenes": [{"name": "A", "items": []}, {"name": "B", "items": []}],
        "mixer": {"horizontal": False, "order": ["spot", "desktop", "mic2"]},
    }
    cfg = config.normalize(config.merge(config.DEFAULTS, config.migrate(data)))
    assert [channel["id"] for channel in cfg["audio"]] == ["desktop"]
    sources = {source["id"]: source for source in cfg["sources"]}
    assert sources["spot"]["type"] == "audio_output"
    assert sources["spot"]["name"] == "Spotify"
    assert sources["spot"]["device"] == "tuxstudio-app:spotify"
    assert sources["spot"]["gain"] == -6.0 and sources["spot"]["muted"] is True
    assert sources["spot"]["color"] == "#ff0000"
    assert sources["mic2"]["type"] == "audio_input"
    assert sources["mic2"]["name"] == "Rode"
    for scene in cfg["scenes"]:
        assert {item["source"] for item in scene["items"]} == {"spot", "mic2"}
    assert cfg["mixer"]["order"] == ["spot", "desktop", "mic2"]
    again = config.normalize(config.merge(config.DEFAULTS, config.migrate(cfg)))
    assert len(again["sources"]) == 2
    assert all(len(scene["items"]) == 2 for scene in again["scenes"])
