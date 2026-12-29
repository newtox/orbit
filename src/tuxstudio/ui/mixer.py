from PySide6 import QtCore, QtGui, QtWidgets

from ..i18n import tr
from .icons import icon
from .style import COLORS
from .widgets import EditableLabel, Fader, Meter, tool

FADER_MIN = -600
FADER_MAX = 60
MIME = "application/x-tuxstudio-channel"
PALETTE = ["#8b6cff", "#22c3ff", "#2fd08a", "#ffc94a", "#ff8a3d", "#ef4b5c", "#ff5fc8", "#9c9db0"]


def palette_label(color):
    """The name of a palette color for the color menu."""
    return {
        "#8b6cff": tr("Violet"),
        "#22c3ff": tr("Cyan"),
        "#2fd08a": tr("Green"),
        "#ffc94a": tr("Yellow"),
        "#ff8a3d": tr("Orange"),
        "#ef4b5c": tr("Red"),
        "#ff5fc8": tr("Pink"),
        "#9c9db0": tr("Grey"),
    }.get(color, color)


def channel_title(channel):
    """The channel's name, or Desktop Audio / Mic/Aux if it has none."""
    if channel.get("name"):
        return channel["name"]
    return tr("Desktop Audio") if channel["kind"] == "output" else tr("Mic/Aux")


def channel_device(channel):
    """The device the channel records from, or its default."""
    if channel.get("device"):
        return channel.get("device_label") or channel["device"]
    return tr("Default output") if channel["kind"] == "output" else tr("Default microphone")


def channel_color(channel):
    """The channel's color, or the default color for outputs or inputs."""
    color = channel.get("color") or ""
    if QtGui.QColor(color).isValid() and color:
        return color
    return COLORS["accent2"] if channel["kind"] == "output" else COLORS["accent"]


def swatch(color):
    """A small rounded color square for the color menu."""
    pixmap = QtGui.QPixmap(16, 16)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(QtGui.QColor(color))
    painter.drawRoundedRect(QtCore.QRectF(1, 1, 14, 14), 4, 4)
    painter.end()
    return QtGui.QIcon(pixmap)


