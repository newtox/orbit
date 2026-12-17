import copy

from PySide6 import QtCore, QtWidgets

from ..i18n import tr

ROTATIONS = (0, 90, 180, 270)


def rotation_label(degrees):
    return {0: tr("0°"), 90: tr("90° right"), 180: tr("180°"), 270: tr("90° left")}[degrees]


class TransformDialog(QtWidgets.QDialog):
    changed = QtCore.Signal()

    def __init__(self, item, title, canvas, parent=None):
        super().__init__(parent)
        self.item = item
        self.backup = copy.deepcopy(item)
        self.setWindowTitle(tr("Transform for “{name}”", name=title))
        self.setWindowFlag(QtCore.Qt.WindowType.WindowMaximizeButtonHint, False)
        width, height = canvas
        layout = QtWidgets.QVBoxLayout(self)
        form = QtWidgets.QFormLayout()
        form.setSpacing(10)
        layout.addLayout(form)

        self.x = self._spin(-width * 4, width * 4, item["x"], " px")
        self.y = self._spin(-height * 4, height * 4, item["y"], " px")
        form.addRow(tr("Position"), self._pair(self.x, self.y, ","))
        self.w = self._spin(1, width * 8, max(1, item["w"]), " px")
        self.h = self._spin(1, height * 8, max(1, item["h"]), " px")
        form.addRow(tr("Size"), self._pair(self.w, self.h, "×"))
        self.keep = QtWidgets.QCheckBox(tr("Keep aspect ratio"))
        self.keep.setChecked(True)
        form.addRow("", self.keep)
        self.rotation = QtWidgets.QComboBox()
        for degrees in ROTATIONS:
            self.rotation.addItem(rotation_label(degrees), degrees)
        self.rotation.setCurrentIndex(max(0, self.rotation.findData(int(item.get("rotation", 0)) % 360)))
        form.addRow(tr("Rotation"), self.rotation)
        self.flip = QtWidgets.QCheckBox(tr("Mirror horizontally"))
        self.flip.setChecked(bool(item.get("flip")))
        form.addRow("", self.flip)

        buttons = QtWidgets.QDialogButtonBox()
        ok = buttons.addButton(tr("OK"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setObjectName("primary")
        buttons.addButton(tr("Cancel"), QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        layout.addStrut(380)
        layout.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetFixedSize)

        self.ratio = max(1, item["w"]) / max(1, item["h"])
        for box in (self.x, self.y):
            box.valueChanged.connect(self._apply)
        self.w.valueChanged.connect(lambda value: self._resized(value, self.h, self.ratio))
        self.h.valueChanged.connect(lambda value: self._resized(value, self.w, 1 / self.ratio))
        self.rotation.currentIndexChanged.connect(self._rotated)
        self.flip.toggled.connect(self._apply)

    def _spin(self, low, high, value, suffix):
        box = QtWidgets.QSpinBox()
        box.setRange(int(low), int(high))
        box.setValue(int(value))
        box.setSuffix(suffix)
        box.setMinimumWidth(110)
        return box

    def _pair(self, first, second, separator):
        holder = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(holder)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(first)
        row.addWidget(QtWidgets.QLabel(separator))
        row.addWidget(second)
        return holder

    def _set(self, box, value):
        box.blockSignals(True)
        box.setValue(int(round(value)))
        box.blockSignals(False)

    def _resized(self, value, other, ratio):
        """Keeps the other side in proportion if the aspect ratio is locked, otherwise remembers the new ratio."""
        if self.keep.isChecked():
            self._set(other, value / ratio)
        else:
            self.ratio = max(1, self.w.value()) / max(1, self.h.value())
        self._apply()

    def _rotated(self, _index):
        """Swaps width and height when the rotation changes between upright and sideways,
        around the same center.
        """
        old = int(self.item.get("rotation", 0)) % 180
        new = int(self.rotation.currentData()) % 180
        if old != new:
            w, h = self.w.value(), self.h.value()
            centre_x = self.x.value() + w / 2
            centre_y = self.y.value() + h / 2
            self._set(self.w, h)
            self._set(self.h, w)
            self._set(self.x, centre_x - h / 2)
            self._set(self.y, centre_y - w / 2)
            self.ratio = 1 / self.ratio
        self._apply()

    def _apply(self, *_args):
        """Writes the values to the item at once, so the preview follows."""
        self.item.update(x=self.x.value(), y=self.y.value(), w=self.w.value(), h=self.h.value(),
                         rotation=int(self.rotation.currentData()), flip=self.flip.isChecked())
        self.changed.emit()

    def reject(self):
        """Cancelling restores the item as it was before the dialog opened."""
        self.item.clear()
        self.item.update(self.backup)
        self.changed.emit()
        super().reject()
