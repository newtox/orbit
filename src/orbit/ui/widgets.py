from PySide6 import QtCore, QtGui, QtWidgets

from .icons import icon
from .style import COLORS


class Fader(QtWidgets.QSlider):
    def __init__(self, low, high, value, reset=0):
        super().__init__(QtCore.Qt.Orientation.Vertical)
        self.reset = reset
        self.setRange(low, high)
        self.setValue(int(value))
        self.setPageStep(30)

    def mouseDoubleClickEvent(self, _event):
        self.setValue(self.reset)


class Meter(QtWidgets.QWidget):
    FLOOR, TOP = -60.0, 0.0

    def __init__(self):
        super().__init__()
        self.setFixedWidth(16)
        self.levels = [-90.0, -90.0]
        self.peaks = [-90.0, -90.0]

    def push(self, values):
        for i in range(2):
            db = values[min(i, len(values) - 1)] if values else -90.0
            self.peaks[i] = max(self.peaks[i], db)

    def tick(self):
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
        width = (rect.width() - 3) / 2
        gradient = QtGui.QLinearGradient(0, rect.height(), 0, 0)
        gradient.setColorAt(0.0, QtGui.QColor(COLORS["green"]))
        gradient.setColorAt(0.70, QtGui.QColor("#9ed34a"))
        gradient.setColorAt(0.85, QtGui.QColor(COLORS["amber"]))
        gradient.setColorAt(0.95, QtGui.QColor(COLORS["danger"]))
        painter.setBrush(QtGui.QBrush(gradient))
        for i, level in enumerate(self.levels):
            fraction = (min(max(level, self.FLOOR), self.TOP) - self.FLOOR) / span
            height = fraction * (rect.height() - 2)
            if height > 0.5:
                painter.drawRoundedRect(QtCore.QRectF(1 + i * (width + 1), rect.height() - 1 - height, width, height),
                                        2, 2)
        painter.end()


def tool(name, tip, slot=None, object_name="flat", checkable=False):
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
    frame = QtWidgets.QFrame()
    frame.setObjectName(object_name)
    layout = layout_class(frame)
    layout.setContentsMargins(*margins)
    layout.setSpacing(6)
    return frame, layout
