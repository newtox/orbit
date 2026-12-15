from orbit import desktop_entry


def test_install_and_remove(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    appimage = tmp_path / "Apps" / "Orbit $1-x86_64.AppImage"
    desktop_entry.install(appimage, lambda path: open(path, "wb").write(b"png"))
    text = desktop_entry.entry_path().read_text("utf-8")
    assert 'Exec="' in text and "\\$1" in text
    assert desktop_entry.is_installed(appimage)
    assert desktop_entry.is_appimage_entry()
    assert not desktop_entry.is_installed(tmp_path / "other.AppImage")
    assert desktop_entry.icon_path().read_bytes() == b"png"
    desktop_entry.remove()
    assert not desktop_entry.entry_path().exists() and not desktop_entry.icon_path().exists()


def test_install_script_entry_is_not_an_appimage_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    desktop_entry.entry_path().parent.mkdir(parents=True)
    desktop_entry.entry_path().write_text("[Desktop Entry]\nExec=/home/justin/.local/bin/orbit\n", "utf-8")
    assert not desktop_entry.is_appimage_entry()
