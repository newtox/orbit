from PySide6 import QtCore, QtWidgets

from ..i18n import tr
from .icons import icon
from .style import COLORS
from .widgets import Fader, Meter, tool

FADER_MIN = -600
FADER_MAX = 60


def channel_title(channel):
    if channel.get("name"):
        return channel["name"]
    return tr("Desktop Audio") if channel["kind"] == "output" else tr("Mic/Aux")


def channel_device(channel):
    if channel.get("device"):
        return channel.get("device_label") or channel["device"]
    return tr("Default output") if channel["kind"] == "output" else tr("Default microphone")


class MixerStrip(QtWidgets.QFrame):
    gainChanged = QtCore.Signal(str, float)
    muteChanged = QtCore.Signal(str, bool)
    propertiesRequested = QtCore.Signal(str)
    removeRequested = QtCore.Signal(str)

    def __init__(self, channel):
        super().__init__()
        self.channel = channel
        self.setObjectName("strip")
        self.setProperty("kind", channel["kind"])
        self.setFixedWidth(124)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)

        head = QtWidgets.QHBoxLayout()
        self.kind_icon = QtWidgets.QLabel()
        head.addWidget(self.kind_icon)
        head.addStretch()
        self.menu_button = tool("gear", tr("Properties"))
        self.menu_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(self.menu_button)
        menu.addAction(tr("Properties …"), lambda: self.propertiesRequested.emit(channel["id"]))
        menu.addAction(tr("Remove"), lambda: self.removeRequested.emit(channel["id"]))
        self.menu_button.setMenu(menu)
        head.addWidget(self.menu_button)
        layout.addLayout(head)

        self.title = QtWidgets.QLabel()
        self.title.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.title.setStyleSheet("font-weight: 800;")
        layout.addWidget(self.title)
        self.sub = QtWidgets.QLabel()
        self.sub.setObjectName("sub")
        self.sub.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.sub)

        body = QtWidgets.QHBoxLayout()
        body.addStretch()
        self.meter = Meter()
        self.meter.setMinimumHeight(110)
        body.addWidget(self.meter)
        body.addSpacing(6)
        self.fader = Fader(FADER_MIN, FADER_MAX, round(float(channel.get("gain", 0.0)) * 10))
        self.fader.setMinimumHeight(110)
        body.addWidget(self.fader)
        body.addStretch()
        layout.addLayout(body, 1)

        self.gain_label = QtWidgets.QLabel()
        self.gain_label.setObjectName("gain")
        self.gain_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.gain_label)
        self.mute = QtWidgets.QPushButton(tr("MUTE"))
        self.mute.setObjectName("mute")
        self.mute.setCheckable(True)
        self.mute.setChecked(bool(channel.get("muted")))
        layout.addWidget(self.mute)

        self.fader.valueChanged.connect(self._on_fader)
        self.mute.toggled.connect(lambda on: self.muteChanged.emit(channel["id"], on))
        self.refresh()

    def refresh(self):
        self.title.setText(self._elide(channel_title(self.channel), self.title, 108))
        self.title.setToolTip(channel_title(self.channel))
        self.sub.setText(self._elide(channel_device(self.channel), self.sub, 108))
        self.sub.setToolTip(channel_device(self.channel))
        name = "speaker" if self.channel["kind"] == "output" else "mic"
        color = COLORS["accent2"] if self.channel["kind"] == "output" else COLORS["accent"]
        self.kind_icon.setPixmap(icon(name, color).pixmap(16, 16))
        self.menu_button.setIcon(icon("gear"))
        self._update_label(self.fader.value())

    def _elide(self, text, widget, width):
        return widget.fontMetrics().elidedText(text, QtCore.Qt.TextElideMode.ElideRight, width)

    def _update_label(self, value):
        gain = value / 10
        self.gain_label.setText("-inf dB" if gain <= -60 else f"{gain:+.1f} dB")

    def _on_fader(self, value):
        self._update_label(value)
        self.gainChanged.emit(self.channel["id"], value / 10)


class MixerPanel(QtWidgets.QWidget):
    addRequested = QtCore.Signal(str)

    def __init__(self):
        super().__init__()
        outer = QtWidgets.QHBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.container = QtWidgets.QWidget()
        self.row = QtWidgets.QHBoxLayout(self.container)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(8)
        self.row.addStretch()
        self.scroll.setWidget(self.container)
        outer.addWidget(self.scroll, 1)
        side = QtWidgets.QVBoxLayout()
        self.add_button = tool("plus", tr("Add audio device"), object_name="add")
        self.add_button.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QtWidgets.QMenu(self.add_button)
        menu.addAction(icon("speaker"), tr("Audio output capture"), lambda: self.addRequested.emit("output"))
        menu.addAction(icon("mic"), tr("Audio input capture"), lambda: self.addRequested.emit("input"))
        self.add_button.setMenu(menu)
        side.addWidget(self.add_button)
        side.addStretch()
        outer.addLayout(side)
        self.strips = {}
        self.meter_timer = QtCore.QTimer(self)
        self.meter_timer.setInterval(33)
        self.meter_timer.timeout.connect(self._tick)
        self.meter_timer.start()

    def set_channels(self, channels):
        for strip in self.strips.values():
            strip.setParent(None)
            strip.deleteLater()
        self.strips = {}
        for channel in channels:
            strip = MixerStrip(channel)
            self.row.insertWidget(self.row.count() - 1, strip)
            self.strips[channel["id"]] = strip
        return self.strips

    def push(self, cid, peaks):
        strip = self.strips.get(cid)
        if strip is not None:
            strip.meter.push(peaks)

    def _tick(self):
        for strip in self.strips.values():
            strip.meter.tick()

    def restyle(self):
        for strip in self.strips.values():
            strip.refresh()
        self.add_button.setIcon(icon("plus"))
