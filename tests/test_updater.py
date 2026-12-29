import hashlib
import io
import json

import pytest

from tuxstudio import updater

PAYLOAD = b"\x7fELF" + b"x" * 1000


class FakeResponse(io.BytesIO):
    headers = {}


def release_json(version="9.9.9", payload=PAYLOAD, digest=True):
    asset = {"name": f"TuxStudio-{version}-x86_64.AppImage", "browser_download_url": "https://example/app",
             "size": len(payload)}
    if digest:
        asset["digest"] = "sha256:" + hashlib.sha256(payload).hexdigest()
    return {"tag_name": f"v{version}", "body": "Notes", "html_url": "https://example/release",
            "assets": [{"name": "tuxstudio-9.9.9.tar.gz"}, asset]}


@pytest.mark.parametrize(("a", "b", "newer"), [
    ("0.5.1", "0.5.0", True), ("0.10.0", "0.9.9", True), ("0.5.0", "0.5.0", False), ("0.4.9", "0.5.0", False),
    ("v1.0", "0.9.9", True),
])
def test_is_newer(a, b, newer):
    assert updater.is_newer(a, b) is newer


def test_latest_release_parses_the_appimage_asset():
    data = json.dumps(release_json()).encode()
    release = updater.latest_release(opener=lambda request: FakeResponse(data))
    assert release.version == "9.9.9"
    assert release.asset_name == "TuxStudio-9.9.9-x86_64.AppImage"
    assert release.sha256 == hashlib.sha256(PAYLOAD).hexdigest()
    assert release.notes == "Notes"


def test_latest_release_wraps_network_errors():
    def broken(request):
        raise OSError("offline")

    with pytest.raises(updater.UpdateError):
        updater.latest_release(opener=broken)


def test_download_replaces_the_appimage_in_place(tmp_path):
    current = tmp_path / f"TuxStudio-{updater.__version__}-x86_64.AppImage"
    current.write_bytes(b"old")
    release = updater.parse_release(release_json())
    seen = []
    path = updater.download(release, current, lambda d, t: seen.append((d, t)),
                            opener=lambda request: FakeResponse(PAYLOAD))
    assert path == current
    assert path.read_bytes() == PAYLOAD
    assert path.stat().st_mode & 0o111
    assert list(tmp_path.iterdir()) == [current]
    assert seen[-1] == (len(PAYLOAD), len(PAYLOAD))


def test_download_without_checksum(tmp_path):
    current = tmp_path / "TuxStudio.AppImage"
    current.write_bytes(b"old")
    release = updater.parse_release(release_json(digest=False))
    path = updater.download(release, current, opener=lambda request: FakeResponse(PAYLOAD))
    assert path == current
    assert current.read_bytes() == PAYLOAD


def test_download_rejects_wrong_checksum(tmp_path):
    current = tmp_path / "TuxStudio.AppImage"
    current.write_bytes(b"old")
    release = updater.parse_release(release_json())
    release.sha256 = "0" * 64
    with pytest.raises(updater.UpdateError):
        updater.download(release, current, opener=lambda request: FakeResponse(PAYLOAD))
    assert current.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [current]


def test_download_can_be_cancelled(tmp_path):
    current = tmp_path / "TuxStudio.AppImage"
    current.write_bytes(b"old")
    release = updater.parse_release(release_json())
    with pytest.raises(updater.Cancelled):
        updater.download(release, current, cancelled=lambda: True, opener=lambda request: FakeResponse(PAYLOAD))
    assert current.read_bytes() == b"old"
    assert list(tmp_path.iterdir()) == [current]


def test_clean_environment_drops_the_old_mount():
    env = {"APPDIR": "/tmp/.mount_old", "APPIMAGE": "/x", "PATH": "/tmp/.mount_old/usr/bin:/usr/bin",
           "LD_LIBRARY_PATH": "/tmp/.mount_old/lib", "HOME": "/home/justin"}
    clean = updater.clean_environment(env)
    assert clean == {"PATH": "/usr/bin", "HOME": "/home/justin"}


def test_relaunch_command_prefers_the_appimage(monkeypatch):
    monkeypatch.setenv("APPIMAGE", "/home/justin/TuxStudio.AppImage")
    assert updater.relaunch_command() == ["/home/justin/TuxStudio.AppImage"]
    monkeypatch.delenv("APPIMAGE")
    assert updater.relaunch_command()[1:] == ["-m", "tuxstudio"]