class MixerStrip(QtWidgets.QFrame):
    gainChanged = QtCore.Signal(str, float)
    muteChanged = QtCore.Signal(str, bool)
    propertiesRequested = QtCore.Signal(str)
    removeRequested = QtCore.Signal(str)
    renamed = QtCore.Signal(str, str)
    colorChanged = QtCore.Signal(str, str)
    moveRequested = QtCore.Signal(str, int)

    def __init__(self, channel, horizontal=False, position=(0, 1)):
        super().__init__()
        self.channel = channel
        self.horizontal = horizontal
        self.position = position
        self.press = None
        self.setObjectName("strip")
        self.setProperty("kind", channel["kind"])
        self.kind_icon = QtWidgets.QLabel()
        self.menu_button = tool("gear", tr("Properties"))
        self.menu_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.title = EditableLabel(channel_title(channel))
        self.title.setStyleSheet("font-weight: 800;")
        self.title.setToolTip(tr("Click to rename"))
        self.title.setCursor(QtCore.Qt.CursorShape.IBeamCursor)
        self.title.edited.connect(lambda text: self.renamed.emit(channel["id"], text))
        self.menu_button.setMenu(self._menu(self.menu_button))
        self.sub = QtWidgets.QLabel()
        self.sub.setObjectName("sub")
        self.meter = Meter(horizontal)
        self.fader = Fader(FADER_MIN, FADER_MAX, round(float(channel.get("gain", 0.0)) * 10), horizontal=horizontal)
        self.gain_label = QtWidgets.QLabel()
        self.gain_label.setObjectName("gain")
        self.mute = QtWidgets.QPushButton(tr("MUTE"))
        self.mute.setObjectName("mute")
        self.mute.setCheckable(True)
        self.mute.setChecked(bool(channel.get("muted")))
        if horizontal:
            self._build_horizontal()
        else:
            self._build_vertical()
        self.fader.valueChanged.connect(self._on_fader)
        self.mute.toggled.connect(lambda on: self.muteChanged.emit(channel["id"], on))
        self.refresh()

    def _build_vertical(self):
        self.setFixedWidth(124)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)
        head = QtWidgets.QHBoxLayout()
        head.addWidget(self.kind_icon)
        head.addStretch()
        head.addWidget(self.menu_button)
        layout.addLayout(head)
        for label in (self.title, self.sub):
            label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(label)
        body = QtWidgets.QHBoxLayout()
        body.addStretch()
        self.meter.setMinimumHeight(110)
        body.addWidget(self.meter)
        body.addSpacing(6)
        self.fader.setMinimumHeight(110)
        body.addWidget(self.fader)
        body.addStretch()
        layout.addLayout(body, 1)
        self.gain_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.gain_label)
        layout.addWidget(self.mute)

    def _build_horizontal(self):
        self.setMinimumHeight(64)
        self.setMinimumWidth(500)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 8, 6)
        layout.setSpacing(10)
        layout.addWidget(self.kind_icon)
        names = QtWidgets.QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(self.title)
        names.addWidget(self.sub)
        holder = QtWidgets.QWidget()
        holder.setLayout(names)
        holder.setMinimumWidth(120)
        holder.setMaximumWidth(170)
        layout.addWidget(holder, 1)
        bars = QtWidgets.QVBoxLayout()
        bars.setSpacing(4)
        bars.addWidget(self.meter)
        bars.addWidget(self.fader)
        self.meter.setMinimumWidth(100)
        self.fader.setMinimumWidth(100)
        layout.addLayout(bars, 3)
        self.gain_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
        self.gain_label.setFixedWidth(66)
        layout.addWidget(self.gain_label)
        self.mute.setFixedWidth(76)
        layout.addWidget(self.mute)
        layout.addWidget(self.menu_button)

    def _menu(self, parent):
        """The strip's menu: rename, color, move, properties and remove."""
        menu = QtWidgets.QMenu(parent)
        cid = self.channel["id"]
        menu.addAction(tr("Rename …"), self.title.start_edit)
        colors = menu.addMenu(tr("Color"))
        for color in PALETTE:
            colors.addAction(swatch(color), palette_label(color), lambda c=color: self.colorChanged.emit(cid, c))
        colors.addSeparator()
        colors.addAction(tr("Custom color …"), self._pick_color)
        colors.addAction(tr("Default color"), lambda: self.colorChanged.emit(cid, ""))
        menu.addSeparator()
        index, count = self.position
        before = menu.addAction(tr("Move up") if self.horizontal else tr("Move left"),
                                lambda: self.moveRequested.emit(cid, -1))
        after = menu.addAction(tr("Move down") if self.horizontal else tr("Move right"),
                               lambda: self.moveRequested.emit(cid, 1))
        before.setEnabled(index > 0)
        after.setEnabled(index < count - 1)
        menu.addSeparator()
        menu.addAction(tr("Properties …"), lambda: self.propertiesRequested.emit(cid))
        menu.addAction(tr("Remove"), lambda: self.removeRequested.emit(cid))
        return menu

    def _pick_color(self):
        color = QtWidgets.QColorDialog.getColor(QtGui.QColor(channel_color(self.channel)), self,
                                                tr("Choose color"))
        if color.isValid():
            self.colorChanged.emit(self.channel["id"], color.name())

    def mousePressEvent(self, event):
        """Remembers where the left button was pressed, to start dragging the strip."""
        self.press = event.position().toPoint() if event.button() == QtCore.Qt.MouseButton.LeftButton else None
        event.accept()

    def mouseMoveEvent(self, event):
        """Starts dragging the strip to reorder it, once the mouse moved far enough.
        Cancels a pending rename of the title.
        """
        if self.press is None or not event.buttons() & QtCore.Qt.MouseButton.LeftButton:
            return
        if (event.position().toPoint() - self.press).manhattanLength() < QtWidgets.QApplication.startDragDistance():
            return
        self.press = None
        self.title.timer.stop()
        mime = QtCore.QMimeData()
        mime.setData(MIME, self.channel["id"].encode())
        drag = QtGui.QDrag(self)
        drag.setMimeData(mime)
        pixmap = self.grab()
        drag.setPixmap(pixmap)
        drag.setHotSpot(event.position().toPoint())
        self.setEnabled(False)
        drag.exec(QtCore.Qt.DropAction.MoveAction)
        self.setEnabled(True)

    def mouseReleaseEvent(self, event):
        self.press = None
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event):
        self._menu(self).exec(event.globalPos())

    def refresh(self):
        """Updates title, device, color and fader label, e.g. after a rename or theme change.
        Long texts are shortened with …
        """
        width = 160 if self.horizontal else 108
        title = channel_title(self.channel)
        self.title.value = title
        self.title.setText(self._elide(title, self.title, width))
        self.sub.setText(self._elide(channel_device(self.channel), self.sub, width))
        self.sub.setToolTip(channel_device(self.channel))
        color = channel_color(self.channel)
        name = "speaker" if self.channel["kind"] == "output" else "mic"
        self.kind_icon.setPixmap(icon(name, color).pixmap(16, 16))
        if self.horizontal:
            self.setStyleSheet(f"QFrame#strip {{ border-top: 1px solid {COLORS['border']}; "
                               f"border-left: 3px solid {color}; }}")
        else:
            self.setStyleSheet(f"QFrame#strip {{ border-top: 3px solid {color}; }}")
        self.menu_button.setIcon(icon("gear"))
        self._update_label(self.fader.value())

    def _elide(self, text, widget, width):
        return widget.fontMetrics().elidedText(text, QtCore.Qt.TextElideMode.ElideRight, width)

    def _update_label(self, value):
        """Shows the fader value in dB, or -inf at the bottom."""
        gain = value / 10
        self.gain_label.setText("-inf dB" if gain <= -60 else f"{gain:+.1f} dB")

    def _on_fader(self, value):
        self._update_label(value)
        self.gainChanged.emit(self.channel["id"], value / 10)

    def refresh_state(self):
        """Updates fader and mute from the config without reporting a change, e.g. after tuxstudio ctl changed them."""
        blockers = [QtCore.QSignalBlocker(self.fader), QtCore.QSignalBlocker(self.mute)]
        self.fader.setValue(round(float(self.channel.get("gain", 0.0)) * 10))
        self.mute.setChecked(bool(self.channel.get("muted")))
        self._update_label(self.fader.value())
        del blockers


