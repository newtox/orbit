import pytest

QtCore = pytest.importorskip("PySide6.QtCore")

from tuxstudio.ui import browser_docks as docks  # noqa: E402


@pytest.mark.parametrize(("text", "name"), [
    ("newtox_", "newtox_"), ("@Newtox_", "newtox_"), ("https://www.twitch.tv/newtox_", "newtox_"),
    ("https://www.twitch.tv/popout/newtox_/chat?popout=", "newtox_"),
])
def test_twitch_names(text, name):
    assert docks.twitch_name(text) == name


def test_twitch_urls():
    assert docks.twitch_chat_url("newtox_") == "https://www.twitch.tv/popout/newtox_/chat?darkpopout"
    assert docks.twitch_chat_url("newtox_", dark=False).endswith("/chat?popout=")
    assert docks.twitch_mod_url("newtox_") == "https://www.twitch.tv/moderator/newtox_"


@pytest.mark.parametrize(("text", "url"), [
    ("newtox", "https://www.youtube.com/@newtox/live"),
    ("@newtox", "https://www.youtube.com/@newtox/live"),
    ("https://www.youtube.com/@newtox/videos", "https://www.youtube.com/@newtox/live"),
    ("UCQvWX73GQygcwXOTSf_VDVg", "https://www.youtube.com/channel/UCQvWX73GQygcwXOTSf_VDVg/live"),
])
def test_youtube_live_urls(text, url):
    assert docks.youtube_live_url(text) == url
    assert docks.is_youtube_live(url)


def test_youtube_video_and_chat():
    assert docks.video_id(QtCore.QUrl("https://www.youtube.com/watch?v=abc123&t=4")) == "abc123"
    assert docks.video_id(QtCore.QUrl("https://www.youtube.com/@newtox/live")) == ""
    assert docks.youtube_chat_url("abc123") == "https://www.youtube.com/live_chat?is_popout=1&v=abc123&dark_theme=1"
    assert not docks.is_youtube_live("https://www.youtube.com/live_chat?v=abc")
