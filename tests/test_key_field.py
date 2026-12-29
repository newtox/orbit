import pytest

pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import QKeyCombination, Qt

from tuxstudio.ui.key_field import blocks_typing, combination

SHIFT = Qt.KeyboardModifier.ShiftModifier
CTRL = Qt.KeyboardModifier.ControlModifier
NUM = Qt.KeyboardModifier.KeypadModifier
NONE = Qt.KeyboardModifier.NoModifier


def keys(modifiers, key):
    return QKeyCombination(modifiers, key).toCombined()


def test_modifiers_alone_are_no_combination():
    assert combination(Qt.Key.Key_Control, CTRL) is None
    assert combination(0, NONE) is None


def test_shift_is_dropped_where_it_only_makes_the_character():
    assert combination(Qt.Key.Key_Exclam, CTRL | SHIFT) == keys(CTRL, Qt.Key.Key_Exclam)
    assert combination(Qt.Key.Key_M, CTRL | SHIFT) == keys(CTRL | SHIFT, Qt.Key.Key_M)
    assert combination(Qt.Key.Key_F9, SHIFT) == keys(SHIFT, Qt.Key.Key_F9)


@pytest.mark.parametrize("modifiers, key, blocked", [
    (NONE, Qt.Key.Key_A, True), (SHIFT, Qt.Key.Key_A, True), (NONE, Qt.Key.Key_Return, True),
    (CTRL, Qt.Key.Key_A, False), (NONE, Qt.Key.Key_F8, False), (NUM, Qt.Key.Key_Comma, False),
])
def test_keys_for_typing_are_refused(modifiers, key, blocked):
    assert blocks_typing(keys(modifiers, key)) is blocked
