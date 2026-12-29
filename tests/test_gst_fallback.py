import pytest

pytest.importorskip("gi")

from tuxstudio import gst


def test_fallback_set_matches_host_version(tmp_path):
    (tmp_path / "1.24").mkdir()
    (tmp_path / "1.20").mkdir()
    assert gst.fallback_set(str(tmp_path), (1, 26, 0, 0)) == str(tmp_path / "1.24")
    assert gst.fallback_set(str(tmp_path), (1, 24, 2, 0)) == str(tmp_path / "1.24")
    assert gst.fallback_set(str(tmp_path), (1, 22, 9, 0)) == str(tmp_path / "1.20")
    assert gst.fallback_set(str(tmp_path), (1, 20, 4, 0)) == str(tmp_path / "1.20")
    assert gst.fallback_set(str(tmp_path), (1, 18, 0, 0)) == ""


def test_fallback_set_without_versions_uses_folder(tmp_path):
    assert gst.fallback_set(str(tmp_path), (1, 24, 0, 0)) == str(tmp_path)
