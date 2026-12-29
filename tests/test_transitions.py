import pytest

from tuxstudio.transitions import KINDS, ease, state


def test_ease_bounds():
    assert ease(-1) == 0
    assert ease(0.5) == 0.5
    assert ease(2) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_transition_ends_on_new_scene(kind):
    assert state(kind, 1.0, 1920) == (0.0, 0, 1.0, 0)


def test_cut_is_immediate():
    assert state("cut", 0.0, 1920) == (0.0, 0, 1.0, 0)


def test_fade_starts_on_old_scene():
    old_alpha, _, new_alpha, _ = state("fade", 0.0, 1920)
    assert old_alpha == 1.0 and new_alpha == 0.0


def test_fade_to_black_passes_black():
    old_alpha, _, new_alpha, _ = state("fade_black", 0.5, 1920)
    assert old_alpha == 0.0 and new_alpha == 0.0


def test_slide_moves_scenes_in_lockstep():
    _, old_dx, _, new_dx = state("slide", 0.5, 1920)
    assert old_dx == -960 and new_dx == 960
