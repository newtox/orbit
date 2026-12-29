import os
import socket

import pytest

from tuxstudio import desktop_entry, legacy


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(legacy, "CONFIG_DIR", tmp_path / "config" / "tuxstudio")
    monkeypatch.setattr(legacy, "CONFIG_FILE", tmp_path / "config" / "tuxstudio" / "config.json")
    monkeypatch.setattr(legacy, "DATA_DIR", tmp_path / "share" / "tuxstudio")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    return tmp_path


def test_settings_backups_and_logins_are_copied(home):
    assert not legacy.can_take_over()
    old = home / "config" / "orbit"
    (old / "backups").mkdir(parents=True)
    (old / "backups" / "config_1.json").write_text("{}")
    (old / "config.json").write_text('{"scenes": []}')
    os.chmod(old / "config.json", 0o600)
    browser = home / "share" / "orbit" / "browser"
    (browser / "cache").mkdir(parents=True)
    (browser / "cache" / "big").write_text("x")
    (browser / "Cookies").write_text("login")
    assert legacy.can_take_over()
    legacy.take_over()
    new = home / "config" / "tuxstudio"
    assert (new / "config.json").read_text() == '{"scenes": []}'
    assert (new / "config.json").stat().st_mode & 0o777 == 0o600
    assert (new / "backups" / "config_1.json").is_file()
    assert (home / "share" / "tuxstudio" / "browser" / "Cookies").read_text() == "login"
    assert not (home / "share" / "tuxstudio" / "browser" / "cache").exists()
    assert not legacy.can_take_over()


def test_running_orbit_is_noticed(home):
    assert not legacy.old_version_running()
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(home / "orbit-control.sock"))
        server.listen()
        assert legacy.old_version_running()


@pytest.mark.parametrize("hidden", [False, True])
def test_menu_entry_of_an_appimage_is_replaced(home, hidden):
    old = home / "share" / "applications" / "de.newtox.Orbit.desktop"
    old.parent.mkdir(parents=True)
    old.write_text("[Desktop Entry]\nX-AppImage-Version=0.6.0\n" + ("NoDisplay=true\n" if hidden else ""))
    desktop_entry.prepare("/opt/Orbit.AppImage", lambda path: open(path, "wb").close())
    assert not old.exists()
    assert "/opt/Orbit.AppImage" in desktop_entry.read_entry() and desktop_entry.is_hidden() is hidden
