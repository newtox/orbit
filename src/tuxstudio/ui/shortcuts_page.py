from PySide6 import QtCore, QtWidgets

from ..i18n import tr
from .key_field import KeyField, blocks_typing
from .widgets import tool


class ShortcutsPage(QtWidgets.QWidget):
    """The settings tab for the global shortcuts. Changes apply right away, because the desktop
    stores the keys. On KDE the keys are set here, elsewhere in the desktop's own dialog.
    """

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        self.message = ""
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        self.enabled = QtWidgets.QCheckBox(tr("Enable global shortcuts"))
        self.enabled.setChecked(bool(window.cfg["hotkeys"].get("enabled")))
        self.enabled.toggled.connect(self._toggle)
        layout.addWidget(self.enabled)
        self.status = QtWidgets.QLabel()
        self.status.setObjectName("sub")
        self.status.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        rows = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(rows)
        grid.setContentsMargins(0, 0, 10, 0)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(0, 1)
        self.fields = {}
        self.clear_buttons = {}
        self.shortcuts = window.shortcut_list()
        for row, (sid, description, _trigger) in enumerate(self.shortcuts):
            label = QtWidgets.QLabel(description)
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            label.setToolTip(description)
            # Long channel names would otherwise push the keys out of the page.
            label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
            field = KeyField()
            field.setMinimumWidth(190)
            field.recorded.connect(lambda key, s=sid: self._set_key(s, key))
            field.recording.connect(lambda on, s=sid: self._recording(s, on))
            clear = tool("close", tr("Remove shortcut"))
            clear.clicked.connect(lambda _checked=False, s=sid: self._set_key(s, None))
            grid.addWidget(label, row, 0)
            grid.addWidget(field, row, 1)
            grid.addWidget(clear, row, 2)
            self.fields[sid] = field
            self.clear_buttons[sid] = clear
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumHeight(330)
        scroll.setWidget(rows)
        layout.addWidget(scroll, 1)

        self.change = QtWidgets.QPushButton(tr("Change shortcuts …"))
        self.change.clicked.connect(window.configure_shortcuts)
        layout.addWidget(self.change, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        window.shortcutsChanged.connect(self.refresh)
        self.refresh()

    def _toggle(self, enabled):
        self.message = ""
        self.window_.set_shortcuts_enabled(enabled)

    def _recording(self, sid, on):
        """While keys are recorded, a shortcut of TuxStudio must not do anything, e.g. start the stream.
        KDE keeps its keys from us, so pressing one only shows what it's used for.
        """
        self.message = ""
        self.window_.shortcut_recorder = (lambda pressed: self._already_used(sid, pressed)) if on else None
        self.refresh()

    def _already_used(self, sid, pressed):
        field = self.fields[sid]
        field.stop()
        if pressed != sid:
            keys = self.fields[pressed].keys if pressed in self.fields else ""
            name = next((text for known, text, _trigger in self.shortcuts if known == pressed), pressed)
            self._show(tr("{key} is already used by: {name}", key=keys, name=name))

    def _set_key(self, sid, key):
        self.message = ""
        if key is not None and blocks_typing(key):
            self._show(tr("This key is needed for typing. Please combine it with Ctrl, Alt or Meta, "
                          "or use a function key or the number pad."))
            return
        error = self.window_.set_shortcut_key(sid, key)
        if error:
            self._show(error)

    def _show(self, message):
        self.message = message
        self.refresh()

    def refresh(self):
        """Shows whether the shortcuts work and which keys they have. Shows the suggested keys while they are off."""
        window = self.window_
        bound = window.shortcuts_bound
        editable = window.shortcuts_editable()
        if self.message:
            text = self.message
        elif bound is not None:
            text = (tr("Click a key to change it. The shortcuts also work while another window has the focus.")
                    if editable else tr("Active. The shortcuts also work while another window has the focus."))
        elif window.shortcuts_error:
            text = tr("Global shortcuts: {error}", error=window.shortcuts_error)
        elif self.enabled.isChecked():
            text = tr("Waiting for the desktop to confirm the shortcuts …")
        else:
            text = tr("Control TuxStudio while a game or another window has the focus.")
        self.status.setText(text)
        for sid, _description, trigger in self.shortcuts:
            if bound is None:
                keys = trigger.replace("CTRL", tr("Ctrl")).replace("SHIFT", tr("Shift")).replace("ALT", tr("Alt"))
            else:
                keys = bound.get(sid, "")
            self.fields[sid].set_keys(keys)
            self.fields[sid].setEnabled(bound is not None and editable)
            self.clear_buttons[sid].setVisible(editable)
            self.clear_buttons[sid].setEnabled(bool(keys))
        self.change.setVisible(bound is not None and not editable)
