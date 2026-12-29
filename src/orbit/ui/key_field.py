from PySide6.QtCore import QEvent, QKeyCombination, Qt, Signal
from PySide6.QtWidgets import QPushButton

from ..i18n import tr

MODIFIERS = (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier
             | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.KeypadModifier)
STRONG_MODIFIERS = (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.KeypadModifier)
IGNORED = {Qt.Key.Key_unknown, Qt.Key.Key_Shift, Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_AltGr,
           Qt.Key.Key_Meta, Qt.Key.Key_Super_L, Qt.Key.Key_Super_R, Qt.Key.Key_CapsLock, Qt.Key.Key_NumLock}
TYPING = {Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab, Qt.Key.Key_Backspace, Qt.Key.Key_Delete,
          Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down}
# Keys below this value produce a character, all others are keys like F1 or Home.
FIRST_SPECIAL_KEY = 0x01000000


def combination(key, modifiers):
    """The pressed keys as the number Qt and KDE use for them. None while only modifiers are pressed."""
    if not key or key in IGNORED:
        return None
    modifiers &= MODIFIERS
    if key == Qt.Key.Key_Backtab:
        key = Qt.Key.Key_Tab
        modifiers |= Qt.KeyboardModifier.ShiftModifier
    # KDE reports Shift+1 as "!" without Shift, because Shift was used up to get that character.
    if key < FIRST_SPECIAL_KEY and key != Qt.Key.Key_Space and not chr(key).isalpha():
        modifiers &= ~Qt.KeyboardModifier.ShiftModifier
    return QKeyCombination(modifiers, Qt.Key(key)).toCombined()


def blocks_typing(key):
    """Whether the key is needed for typing. As a global shortcut it would stop working everywhere else."""
    pressed = QKeyCombination.fromCombined(key)
    if pressed.keyboardModifiers() & STRONG_MODIFIERS:
        return False
    return pressed.key() < FIRST_SPECIAL_KEY or pressed.key() in TYPING


class KeyField(QPushButton):
    """Shows a key combination and records a new one after a click. Esc cancels."""

    recorded = Signal(int)
    recording = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("key")
        self.active = False
        self.keys = ""
        self.clicked.connect(self.record)
        self.set_keys("")

    def set_keys(self, text):
        self.keys = text
        if not self.active:
            self.setText(text or tr("Not set"))

    def record(self):
        self.active = True
        self.setText(tr("Press keys …"))
        self.setFocus()
        self.recording.emit(True)

    def stop(self):
        if not self.active:
            return
        self.active = False
        self.set_keys(self.keys)
        self.recording.emit(False)

    def event(self, event):
        """Catches every key while recording, also Tab, Esc and the shortcuts of the window."""
        if self.active:
            if event.type() == QEvent.Type.ShortcutOverride:
                event.accept()
                return True
            if event.type() == QEvent.Type.KeyPress:
                self._pressed(event)
                return True
            if event.type() in (QEvent.Type.FocusOut, QEvent.Type.Hide):
                self.stop()
        return super().event(event)

    def _pressed(self, event):
        if event.key() == Qt.Key.Key_Escape and not event.modifiers():
            self.stop()
            return
        key = combination(event.key(), event.modifiers())
        if key is not None:
            self.stop()
            self.recorded.emit(key)
