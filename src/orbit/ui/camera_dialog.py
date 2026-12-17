from PySide6 import QtCore, QtWidgets

from .. import v4l2
from ..i18n import tr


def control_label(name):
    """The translated name of a camera control, or the driver's name if it's unknown."""
    return {
        "Brightness": tr("Brightness"),
        "Contrast": tr("Contrast"),
        "Saturation": tr("Saturation"),
        "Hue": tr("Hue"),
        "Gamma": tr("Gamma"),
        "Gain": tr("Gain"),
        "Sharpness": tr("Sharpness"),
        "Backlight Compensation": tr("Backlight compensation"),
        "Power Line Frequency": tr("Power line frequency"),
        "White Balance, Automatic": tr("Automatic white balance"),
        "White Balance Temperature, Auto": tr("Automatic white balance"),
        "White Balance Temperature": tr("White balance temperature"),
        "Auto Exposure": tr("Exposure mode"),
        "Exposure, Auto": tr("Exposure mode"),
        "Exposure Time, Absolute": tr("Exposure time"),
        "Exposure (Absolute)": tr("Exposure time"),
        "Exposure, Auto Priority": tr("Lower frame rate in low light"),
        "Exposure, Dynamic Framerate": tr("Lower frame rate in low light"),
        "Focus, Automatic Continuous": tr("Autofocus"),
        "Focus, Auto": tr("Autofocus"),
        "Focus, Absolute": tr("Focus"),
        "Focus (absolute)": tr("Focus"),
        "Zoom, Absolute": tr("Zoom"),
        "Pan, Absolute": tr("Pan"),
        "Tilt, Absolute": tr("Tilt"),
        "Privacy": tr("Privacy"),
    }.get(name, name)


class IntegerControl(QtWidgets.QWidget):
    valueChanged = QtCore.Signal(int)

    def __init__(self, setting):
        super().__init__()
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.spin = QtWidgets.QSpinBox()
        step = max(1, setting.step)
        for widget in (self.slider, self.spin):
            widget.setRange(setting.minimum, setting.maximum)
            widget.setSingleStep(step)
        self.slider.setPageStep(max(step, (setting.maximum - setting.minimum) // 10))
        self.spin.setMinimumWidth(80)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.spin)
        self.set_value(setting.value)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)

    def set_value(self, value):
        """Sets slider and spin box without reporting a change."""
        for widget in (self.slider, self.spin):
            widget.blockSignals(True)
            widget.setValue(int(value))
            widget.blockSignals(False)

    def _from_slider(self, value):
        self.spin.blockSignals(True)
        self.spin.setValue(value)
        self.spin.blockSignals(False)
        self.valueChanged.emit(value)

    def _from_spin(self, value):
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.valueChanged.emit(value)


class BooleanControl(QtWidgets.QCheckBox):
    valueChanged = QtCore.Signal(int)

    def __init__(self, setting):
        super().__init__()
        self.set_value(setting.value)
        self.toggled.connect(lambda checked: self.valueChanged.emit(int(checked)))

    def set_value(self, value):
        self.blockSignals(True)
        self.setChecked(bool(value))
        self.blockSignals(False)


class MenuControl(QtWidgets.QComboBox):
    valueChanged = QtCore.Signal(int)

    def __init__(self, setting):
        super().__init__()
        for index, label in setting.options:
            self.addItem(label, index)
        self.set_value(setting.value)
        self.currentIndexChanged.connect(lambda _i: self.valueChanged.emit(int(self.currentData())))

    def set_value(self, value):
        self.blockSignals(True)
        index = self.findData(int(value))
        if index >= 0:
            self.setCurrentIndex(index)
        self.blockSignals(False)


def make_control(setting):
    """The right widget for a camera control: checkbox, list or slider."""
    if setting.kind == v4l2.BOOLEAN:
        return BooleanControl(setting)
    if setting.kind in (v4l2.MENU, v4l2.INTEGER_MENU):
        return MenuControl(setting)
    return IntegerControl(setting)


class CameraDialog(QtWidgets.QDialog):
    def __init__(self, path, values, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Camera settings"))
        self.setWindowFlag(QtCore.Qt.WindowType.WindowMaximizeButtonHint, False)
        self.values = {str(k): int(v) for k, v in (values or {}).items()}
        self.device = v4l2.Device(path)
        self.settings = self.device.settings()
        self.original = {str(s.id): s.value for s in self.settings}
        self.defaults = {str(s.id): s.default for s in self.settings}
        self.widgets = {}

        layout = QtWidgets.QVBoxLayout(self)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        holder = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(holder)
        form.setSpacing(10)
        if not self.settings:
            form.addRow(QtWidgets.QLabel(tr("This device has no adjustable settings.")))
        for setting in self.settings:
            widget = make_control(setting)
            widget.valueChanged.connect(lambda value, cid=setting.id: self._changed(cid, value))
            self.widgets[setting.id] = widget
            form.addRow(control_label(setting.name), widget)
        scroll.setWidget(holder)
        layout.addWidget(scroll, 1)

        buttons = QtWidgets.QDialogButtonBox()
        reset = buttons.addButton(tr("Defaults"), QtWidgets.QDialogButtonBox.ButtonRole.ResetRole)
        ok = buttons.addButton(tr("OK"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setObjectName("primary")
        buttons.addButton(tr("Cancel"), QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        reset.clicked.connect(self._reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._refresh()
        self.resize(520, min(640, holder.sizeHint().height() + 90))

    def _changed(self, cid, value):
        """Applies a changed value to the camera at once and remembers it."""
        try:
            self.device.set(cid, value)
        except OSError:
            pass
        self.values[str(cid)] = int(value)
        self._refresh()

    def _refresh(self):
        """Disables controls the camera ignores right now, e.g. exposure time while auto exposure is on,
        and shows the values the camera picked for them.
        """
        for setting in self.settings:
            flags = self.device.flags(setting.id)
            widget = self.widgets[setting.id]
            widget.setEnabled(not flags & (v4l2.FLAG_INACTIVE | v4l2.FLAG_GRABBED | v4l2.FLAG_DISABLED))
            if flags & v4l2.FLAG_INACTIVE:
                try:
                    widget.set_value(self.device.get(setting.id))
                except OSError:
                    pass

    def _reset(self):
        """Puts all controls back to the camera's defaults."""
        self._write(self.defaults)
        self.values = {}

    def _write(self, values):
        """Writes the values to the camera. Runs twice, because some controls only become active
        after another one is set.
        """
        for _round in range(2):
            for setting in self.settings:
                value = values.get(str(setting.id))
                if value is None:
                    continue
                try:
                    self.device.set(setting.id, value)
                except OSError:
                    continue
                self.widgets[setting.id].set_value(value)
            self._refresh()

    def reject(self):
        """Cancelling puts the camera back to the values it had before."""
        self._write(self.original)
        super().reject()

    def done(self, result):
        """Closes the camera device when the dialog closes."""
        super().done(result)
        self.device.close()
