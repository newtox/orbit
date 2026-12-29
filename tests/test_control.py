import socket
import threading
import time

import pytest

from tuxstudio.control import CommandError, Job, find_channel, find_scene, parse_gain, request

SCENES = [{"name": "Gameplay"}, {"name": "Gleich geht's los"}, {"name": "Pause"}, {"name": "Pause lang"}]
CHANNELS = [
    {"id": "desktop", "kind": "output", "name": ""},
    {"id": "mic", "kind": "input", "name": "Mikrofon/AUX"},
    {"id": "a1b2", "kind": "output", "name": "Spotify"},
]


def title(channel):
    return channel["name"] or "Desktop Audio"


def test_find_scene_by_number_name_and_part():
    assert find_scene(SCENES, "2") == 1
    assert find_scene(SCENES, "gameplay") == 0
    assert find_scene(SCENES, "gleich") == 1
    assert find_scene(SCENES, "pause") == 2
    with pytest.raises(CommandError):
        find_scene(SCENES, "paus")
    with pytest.raises(CommandError):
        find_scene(SCENES, "9")


def test_find_channel_by_number_id_name_and_part():
    assert find_channel(CHANNELS, "mic", title)["id"] == "mic"
    assert find_channel(CHANNELS, "3", title)["id"] == "a1b2"
    assert find_channel(CHANNELS, "spotify", title)["id"] == "a1b2"
    assert find_channel(CHANNELS, "mikro", title)["id"] == "mic"
    assert find_channel(CHANNELS, "desktop audio", title)["id"] == "desktop"
    with pytest.raises(CommandError):
        find_channel(CHANNELS, "discord", title)


def test_parse_gain():
    assert parse_gain("-12") == -12
    assert parse_gain("-6,5 dB") == -6.5
    assert parse_gain("20") == 6
    assert parse_gain("-100") == -60
    with pytest.raises(CommandError):
        parse_gain("laut")


def test_job_is_either_run_or_cancelled_once():
    job = Job("mute", {})
    assert job.cancel()
    assert not job.claim()
    job = Job("mute", {})
    assert job.claim()
    assert not job.cancel()


def test_request_round_trip(tmp_path):
    path = str(tmp_path / "control.sock")
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(1)
    seen = {}

    def serve():
        conn, _ = server.accept()
        with conn:
            seen["data"] = conn.recv(65536)
            conn.sendall(b'{"ok": true, "message": "fine", "emergency": false}\n')

    thread = threading.Thread(target=serve)
    thread.start()
    reply = request("mute", {"channel": "mic"}, path=path, timeout=5)
    thread.join()
    server.close()
    assert reply["ok"] and reply["message"] == "fine"
    assert b'"channel": "mic"' in seen["data"]


def test_server_falls_back_when_main_thread_is_stuck(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication

    from tuxstudio.control import ControlServer

    app = QCoreApplication.instance() or QCoreApplication([])
    calls = []

    def handler(command, args, emergency):
        calls.append((command, emergency))
        return "done"

    server = ControlServer(handler, path=str(tmp_path / "c.sock"), main_timeout=0.5)
    assert server.start()
    try:
        replies = {}
        thread = threading.Thread(target=lambda: replies.setdefault("stuck", request("mute", path=server.path)))
        thread.start()
        thread.join(5)
        assert replies["stuck"]["emergency"] is True
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            app.processEvents()
        assert calls == [("mute", True)]
        thread = threading.Thread(target=lambda: replies.setdefault("live", request("status", path=server.path)))
        thread.start()
        while thread.is_alive():
            app.processEvents()
            time.sleep(0.01)
        assert replies["live"]["emergency"] is False
        assert calls[-1] == ("status", False)
    finally:
        server.stop()
