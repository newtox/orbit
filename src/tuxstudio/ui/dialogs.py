import copy

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFontComboBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import app_audio, audio, encoders, v4l2
from ..gst import device_path, list_devices
from ..i18n import tr
from ..sources import TEXT_PADDING, type_label
from .camera_dialog import CameraDialog
from .shortcuts_page import ShortcutsPage


class ColorButton(QPushButton):
    def __init__(self, value, parent=None):
        super().__init__(parent)
        self.value = value
        self.clicked.connect(self._pick)
        self._paint()

    def _paint(self):
        """Shows the color as the button's background, with readable text on top."""
        color = QColor(self.value)
        self.setText(color.name(QColor.NameFormat.HexArgb))
        text = "#000" if color.lightness() > 128 else "#fff"
        self.setStyleSheet(f"background:{color.name()};color:{text};border-radius:9px;padding:6px 12px;")

    def _pick(self):
        """Lets the user pick a color, with transparency."""
        color = QColorDialog.getColor(QColor(self.value), self, tr("Choose color"),
                                      QColorDialog.ColorDialogOption.ShowAlphaChannel)
        if color.isValid():
            self.value = color.name(QColor.NameFormat.HexArgb)
            self._paint()


def measure_text(settings):
    """The size a text source needs for its text in the chosen font, including padding,
    rounded to even numbers.

    Returns:
        The width and height in pixels.
    """
    font = QFont(settings.get("family", "Sans"))
    font.setPixelSize(int(settings.get("size", 48)))
    font.setBold(bool(settings.get("bold")))
    font.setItalic(bool(settings.get("italic")))
    rect = QFontMetrics(font).boundingRect(
        QRect(0, 0, 100000, 100000), int(Qt.AlignmentFlag.AlignLeft), settings.get("text", "") or " "
    )
    margin = 2 * TEXT_PADDING + max(8, int(settings.get("size", 48)) // 6)
    width = (rect.width() + margin + 1) // 2 * 2
    height = (rect.height() + margin + 1) // 2 * 2
    return max(16, width), max(16, height)


def _row(*widgets):
    """Puts the widgets next to each other in one form row."""
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        layout.addWidget(widget)
    return holder


def _buttons(dialog, layout):
    """Adds OK and Cancel to the dialog and gives it a fixed size."""
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("OK"))
    buttons.button(QDialogButtonBox.StandardButton.Ok).setObjectName("primary")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Cancel"))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    layout.addStrut(dialog.minimumWidth())
    layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)
    dialog.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, False)


def _without_controls(settings):
    """The settings without the camera controls, which are applied live and don't need a rebuild."""
    return {key: value for key, value in settings.items() if key != "controls"}


def _spin(low, high, value, suffix=""):
    """A spin box with range, value and an optional unit."""
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(int(value))
    if suffix:
        box.setSuffix(suffix)
    return box


