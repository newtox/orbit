import pytest

pytest.importorskip("gi")

from tuxstudio import filters


def test_defaults_cover_all_kinds():
    assert set(filters.KINDS) == set(filters.DEFAULTS) == set(filters.ELEMENTS)


def test_new_filter_copies_defaults():
    flt = filters.new_filter("crop", "a")
    flt["params"]["left"] = 10
    assert filters.DEFAULTS["crop"]["left"] == 0


def test_params_fill_missing_keys():
    assert filters.params({"type": "color", "params": {"opacity": 50}})["contrast"] == 100


def test_opacity_multiplies_color_filters(monkeypatch):
    monkeypatch.setattr(filters, "available", lambda kind: True)
    item = {"filters": [
        {"id": "a", "type": "color", "enabled": True, "params": {"opacity": 50}},
        {"id": "b", "type": "color", "enabled": True, "params": {"opacity": 50}},
        {"id": "c", "type": "color", "enabled": False, "params": {"opacity": 0}},
    ]}
    assert filters.opacity(item) == 0.25


def test_rgb_parses_argb():
    assert filters._rgb("#ff00ff00") == (0, 255, 0)
    assert filters._rgb("#123456") == (0x12, 0x34, 0x56)
