import pytest

from tuxstudio import ctl


@pytest.mark.parametrize("command", ["status", "scenes", "scene", "channels", "mute", "unmute", "volume",
                                     "start-stream", "stop-stream", "start-recording", "stop-recording"])
def test_every_command_has_help_with_examples(command, capsys):
    with pytest.raises(SystemExit) as exit_info:
        ctl.build_parser().parse_args([command, "--help"])
    assert exit_info.value.code == 0
    text = capsys.readouterr().out
    assert f"tuxstudio ctl {command}" in text
    assert "Examples:" in text


def test_negative_volume_is_not_an_option():
    args = ctl.build_parser().parse_args(["volume", "Spotify", "-12"])
    assert args.channel == "Spotify" and args.db == "-12"


def test_not_running(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert ctl.main(["status"]) == 2
    assert "not running" in capsys.readouterr().err
