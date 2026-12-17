from PySide6 import QtCore, QtWidgets

from .. import config, filters
from ..i18n import tr
from .dialogs import ColorButton
from .icons import icon
from .widgets import tool

ID_ROLE = QtCore.Qt.ItemDataRole.UserRole


class Slider(QtWidgets.QWidget):
    valueChanged = QtCore.Signal(int)

    def __init__(self, low, high, value, suffix=""):
        super().__init__()
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Orientation.Horizontal)
        self.slider.setRange(low, high)
        self.slider.setValue(int(value))
        self.box = QtWidgets.QSpinBox()
        self.box.setRange(low, high)
        self.box.setValue(int(value))
        self.box.setSuffix(suffix)
        self.box.setFixedWidth(90)
        layout.addWidget(self.slider, 1)
        layout.addWidget(self.box)
        self.slider.valueChanged.connect(self._slider)
        self.box.valueChanged.connect(self._box)

    def _slider(self, value):
        if self.box.value() != value:
            self.box.setValue(value)
        self.valueChanged.emit(value)

    def _box(self, value):
        if self.slider.value() != value:
            self.slider.setValue(value)


class FiltersDialog(QtWidgets.QDialog):
    changed = QtCore.Signal()

    def __init__(self, item, engine, parent=None):
        super().__init__(parent)
        self.item = item
        self.engine = engine
        self.item.setdefault("filters", [])
        self.setWindowTitle(tr("Filters for “{name}”", name=item["name"]))
        self.resize(760, 460)
        layout = QtWidgets.QHBoxLayout(self)

        left = QtWidgets.QVBoxLayout()
        self.list = QtWidgets.QListWidget()
        self.list.setFixedWidth(230)
        self.list.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(QtCore.Qt.DropAction.MoveAction)
        self.list.model().rowsMoved.connect(self._dragged)
        self.list.currentRowChanged.connect(self._show)
        self.list.itemChanged.connect(self._toggled)
        left.addWidget(self.list, 1)
        buttons = QtWidgets.QHBoxLayout()
        add = tool("plus", tr("Add filter"))
        add.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(add)
        for kind in filters.KINDS:
            action = menu.addAction(filters.label(kind), lambda k=kind: self._add(k))
            if not filters.available(kind):
                action.setEnabled(False)
                action.setText(tr("{name} (unavailable)", name=filters.label(kind)))
        add.setMenu(menu)
        buttons.addWidget(add)
        buttons.addWidget(tool("minus", tr("Remove filter"), self._remove))
        buttons.addWidget(tool("up", tr("Move up"), lambda: self._move(-1)))
        buttons.addWidget(tool("down", tr("Move down"), lambda: self._move(1)))
        buttons.addStretch()
        left.addLayout(buttons)
        layout.addLayout(left)

        right = QtWidgets.QVBoxLayout()
        self.form_holder = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.form_holder)
        self.form.setSpacing(12)
        right.addWidget(self.form_holder, 1)
        close = QtWidgets.QPushButton(tr("Close"))
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        row = QtWidgets.QHBoxLayout()
        row.addStretch()
        row.addWidget(close)
        right.addLayout(row)
        layout.addLayout(right, 1)
        self.refresh()

    def _filters(self):
        return self.item["filters"]

    def refresh(self, select=None):
        """Rebuilds the filter list and selects the given filter, or the first one.
        Filters that aren't available on this system get an info icon.
        """
        self.list.blockSignals(True)
        self.list.clear()
        for flt in self._filters():
            entry = QtWidgets.QListWidgetItem(filters.label(flt["type"]))
            entry.setData(ID_ROLE, flt["id"])
            entry.setFlags(entry.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            entry.setCheckState(QtCore.Qt.CheckState.Checked if flt.get("enabled", True)
                                else QtCore.Qt.CheckState.Unchecked)
            if not filters.available(flt["type"]):
                entry.setToolTip(tr("This filter is not available on this system."))
                entry.setIcon(icon("info"))
            self.list.addItem(entry)
        self.list.blockSignals(False)
        index = 0
        if select is not None:
            index = next((i for i, f in enumerate(self._filters()) if f["id"] == select), 0)
        self.list.setCurrentRow(index if self._filters() else -1)
        self._show(self.list.currentRow())

    def _current(self):
        """The selected filter, or None."""
        row = self.list.currentRow()
        return self._filters()[row] if 0 <= row < len(self._filters()) else None

    def _structural(self, select=None):
        """Rebuilds the source after filters were added, removed, reordered or switched,
        because that changes the elements in its bin.
        """
        self.engine.rebuild_source(self.item)
        self.refresh(select)
        self.changed.emit()

    def _add(self, kind):
        flt = filters.new_filter(kind, config.new_id())
        self._filters().append(flt)
        self._structural(flt["id"])

    def _remove(self):
        flt = self._current()
        if flt is not None:
            self._filters().remove(flt)
            self._structural()

    def _dragged(self, *_args):
        """Applies the new order after a drag, once Qt has finished moving the row."""
        QtCore.QTimer.singleShot(0, self._apply_drag_order)

    def _apply_drag_order(self):
        """Takes over the order from the list. If the list got out of sync, it's rebuilt instead."""
        order = [self.list.item(row).data(ID_ROLE) for row in range(self.list.count())]
        by_id = {flt["id"]: flt for flt in self._filters()}
        if sorted(order) != sorted(by_id):
            self.refresh()
            return
        current = self.list.currentItem()
        selected = current.data(ID_ROLE) if current is not None else None
        if order == [flt["id"] for flt in self._filters()]:
            return
        self._filters()[:] = [by_id[fid] for fid in order]
        self._structural(selected)

    def _move(self, delta):
        """Moves the selected filter up (-1) or down (+1)."""
        flt = self._current()
        if flt is None:
            return
        items = self._filters()
        index = items.index(flt)
        target = max(0, min(len(items) - 1, index + delta))
        if target != index:
            items.insert(target, items.pop(index))
            self._structural(flt["id"])

    def _toggled(self, entry):
        """Switches the filter on or off from its checkbox."""
        flt = next((f for f in self._filters() if f["id"] == entry.data(ID_ROLE)), None)
        if flt is not None:
            flt["enabled"] = entry.checkState() == QtCore.Qt.CheckState.Checked
            self._structural(flt["id"])

    def _clear_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)

    def _set(self, flt, key, value):
        """Saves a filter parameter and applies it to the running source."""
        flt.setdefault("params", {})[key] = value
        self.engine.update_filters(self.item)
        self.changed.emit()

    def _slider(self, flt, key, label, low, high, suffix=""):
        """Adds a slider row for a numeric filter parameter."""
        widget = Slider(low, high, filters.params(flt)[key], suffix)
        widget.valueChanged.connect(lambda v: self._set(flt, key, v))
        self.form.addRow(label, widget)

    def _show(self, _row):
        """Shows the settings of the selected filter."""
        self._clear_form()
        flt = self._current()
        if flt is None:
            hint = QtWidgets.QLabel(tr("No filters yet. Add one with +."))
            hint.setObjectName("sub")
            self.form.addRow(hint)
            return
        kind = flt["type"]
        values = filters.params(flt)
        if kind == "chroma_key":
            color = ColorButton(values["color"])
            color.clicked.connect(lambda: self._set(flt, "color", color.value))
            self.form.addRow(tr("Key color"), color)
            presets = QtWidgets.QHBoxLayout()
            for text, value in ((tr("Green"), "#ff00ff00"), (tr("Blue"), "#ff0000ff"), (tr("Magenta"), "#ffff00ff")):
                button = QtWidgets.QPushButton(text)
                button.clicked.connect(lambda _c=False, v=value: (self._set(flt, "color", v), self._show(0)))
                presets.addWidget(button)
            holder = QtWidgets.QWidget()
            presets.setContentsMargins(0, 0, 0, 0)
            holder.setLayout(presets)
            self.form.addRow("", holder)
            self._slider(flt, "similarity", tr("Similarity"), 1, 90)
            self._slider(flt, "smoothness", tr("Smoothness"), 0, 64)
        elif kind == "crop":
            for key, label in (("left", tr("Left")), ("top", tr("Top")), ("right", tr("Right")),
                               ("bottom", tr("Bottom"))):
                box = QtWidgets.QSpinBox()
                box.setRange(0, 8192)
                box.setSuffix(" px")
                box.setValue(int(values[key]))
                box.valueChanged.connect(lambda v, k=key: self._set(flt, k, v))
                self.form.addRow(label, box)
        elif kind == "color":
            self._slider(flt, "brightness", tr("Brightness"), -100, 100)
            self._slider(flt, "contrast", tr("Contrast"), 0, 200, " %")
            self._slider(flt, "saturation", tr("Saturation"), 0, 200, " %")
            self._slider(flt, "hue", tr("Hue"), -100, 100)
            self._slider(flt, "gamma", tr("Gamma"), 1, 400, " %")
            self._slider(flt, "opacity", tr("Opacity"), 0, 100, " %")
        elif kind == "mask":
            shape = QtWidgets.QComboBox()
            for key, label in (("rounded", tr("Rounded corners")), ("circle", tr("Circle")),
                               ("image", tr("Image (PNG transparency)"))):
                shape.addItem(label, key)
            shape.setCurrentIndex(max(0, shape.findData(values["shape"])))
            self.form.addRow(tr("Shape"), shape)
            self._slider(flt, "radius", tr("Corner radius"), 0, 500, " px")
            path = QtWidgets.QLineEdit(values["image"])
            browse = QtWidgets.QPushButton(tr("Browse …"))

            def pick():
                chosen, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Choose image"), path.text(),
                                                                  tr("PNG images (*.png)"))
                if chosen:
                    path.setText(chosen)
                    self._set(flt, "image", chosen)

            browse.clicked.connect(pick)
            path.editingFinished.connect(lambda: self._set(flt, "image", path.text().strip()))
            row = QtWidgets.QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(path, 1)
            row.addWidget(browse)
            holder = QtWidgets.QWidget()
            holder.setLayout(row)
            self.form.addRow(tr("Image"), holder)
            shape.currentIndexChanged.connect(lambda: self._set(flt, "shape", shape.currentData()))
        elif kind == "flip":
            direction = QtWidgets.QComboBox()
            for key, label in (("horizontal", tr("Mirror horizontally")), ("vertical", tr("Mirror vertically")),
                               ("rotate90", tr("Rotate 90°")), ("rotate180", tr("Rotate 180°")),
                               ("rotate270", tr("Rotate 270°"))):
                direction.addItem(label, key)
            direction.setCurrentIndex(max(0, direction.findData(values["direction"])))
            direction.currentIndexChanged.connect(lambda: self._set(flt, "direction", direction.currentData()))
            self.form.addRow(tr("Direction"), direction)
        if not filters.available(kind):
            hint = QtWidgets.QLabel(tr("This filter is not available on this system."))
            hint.setObjectName("sub")
            self.form.addRow(hint)