class MixerArea(QtWidgets.QWidget):
    clicked = QtCore.Signal(QtCore.QPoint)
    dropped = QtCore.Signal(str, int)

    def __init__(self, horizontal):
        super().__init__()
        self.horizontal = horizontal
        self.strips = []
        self.setAcceptDrops(True)
        self.line = QtWidgets.QFrame(self)
        self.line.setObjectName("dropLine")
        self.line.setStyleSheet(f"background: {COLORS['accent']}; border-radius: 2px;")
        self.line.hide()

    def _index(self, position):
        """The position a dropped strip would go to, from the mouse position."""
        index = 0
        for strip in self.strips:
            centre = strip.geometry().center()
            if (position.y() > centre.y()) if self.horizontal else (position.x() > centre.x()):
                index += 1
        return index

    def _show_line(self, index):
        """Shows a line where the dragged strip would be dropped."""
        if not self.strips:
            return
        gap = 4
        if index < len(self.strips):
            edge = self.strips[index].geometry()
            start = (edge.top() if self.horizontal else edge.left()) - gap
        else:
            edge = self.strips[-1].geometry()
            start = (edge.bottom() if self.horizontal else edge.right()) + gap
        first = self.strips[0].geometry()
        if self.horizontal:
            self.line.setGeometry(first.left(), start - 1, first.width(), 3)
        else:
            self.line.setGeometry(start - 1, first.top(), 3, first.height())
        self.line.show()
        self.line.raise_()

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat(MIME):
            self._show_line(self._index(event.position().toPoint()))
            event.acceptProposedAction()

    def dragLeaveEvent(self, event):
        self.line.hide()

    def dropEvent(self, event):
        """Reports where the strip was dropped. Delayed, so the drag has fully ended before the mixer is rebuilt."""
        self.line.hide()
        if not event.mimeData().hasFormat(MIME):
            return
        cid = bytes(event.mimeData().data(MIME)).decode()
        event.acceptProposedAction()
        index = self._index(event.position().toPoint())
        QtCore.QTimer.singleShot(0, lambda: self.dropped.emit(cid, index))

    def mousePressEvent(self, event):
        """Right-click on empty space opens the mixer menu."""
        if event.button() == QtCore.Qt.MouseButton.RightButton:
            self.clicked.emit(event.globalPosition().toPoint())
            event.accept()
            return
        super().mousePressEvent(event)


