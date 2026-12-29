import pytest

pytest.importorskip("gi")

from types import SimpleNamespace  # noqa: E402

from tuxstudio.control import CommandError, Controller  # noqa: E402

SOURCES = [
    {"id": "s1", "type": "webcam", "name": "Webcam"},
    {"id": "s2", "type": "text", "name": ""},
    {"id": "s3", "type": "audio_output", "name": "Spotify"},
]


@pytest.fixture
def controller():
    items = [{"id": f"i{n}", "source": f"s{n}", "visible": True} for n in (1, 2, 3)]
    cfg = {"scenes": [{"name": "Game", "items": items}, {"name": "Pause", "items": []}], "current_scene": 0}
    engine = SimpleNamespace(find_source=lambda sid: next(s for s in SOURCES if s["id"] == sid),
                             apply_layout=lambda: None)
    window = SimpleNamespace(cfg=cfg, engine=engine, outputs={"stream": None, "record": None},
                             mixer_channels=lambda: [{"id": "mic", "kind": "input", "name": "Mic", "muted": True}])

    def set_item_visible(sid, visible):
        next(item for item in items if item["id"] == sid)["visible"] = visible

    window.set_item_visible = set_item_visible
    return Controller(window)


def test_state_has_scenes_sources_and_channels(controller):
    state = controller("state", {}, False)
    assert state["scene"] == 0 and [scene["name"] for scene in state["scenes"]] == ["Game", "Pause"]
    assert [source["id"] for source in state["scenes"][0]["sources"]] == ["i1", "i2"]
    assert state["channels"] == [{"id": "mic", "name": "Mic", "muted": True, "gain": 0.0}]
    assert state["stream"] is None and state["recording"] is None


@pytest.mark.parametrize("emergency", [False, True])
def test_source_is_shown_and_hidden(controller, emergency):
    item = controller.cfg["scenes"][0]["items"][0]
    controller("source", {"source": "web"}, emergency)
    assert item["visible"] is False
    controller("source", {"source": "i1", "mode": "hide"}, emergency)
    assert item["visible"] is False
    controller("source", {"source": "Webcam"}, emergency)
    assert item["visible"] is True


def test_audio_sources_and_unknown_names_are_rejected(controller):
    with pytest.raises(CommandError):
        controller("source", {"source": "Spotify"}, False)
    with pytest.raises(CommandError):
        controller("source", {"source": "Webcam", "mode": "blink"}, False)
