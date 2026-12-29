import pytest

from tuxstudio.accents import ACCENTS, DEFAULT_ACCENT, accent_colors, accent_names


def test_every_accent_has_a_label():
    assert {name for name, _label in accent_names()} == set(ACCENTS)
    assert DEFAULT_ACCENT == "pink"


@pytest.mark.parametrize("theme", ["dark", "light"])
def test_unknown_accent_falls_back(theme):
    assert accent_colors("nope", theme) == accent_colors(DEFAULT_ACCENT, theme)
    assert accent_colors("green", theme)["accent"] == ACCENTS["green"][theme][0]