class MixerPanel(QtWidgets.QWidget):
    addRequested = QtCore.Signal(str)
    reorderRequested = QtCore.Signal(str, int)
    layoutChanged = QtCore.Signal(bool)

    def __init__(self, horizontal=False):
        super().__init__()
        self.horizontal = horizontal
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        outer.addWidget(self.scroll, 1)
        self.strips = {}
        self.container = None
        self.hint = None
        self.meter_timer = QtCore.QTimer(self)
        self.meter_timer.setInterval(33)
        self.meter_timer.timeout.connect(self._tick)
        self.meter_timer.start()

    def _new_container(self):
        """Replaces the strip container with an empty one. Returns its layout."""
        old = self.scroll.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
        container = MixerArea(self.horizontal)
        container.clicked.connect(self.show_add_menu)
        container.dropped.connect(self._dropped)
        layout = QtWidgets.QVBoxLayout(container) if self.horizontal else QtWidgets.QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.scroll.setWidget(container)
        self.container = container
        self.row = layout
        return layout

    def show_add_menu(self, position):
        """The mixer menu, to switch between vertical and horizontal strips."""
        menu = QtWidgets.QMenu(self)
        layout = menu.addAction(tr("Horizontal layout"))
        layout.setCheckable(True)
        layout.setChecked(self.horizontal)
        layout.toggled.connect(self.layoutChanged.emit)
        menu.exec(position)

    def set_channels(self, channels, horizontal=None):
        """Rebuilds the strips for the channels, or shows a hint if there are none.
        Returns the strips by channel ID.
        """
        if horizontal is not None:
            self.horizontal = horizontal
        self.strips = {}
        layout = self._new_container()
        for index, channel in enumerate(channels):
            strip = MixerStrip(channel, self.horizontal, (index, len(channels)))
            layout.addWidget(strip)
            self.strips[channel["id"]] = strip
            self.container.strips.append(strip)
        if not channels:
            self.hint = QtWidgets.QLabel(tr("Add audio under Sources → + → Audio output or Audio input capture"))
            self.hint.setWordWrap(True)
            self.hint.setObjectName("sub")
            self.hint.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            layout.addWidget(self.hint)
        layout.addStretch()
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        sample = next(iter(self.strips.values()), None)
        if self.horizontal:
            height = sample.sizeHint().height() if sample is not None else 40
        else:
            height = sample.minimumSizeHint().height() if sample is not None else 40
        self.scroll.setMinimumHeight(height + 4)
        return self.strips

    def minimum_width(self):
        """The width the mixer dock needs: up to four vertical strips, or a fixed width horizontally."""
        if self.horizontal:
            return 540
        shown = min(max(1, len(self.strips)), 4)
        return shown * 124 + (shown - 1) * 8 + 34

    def _dropped(self, cid, index):
        """Requests the new position of a dragged strip, corrected for the strip leaving its old place."""
        order = list(self.strips)
        if cid not in order:
            return
        old = order.index(cid)
        if index > old:
            index -= 1
        if index != old:
            self.reorderRequested.emit(cid, index)

    def push(self, cid, peaks):
        """Passes level peaks to the channel's meter."""
        strip = self.strips.get(cid)
        if strip is not None:
            strip.meter.push(peaks)

    def _tick(self):
        """Redraws all meters, about 30 times a second."""
        for strip in self.strips.values():
            strip.meter.tick()

    def restyle(self):
        """Redraws the strips in the current theme's colors."""
        for strip in self.strips.values():
            strip.refresh()
