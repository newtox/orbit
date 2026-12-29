from tuxstudio import desktop_entry


def test_install_and_remove(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    appimage = tmp_path / "Apps" / "TuxStudio $1-x86_64.AppImage"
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
    desktop_entry.entry_path().write_text("[Desktop Entry]\nExec=/home/justin/.local/bin/tuxstudio\n", "utf-8")
    assert not desktop_entry.is_appimage_entry()


def save_png(path):
    with open(path, "wb") as f:
        f.write(b"png")


def test_prepare_adds_a_hidden_entry(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    old, new = tmp_path / "old.AppImage", tmp_path / "new.AppImage"
    desktop_entry.prepare(old, save_png)
    assert desktop_entry.is_hidden()
    assert not desktop_entry.is_installed(old) and not desktop_entry.is_appimage_entry()
    desktop_entry.prepare(new, save_png)
    assert desktop_entry.is_hidden() and str(new) in desktop_entry.read_entry()
    desktop_entry.install(new, save_png)
    assert desktop_entry.is_installed(new) and not desktop_entry.is_hidden()


def test_prepare_keeps_a_visible_entry_visible(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    old, new = tmp_path / "old.AppImage", tmp_path / "new.AppImage"
    desktop_entry.install(old, save_png)
    desktop_entry.prepare(new, save_png)
    assert desktop_entry.is_installed(new)


def test_prepare_leaves_the_install_script_entry_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    desktop_entry.entry_path().parent.mkdir(parents=True)
    text = "[Desktop Entry]\nExec=/home/justin/.local/bin/tuxstudio\n"
    desktop_entry.entry_path().write_text(text, "utf-8")
    desktop_entry.prepare(tmp_path / "TuxStudio.AppImage", save_png)
    assert desktop_entry.read_entry() == text
