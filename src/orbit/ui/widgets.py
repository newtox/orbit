from PySide6 import QtCore, QtGui, QtWidgets

from .icons import icon
from .style import COLORS


class Fader(QtWidgets.QSlider):
    def __init__(self, low, high, value, reset=0, horizontal=False):
        super().__init__(QtCore.Qt.Orientation.Horizontal if horizontal else QtCore.Qt.Orientation.Vertical)
        self.reset = reset
        self.setRange(low, high)
        self.setValue(int(value))
        self.setPageStep(30)

    def mouseDoubleClickEvent(self, _event):
        """Double-clicking puts the fader back to its reset value, usually 0 dB."""
        self.setValue(self.reset)


class Meter(QtWidgets.QWidget):
    FLOOR, TOP = -60.0, 0.0

    def __init__(self, horizontal=False):
        super().__init__()
        self.horizontal = horizontal
        if horizontal:
            self.setFixedHeight(12)
        else:
            self.setFixedWidth(16)
        self.levels = [-90.0, -90.0]
        self.peaks = [-90.0, -90.0]

    def push(self, values):
        """Collects the peaks in dB from a level message until the next tick()."""
        for i in range(2):
            db = values[min(i, len(values) - 1)] if values else -90.0
            self.peaks[i] = max(self.peaks[i], db)

    def tick(self):
        """Shows the collected peaks. The meter jumps up at once and falls back slowly."""
        for i in range(2):
            target = self.peaks[i]
            self.levels[i] = target if target > self.levels[i] else max(target, self.levels[i] - 1.8)
            self.peaks[i] = -90.0
        self.update()

    def paintEvent(self, _event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        rect = QtCore.QRectF(self.rect())
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QColor(COLORS["meter"]))
        painter.drawRoundedRect(rect, 4, 4)
        span = self.TOP - self.FLOOR
        if self.horizontal:
            gradient = QtGui.QLinearGradient(0, 0, rect.width(), 0)
        else:
            gradient = QtGui.QLinearGradient(0, rect.height(), 0, 0)
        gradient.setColorAt(0.0, QtGui.QColor(COLORS["green"]))
        gradient.setColorAt(0.70, QtGui.QColor("#9ed34a"))
        gradient.setColorAt(0.85, QtGui.QColor(COLORS["amber"]))
        gradient.setColorAt(0.95, QtGui.QColor(COLORS["danger"]))
        painter.setBrush(QtGui.QBrush(gradient))
        for i, level in enumerate(self.levels):
            fraction = (min(max(level, self.FLOOR), self.TOP) - self.FLOOR) / span
            if self.horizontal:
                thickness = (rect.height() - 3) / 2
                length = fraction * (rect.width() - 2)
                bar = QtCore.QRectF(1, 1 + i * (thickness + 1), length, thickness)
            else:
                thickness = (rect.width() - 3) / 2
                length = fraction * (rect.height() - 2)
                bar = QtCore.QRectF(1 + i * (thickness + 1), rect.height() - 1 - length, thickness, length)
            if length > 0.5:
                painter.drawRoundedRect(bar, 2, 2)
        painter.end()


class EditableLabel(QtWidgets.QLabel):
    edited = QtCore.Signal(str)

    def __init__(self, text="", armed=None, parent=None):
        super().__init__(text, parent)
        self.value = text
        self.armed = armed or (lambda: True)
        self.editor = None
        self.timer = QtCore.QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(QtWidgets.QApplication.doubleClickInterval())
        self.timer.timeout.connect(self._maybe_edit)

    def mousePressEvent(self, event):
        """A single click starts editing after the double-click time, if armed() allows it.
        The click is passed on, so the row still gets selected.
        """
        if event.button() == QtCore.Qt.MouseButton.LeftButton and self.armed():
            self.timer.start()
        event.ignore()

    def mouseDoubleClickEvent(self, event):
        """A double click cancels the pending edit and is passed on, e.g. to open the properties."""
        self.timer.stop()
        event.ignore()

    def _maybe_edit(self):
        """Starts editing, unless the mouse is pressed or has left the label, e.g. because it's being dragged."""
        if QtWidgets.QApplication.mouseButtons() != QtCore.Qt.MouseButton.NoButton:
            return
        if not self.rect().contains(self.mapFromGlobal(QtGui.QCursor.pos())):
            return
        self.start_edit()

    def start_edit(self):
        """Puts a line edit over the label with the current text selected."""
        if self.editor is not None or self.parentWidget() is None:
            return
        editor = QtWidgets.QLineEdit(self.value, self.parentWidget())
        editor.setGeometry(self.geometry().adjusted(-2, -2, 2, 2))
        editor.setAlignment(self.alignment())
        editor.installEventFilter(self)
        editor.editingFinished.connect(lambda: self._finish(True))
        self.editor = editor
        editor.show()
        editor.setFocus()
        editor.selectAll()

    def eventFilter(self, watched, event):
        """Escape cancels editing."""
        if watched is self.editor and event.type() == QtCore.QEvent.Type.KeyPress \
                and event.key() == QtCore.Qt.Key.Key_Escape:
            self._finish(False)
            return True
        return super().eventFilter(watched, event)

    def _finish(self, commit):
        """Removes the line edit and reports the new text, if it was confirmed and changed."""
        editor, self.editor = self.editor, None
        if editor is None:
            return
        text = editor.text().strip()
        editor.hide()
        editor.deleteLater()
        if commit and text != self.value:
            self.edited.emit(text)


def tool(name, tip, slot=None, object_name="flat", checkable=False):
    """A small flat tool button with an icon and tooltip. The icon name is stored for redrawing it in another theme."""
    button = QtWidgets.QToolButton()
    button.setObjectName(object_name)
    button.setIcon(icon(name))
    button.setIconSize(QtCore.QSize(16, 16))
    button.setToolTip(tip)
    button.setCheckable(checkable)
    button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    button.setProperty("icon_name", name)
    if slot is not None:
        button.clicked.connect(slot)
    return button


def card(layout_class=QtWidgets.QVBoxLayout, object_name="card", margins=(8, 8, 8, 8)):
    """A frame styled as a card, with its layout.

    Returns:
        The frame and its layout.
    """
    frame = QtWidgets.QFrame()
    frame.setObjectName(object_name)
    layout = layout_class(frame)
    layout.setContentsMargins(*margins)
    layout.setSpacing(6)
    return frame, layout
