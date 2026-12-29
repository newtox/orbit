import pytest

pytest.importorskip("gi")

from tuxstudio.audio import capture_device, gain_to_volume


def test_output_capture_uses_monitor():
    assert capture_device("output", "alsa_output.usb-headset") == "alsa_output.usb-headset.monitor"
    assert capture_device("output", "") == "@DEFAULT_MONITOR@"


def test_input_capture_uses_device():
    assert capture_device("input", "alsa_input.mic") == "alsa_input.mic"
    assert capture_device("input", "") is None


def test_gain_to_volume():
    assert gain_to_volume(0) == 1.0
    assert gain_to_volume(-60) == 0.0
    assert abs(gain_to_volume(-6) - 0.501) < 0.01
