import json
import os
import socket

import pytest

from orbit import desktop_entry, legacy


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, "CONFIG_DIR", tmp_path / "config" / "orbit")
    monkeypatch.setattr(legacy, "CONFIG_FILE", tmp_path / "config" / "orbit" / "config.json")
    monkeypatch.setattr(legacy, "DATA_DIR", tmp_path / "share" / "orbit")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    return tmp_path


def test_settings_backups_and_logins_are_copied(home):
    assert not legacy.can_take_over()
    old = home / "config" / "tuxstudio"
    (old / "backups").mkdir(parents=True)
    (old / "backups" / "config_1.json").write_text("{}")
    (old / "config.json").write_text('{"scenes": []}')
    os.chmod(old / "config.json", 0o600)
    browser = home / "share" / "tuxstudio" / "browser"
    (browser / "cache").mkdir(parents=True)
    (browser / "cache" / "big").write_text("x")
    (browser / "Cookies").write_text("login")
    assert legacy.can_take_over()
    legacy.take_over()
    new = home / "config" / "orbit"
    assert (new / "config.json").read_text() == '{"scenes": []}'
    assert (new / "config.json").stat().st_mode & 0o777 == 0o600
    assert (new / "backups" / "config_1.json").is_file()
    assert (home / "share" / "orbit" / "browser" / "Cookies").read_text() == "login"
    assert not (home / "share" / "orbit" / "browser" / "cache").exists()
    assert not legacy.can_take_over()


def test_settings_from_before_tuxstudio_are_put_aside(home):
    for name, text in (("orbit", '{"from": "0.6"}'), ("tuxstudio", '{"from": "0.8", "accent": "pink"}')):
        (home / "config" / name).mkdir(parents=True)
        (home / "config" / name / "config.json").write_text(text)
        (home / "share" / name / "browser").mkdir(parents=True)
        (home / "share" / name / "browser" / name).touch()
    legacy.take_over()
    assert json.loads((home / "config" / "orbit" / "config.json").read_text()) == {"from": "0.8", "accent": "violet"}
    assert (home / "config" / "orbit-0.6" / "config.json").read_text() == '{"from": "0.6"}'
    assert [path.name for path in (home / "share" / "orbit" / "browser").iterdir()] == ["tuxstudio"]
    assert not legacy.can_take_over()


def test_an_interrupted_copy_is_done_again(home):
    for name in ("orbit", "orbit-0.6", "tuxstudio"):
        (home / "config" / name).mkdir(parents=True)
        (home / "config" / name / "config.json").write_text(f'{{"from": "{name}"}}')
    assert legacy.can_take_over()
    legacy.take_over()
    assert "tuxstudio" in (home / "config" / "orbit" / "config.json").read_text()
    assert "0.6" in (home / "config" / "orbit-0.6" / "config.json").read_text()


def test_settings_from_orbit_0_6_just_stay(home):
    (home / "config" / "orbit").mkdir(parents=True)
    (home / "config" / "orbit" / "config.json").write_text("{}")
    assert not legacy.can_take_over()


def test_running_tuxstudio_is_noticed(home):
    assert not legacy.old_version_running()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(home / "tuxstudio-control.sock"))
        server.listen()
        assert legacy.old_version_running()


@pytest.mark.parametrize("hidden", [False, True])
def test_menu_entry_of_an_appimage_is_replaced(home, hidden):
    old = home / "share" / "applications" / "de.newtox.TuxStudio.desktop"
    old.parent.mkdir(parents=True)
    old.write_text("[Desktop Entry]\nX-AppImage-Version=0.8.0\n" + ("NoDisplay=true\n" if hidden else ""))
    desktop_entry.prepare("/opt/Orbit.AppImage", lambda path: open(path, "wb").close())
    assert not old.exists()
    assert "/opt/Orbit.AppImage" in desktop_entry.read_entry() and desktop_entry.is_hidden() is hidden