class SourceDialog(QDialog):
    def __init__(self, item, canvas, parent=None):
        super().__init__(parent)
        self.item = item
        self.canvas = canvas
        self.settings = item["settings"]
        self.setWindowTitle(tr("Properties for “{name}”", name=type_label(item["type"])))
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)
        layout.addLayout(form)
        self.name = QLineEdit(item["name"])
        form.addRow(tr("Name"), self.name)
        builder = getattr(self, f"_build_{item['type']}", None)
        if builder:
            builder(form)
        _buttons(self, layout)

    def _build_screen(self, form):
        """The options for screen and window capture: cursor, and whether to pick another source."""
        self.cursor = QCheckBox(tr("Capture mouse cursor"))
        self.cursor.setChecked(bool(self.settings.get("cursor", True)))
        form.addRow(self.cursor)
        self.reselect = QCheckBox(tr("Choose a different source (shows the sharing dialog again)"))
        form.addRow(self.reselect)
        saved = bool(self.settings.get("restore_token"))
        info = QLabel(tr("Permission saved – no prompt on start.") if saved else tr("No saved permission yet."))
        info.setObjectName("sub")
        form.addRow(info)

    _build_window = _build_screen

    def _build_browser(self, form):
        self.url = QLineEdit(self.settings.get("url", ""))
        self.url.setPlaceholderText("https://streamelements.com/overlay/…")
        browse = QPushButton(tr("Local file …"))
        browse.clicked.connect(self._browse_html)
        form.addRow(tr("URL"), _row(self.url, browse))
        self.width_box = _spin(16, 8192, self.settings.get("width", self.canvas[0]), " px")
        self.height_box = _spin(16, 8192, self.settings.get("height", self.canvas[1]), " px")
        form.addRow(tr("Width"), self.width_box)
        form.addRow(tr("Height"), self.height_box)
        self.fps = _spin(1, 60, self.settings.get("fps", 30))
        form.addRow(tr("FPS"), self.fps)
        self.css = QPlainTextEdit(self.settings.get("css", ""))
        self.css.setPlaceholderText(tr("Custom CSS"))
        self.css.setFixedHeight(80)
        form.addRow(tr("CSS"), self.css)
        self.muted = QCheckBox(tr("Mute browser audio"))
        self.muted.setChecked(bool(self.settings.get("muted")))
        form.addRow(self.muted)
        hint = QLabel(tr("Browser audio plays on your default output and is captured by Desktop Audio."))
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        form.addRow(hint)

    def _browse_html(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose file"), "", tr("Web pages (*.html *.htm)"))
        if path:
            self.url.setText(path)

    def _build_webcam(self, form):
        """The options for a camera: device, camera controls, resolution and frame rate.
        A saved camera that isn't connected stays in the list, marked as unavailable.
        """
        self.device = QComboBox()
        self.device.addItem(tr("Default"), ("", ""))
        for device in list_devices("Video/Source"):
            self.device.addItem(device.get_display_name(), (device.get_display_name(), device_path(device)))
        name = self.settings.get("device", "")
        index = self.device.findText(name)
        if index < 0 and name:
            self.device.addItem(tr("{name} (unavailable)", name=name), (name, self.settings.get("path", "")))
            index = self.device.count() - 1
        if index >= 0:
            self.device.setCurrentIndex(index)
        form.addRow(tr("Device"), self.device)
        self.controls = dict(self.settings.get("controls") or {})
        self.saved_controls = dict(self.controls)
        self.control_defaults = {}
        self.camera_path = ""
        self.device.currentIndexChanged.connect(self._device_changed)
        camera = QPushButton(tr("Camera settings …"))
        camera.clicked.connect(self._camera_settings)
        form.addRow("", camera)
        self.resolution = QComboBox()
        self.resolution.setEditable(True)
        self.resolution.addItems(["Auto", "640x480", "1280x720", "1920x1080", "2560x1440", "3840x2160"])
        self.resolution.setCurrentText(str(self.settings.get("resolution", "Auto")))
        form.addRow(tr("Resolution"), self.resolution)
        self.fps = QComboBox()
        self.fps.setEditable(True)
        self.fps.addItems(["Auto", "15", "24", "30", "60"])
        self.fps.setCurrentText(str(self.settings.get("fps", "Auto")))
        form.addRow(tr("FPS"), self.fps)

    def _device_path(self):
        """The device file of the selected camera, or an empty string for the default."""
        return str(self.device.currentData()[1] or "").removeprefix("v4l2:")

    def _device_changed(self, _index):
        """The camera controls belong to one camera, so they're reset when another is picked."""
        self.controls = {}

    def _camera_settings(self):
        """Opens the camera controls of the selected camera. Their changes apply at once."""
        path = self._device_path()
        if not v4l2.is_device(path):
            QMessageBox.information(self, tr("Camera settings"), tr("Choose a specific device first."))
            return
        self.camera_path = path
        try:
            dialog = CameraDialog(path, self.controls, self)
        except OSError as exc:
            QMessageBox.warning(self, tr("Camera settings"),
                                tr("The camera settings could not be opened: {error}", error=exc.strerror or exc))
            return
        for cid, value in dialog.defaults.items():
            self.control_defaults.setdefault(cid, value)
        if dialog.exec():
            self.controls = dialog.values

    def reject(self):
        """Cancelling puts camera controls that were changed back to their saved values."""
        if self.item["type"] == "webcam" and self.controls != self.saved_controls:
            restore = {cid: self.saved_controls.get(cid, default) for cid, default in self.control_defaults.items()}
            v4l2.apply(self.camera_path, restore)
        super().reject()

    def _build_image(self, form):
        self.path = QLineEdit(self.settings.get("path", ""))
        browse = QPushButton(tr("Browse …"))
        browse.clicked.connect(self._browse_image)
        form.addRow(tr("File"), _row(self.path, browse))

    def _browse_image(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose image"), self.path.text(),
                                              tr("Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)"))
        if path:
            self.path.setText(path)

    def _build_color(self, form):
        self.color = ColorButton(self.settings.get("color", "#ff2a2a35"))
        form.addRow(tr("Color"), self.color)
        self.width_box = _spin(2, 16384, self.settings.get("width", self.canvas[0]), " px")
        self.height_box = _spin(2, 16384, self.settings.get("height", self.canvas[1]), " px")
        form.addRow(tr("Width"), self.width_box)
        form.addRow(tr("Height"), self.height_box)

    def _build_text(self, form):
        self.text = QPlainTextEdit(self.settings.get("text", ""))
        self.text.setFixedHeight(90)
        form.addRow(tr("Text"), self.text)
        self.family = QFontComboBox()
        self.family.setCurrentFont(QFont(self.settings.get("family", "Sans")))
        form.addRow(tr("Font"), self.family)
        self.size = _spin(6, 600, self.settings.get("size", 72), " px")
        form.addRow(tr("Size"), self.size)
        self.bold = QCheckBox(tr("Bold"))
        self.bold.setChecked(bool(self.settings.get("bold")))
        self.italic = QCheckBox(tr("Italic"))
        self.italic.setChecked(bool(self.settings.get("italic")))
        self.outline = QCheckBox(tr("Outline"))
        self.outline.setChecked(bool(self.settings.get("outline", True)))
        form.addRow(tr("Style"), _row(self.bold, self.italic, self.outline))
        self.color = ColorButton(self.settings.get("color", "#ffffffff"))
        form.addRow(tr("Color"), self.color)

    def apply(self):
        """Writes the dialog's values to the source. Text sources are resized to fit their text.
        Returns whether the source has to be rebuilt.
        """
        self.item["name"] = self.name.text().strip() or self.item["name"]
        kind = self.item["type"]
        settings = self.settings
        before = copy.deepcopy(settings)
        if kind in ("screen", "window"):
            changed = self.reselect.isChecked() or settings.get("cursor", True) != self.cursor.isChecked()
            settings["cursor"] = self.cursor.isChecked()
            if self.reselect.isChecked():
                settings["restore_token"] = ""
            return changed
        if kind == "browser":
            settings["url"] = self.url.text().strip()
            settings["width"] = self.width_box.value()
            settings["height"] = self.height_box.value()
            settings["fps"] = self.fps.value()
            settings["css"] = self.css.toPlainText()
            settings["muted"] = self.muted.isChecked()
        elif kind == "webcam":
            name, path = self.device.currentData()
            settings["device"] = name
            settings["path"] = path
            settings["resolution"] = self.resolution.currentText().strip() or "Auto"
            settings["fps"] = self.fps.currentText().strip() or "Auto"
            settings["controls"] = self.controls
        elif kind == "image":
            settings["path"] = self.path.text().strip()
        elif kind == "color":
            settings["color"] = self.color.value
            settings["width"] = self.width_box.value()
            settings["height"] = self.height_box.value()
        elif kind == "text":
            settings["text"] = self.text.toPlainText()
            settings["family"] = self.family.currentFont().family()
            settings["size"] = self.size.value()
            settings["bold"] = self.bold.isChecked()
            settings["italic"] = self.italic.isChecked()
            settings["outline"] = self.outline.isChecked()
            settings["color"] = self.color.value
            settings["width"], settings["height"] = measure_text(settings)
        return _without_controls(settings) != _without_controls(before)


class AudioChannelDialog(QDialog):
    def __init__(self, channel, parent=None):
        super().__init__(parent)
        self.channel = channel
        output = channel["kind"] == "output"
        self.setWindowTitle(tr("Audio output capture") if output else tr("Audio input capture"))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(10)
        layout.addLayout(form)
        self.name = QLineEdit(channel.get("name", ""))
        self.name.setPlaceholderText(tr("Desktop Audio") if output else tr("Mic/Aux"))
        form.addRow(tr("Name"), self.name)
        self.device = QComboBox()
        self.device.addItem(tr("Default output") if output else tr("Default microphone"), "")
        for label, name in (audio.outputs() if output else audio.inputs()):
            self.device.addItem(label, name)
        current = channel.get("device", "")
        self.app_labels = {}
        if output and app_audio.available():
            apps = app_audio.list_apps()
            if apps or app_audio.is_app_device(current):
                self.device.insertSeparator(self.device.count())
            for key, label in apps:
                self.app_labels[app_audio.device_for(key)] = label
                self.device.addItem(tr("Application: {name}", name=label), app_audio.device_for(key))
        index = self.device.findData(current)
        if index < 0 and current:
            if app_audio.is_app_device(current):
                label = channel.get("device_label") or app_audio.key_of(current)
                self.app_labels[current] = label
                self.device.addItem(tr("Application: {name} (not running)", name=label), current)
            else:
                self.device.addItem(current, current)
            index = self.device.count() - 1
        self.device.setCurrentIndex(max(0, index))
        form.addRow(tr("Device"), self.device)
        hint = QLabel(tr("Records everything that plays on this output (speakers, headset, virtual sink), "
                         "or only one application. An application keeps playing on its own output as usual.")
                      if output else tr("Records this microphone or input device."))
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        form.addRow(hint)
        _buttons(self, layout)

    def apply(self):
        """Writes name and device to the channel, with a label for the device to show later.
        Returns whether the device changed, which needs a rebuild.
        """
        changed = self.device.currentData() != self.channel.get("device", "")
        self.channel["name"] = self.name.text().strip()
        self.channel["device"] = self.device.currentData() or ""
        data = self.device.currentData()
        if app_audio.is_app_device(data):
            self.channel["device_label"] = self.app_labels.get(data, app_audio.key_of(data))
        else:
            self.channel["device_label"] = self.device.currentText() if data else ""
        return changed


class SettingsDialog(QDialog):
    def __init__(self, cfg, window):
        super().__init__(window)
        self.cfg = cfg
        self.setWindowTitle(tr("Settings"))
        self.setMinimumWidth(540)
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        layout.addWidget(tabs)
        tabs.addTab(self._video_tab(), tr("Video"))
        tabs.addTab(self._record_tab(), tr("Recording"))
        tabs.addTab(self._stream_tab(), tr("Stream"))
        tabs.addTab(self._audio_tab(), tr("Audio"))
        tabs.addTab(ShortcutsPage(window), tr("Shortcuts"))
        _buttons(self, layout)

    GLOBAL_AUDIO = (("desktop", "output"), ("mic", "input"))

    def _audio_tab(self):
        """The tab for the global audio: desktop audio and microphone, each off, default or a device."""
        widget, form = self._form()
        self.global_audio = {}
        for cid, kind in self.GLOBAL_AUDIO:
            box = QComboBox()
            box.addItem(tr("Disabled"), None)
            box.addItem(tr("Default output") if kind == "output" else tr("Default microphone"), "")
            for label, name in (audio.outputs() if kind == "output" else audio.inputs()):
                box.addItem(label, name)
            channel = next((c for c in self.cfg["audio"] if c["id"] == cid), None)
            if channel is None:
                box.setCurrentIndex(0)
            else:
                index = box.findData(channel.get("device", ""))
                if index < 0:
                    box.addItem(channel.get("device_label") or channel["device"], channel["device"])
                    index = box.count() - 1
                box.setCurrentIndex(index)
            self.global_audio[cid] = (kind, box)
            form.addRow(tr("Desktop Audio") if kind == "output" else tr("Mic/Aux"), box)
        hint = QLabel(tr("Global audio is heard in every scene. Audio that belongs to a single scene, such as a "
                         "game or an application, is added as a source under Sources."))
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        form.addRow(hint)
        return widget

    def apply_audio(self):
        """Adds, removes or changes the global audio channels. Returns the IDs of the ones that changed."""
        changed = []
        for cid, (kind, box) in self.global_audio.items():
            device = box.currentData()
            channel = next((c for c in self.cfg["audio"] if c["id"] == cid), None)
            if device is None:
                if channel is not None:
                    self.cfg["audio"].remove(channel)
                    changed.append(cid)
                continue
            if channel is None:
                channel = {"id": cid, "kind": kind, "name": "", "device": device, "gain": 0.0, "muted": False}
                self.cfg["audio"].insert(0 if kind == "output" else len(self.cfg["audio"]), channel)
                changed.append(cid)
            elif channel.get("device", "") != device:
                channel["device"] = device
                changed.append(cid)
            channel["device_label"] = box.currentText() if device else ""
        return changed

    def _form(self):
        """A tab page with a form layout.

        Returns:
            The page and its form.
        """
        widget = QWidget()
        form = QFormLayout(widget)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)
        return widget, form

    def _encoder_box(self, current):
        """A list of the installed H.264 encoders with Automatic first, or a hint if there are none."""
        box = QComboBox()
        available = encoders.available_video()
        if not available:
            box.addItem(tr("No H.264 encoder found"), "auto")
            box.setEnabled(False)
            box.setToolTip(tr("GStreamer on this system has no H.264 encoder (x264, OpenH264, NVENC or VA-API). "
                              "Run the AppImage with --check to see what is missing."))
            return box
        box.addItem(tr("Automatic"), "auto")
        for name, label in available:
            box.addItem(label, name)
        box.setCurrentIndex(max(0, box.findData(current)))
        return box

    def _bitrate_box(self, value):
        box = _spin(500, 200000, value, " kbit/s")
        box.setSingleStep(500)
        return box

    def _video_tab(self):
        widget, form = self._form()
        video = self.cfg["video"]
        self.resolution = QComboBox()
        self.resolution.setEditable(True)
        self.resolution.addItems(["1280x720", "1600x900", "1920x1080", "2560x1440", "3840x2160"])
        self.resolution.setCurrentText(f"{video['width']}x{video['height']}")
        form.addRow(tr("Canvas resolution"), self.resolution)
        self.fps = QComboBox()
        self.fps.setEditable(True)
        self.fps.addItems(["24", "30", "60"])
        self.fps.setCurrentText(str(video["fps"]))
        form.addRow(tr("FPS"), self.fps)
        self.renderer = QComboBox()
        self.renderer.addItem(tr("GPU (OpenGL)"), "gpu")
        self.renderer.addItem(tr("CPU"), "cpu")
        self.renderer.setCurrentIndex(max(0, self.renderer.findData(video.get("renderer", "gpu"))))
        form.addRow(tr("Renderer"), self.renderer)
        hint = QLabel(tr("The GPU renderer mixes all sources on the graphics card and saves a lot of CPU time. "
                         "TuxStudio switches to the CPU automatically if OpenGL is not available."))
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        form.addRow(hint)
        self.browser_gpu = QCheckBox(tr("Use the graphics card for browser sources and docks"))
        self.browser_gpu.setChecked(bool(self.cfg.get("browser_gpu", True)))
        form.addRow("", self.browser_gpu)
        browser_hint = QLabel(tr("Turn this off when a game needs all of the graphics memory. Alerts and chats are "
                                 "then drawn by the CPU. Takes effect after a restart of TuxStudio."))
        browser_hint.setObjectName("sub")
        browser_hint.setWordWrap(True)
        form.addRow(browser_hint)
        return widget

    def _record_tab(self):
        widget, form = self._form()
        rec = self.cfg["recording"]
        self.rec_path = QLineEdit(rec["path"])
        browse = QPushButton("…")
        browse.clicked.connect(self._browse)
        form.addRow(tr("Folder"), _row(self.rec_path, browse))
        self.rec_format = QComboBox()
        self.rec_format.addItem(tr("MKV (crash-safe)"), "mkv")
        self.rec_format.addItem(tr("MP4 (fragmented)"), "mp4")
        self.rec_format.setCurrentIndex(max(0, self.rec_format.findData(rec["format"])))
        form.addRow(tr("Format"), self.rec_format)
        self.rec_encoder = self._encoder_box(rec["encoder"])
        form.addRow(tr("Encoder"), self.rec_encoder)
        self.rec_bitrate = self._bitrate_box(rec["bitrate"])
        form.addRow(tr("Bitrate"), self.rec_bitrate)
        return widget

    def _browse(self):
        path = QFileDialog.getExistingDirectory(self, tr("Recording folder"), self.rec_path.text())
        if path:
            self.rec_path.setText(path)

    def _stream_tab(self):
        widget, form = self._form()
        stream = self.cfg["stream"]
        self.service = QComboBox()
        self.service.addItem("Twitch", "rtmp://live.twitch.tv/app")
        self.service.addItem("YouTube", "rtmp://a.rtmp.youtube.com/live2")
        self.service.addItem(tr("Custom"), "")
        index = self.service.findData(stream["server"])
        self.service.setCurrentIndex(index if index >= 0 else self.service.count() - 1)
        self.service.currentIndexChanged.connect(self._service_changed)
        form.addRow(tr("Service"), self.service)
        self.server = QLineEdit(stream["server"])
        form.addRow(tr("Server"), self.server)
        self.key = QLineEdit(stream["key"])
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        show = QPushButton(tr("Show"))
        show.setCheckable(True)
        show.toggled.connect(lambda on: self.key.setEchoMode(
            QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password))
        form.addRow(tr("Stream key"), _row(self.key, show))
        self.stream_encoder = self._encoder_box(stream["encoder"])
        form.addRow(tr("Encoder"), self.stream_encoder)
        self.stream_bitrate = self._bitrate_box(stream["bitrate"])
        form.addRow(tr("Bitrate"), self.stream_bitrate)
        return widget

    def _service_changed(self):
        """Fills in the server of the chosen streaming service."""
        url = self.service.currentData()
        if url:
            self.server.setText(url)

    def apply(self):
        """Writes video, recording and stream settings to the config. Sizes are rounded to even numbers.
        Returns whether the pipeline has to restart for the new canvas size, frame rate or renderer.
        """
        restart = False
        video = self.cfg["video"]
        try:
            width, height = (int(v) for v in self.resolution.currentText().lower().split("x", 1))
            fps = int(self.fps.currentText())
        except ValueError:
            width, height, fps = video["width"], video["height"], video["fps"]
        width, height = max(2, width // 2 * 2), max(2, height // 2 * 2)
        fps = max(1, min(240, fps))
        renderer = self.renderer.currentData()
        if (width, height, fps, renderer) != (video["width"], video["height"], video["fps"],
                                              video.get("renderer", "gpu")):
            video.update(width=width, height=height, fps=fps, renderer=renderer)
            restart = True
        self.cfg["browser_gpu"] = self.browser_gpu.isChecked()
        rec = self.cfg["recording"]
        rec["path"] = self.rec_path.text().strip() or rec["path"]
        rec["format"] = self.rec_format.currentData()
        rec["encoder"] = self.rec_encoder.currentData()
        rec["bitrate"] = self.rec_bitrate.value()
        stream = self.cfg["stream"]
        stream["server"] = self.server.text().strip()
        stream["key"] = self.key.text().strip()
        stream["encoder"] = self.stream_encoder.currentData()
        stream["bitrate"] = self.stream_bitrate.value()
        return restart
