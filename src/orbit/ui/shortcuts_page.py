from PySide6 import QtCore, QtWidgets

from ..i18n import tr


class ShortcutsPage(QtWidgets.QWidget):
    """The settings tab for the global shortcuts. Changes apply right away, because the desktop
    owns the keys and OK or Cancel couldn't undo them.
    """

    def __init__(self, window):
        super().__init__()
        self.window_ = window
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        self.enabled = QtWidgets.QCheckBox(tr("Enable global shortcuts"))
        self.enabled.setChecked(bool(window.cfg["hotkeys"].get("enabled")))
        self.enabled.toggled.connect(window.set_shortcuts_enabled)
        layout.addWidget(self.enabled)
        self.status = QtWidgets.QLabel()
        self.status.setObjectName("sub")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        rows = QtWidgets.QWidget()
        grid = QtWidgets.QGridLayout(rows)
        grid.setContentsMargins(0, 0, 10, 0)
        grid.setColumnStretch(0, 1)
        self.keys = {}
        self.shortcuts = window.shortcut_list()
        for row, (sid, description, _trigger) in enumerate(self.shortcuts):
            key = QtWidgets.QLabel()
            label = QtWidgets.QLabel(description)
            label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            label.setToolTip(description)
            # Long channel names would otherwise push the keys out of the page.
            label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
            grid.addWidget(label, row, 0)
            grid.addWidget(key, row, 1, QtCore.Qt.AlignmentFlag.AlignRight)
            self.keys[sid] = key
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(rows)
        layout.addWidget(scroll, 1)

        self.change = QtWidgets.QPushButton(tr("Change shortcuts …"))
        self.change.clicked.connect(window.configure_shortcuts)
        layout.addWidget(self.change, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        window.shortcutsChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        """Shows whether the shortcuts work and which keys the desktop assigned.
        Shows the suggested keys while they are off.
        """
        window = self.window_
        bound = window.shortcuts_bound
        if bound is not None:
            self.status.setText(tr("Active. The shortcuts also work while another window has the focus."))
        elif window.shortcuts_error:
            self.status.setText(tr("Global shortcuts: {error}", error=window.shortcuts_error))
        elif self.enabled.isChecked():
            self.status.setText(tr("Waiting for the desktop to confirm the shortcuts …"))
        else:
            self.status.setText(tr("Control Orbit while a game or another window has the focus. "
                                   "Your desktop may ask once to confirm the shortcuts."))
        for sid, _description, trigger in self.shortcuts:
            if bound is None:
                keys = trigger.replace("CTRL", tr("Ctrl")).replace("SHIFT", tr("Shift"))
                self.keys[sid].setText(keys or tr("Not set"))
            else:
                self.keys[sid].setText(bound.get(sid) or tr("Not set"))
            self.keys[sid].setEnabled(bound is not None)
        self.change.setEnabled(bound is not None)
