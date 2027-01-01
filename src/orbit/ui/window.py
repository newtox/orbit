import copy
import os
import shutil
import subprocess
import time
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from .. import __version__, browser, config, desktop_entry, updater
from ..accents import accent_names
from ..constants import APP_TITLE, REPO_URL
from ..engine import Engine
from ..gst import GLib, PipelineError
from ..i18n import available_languages, tr
from ..kde_shortcuts import KdeShortcuts, key_text
from ..kde_shortcuts import available as kde_shortcuts_available
from ..outputs import Output
from ..portal import GlobalShortcuts
from ..sources import AUDIO_KIND, CAPTURE_TYPES, TYPES, default_settings, is_audio, type_label
from ..sysinfo import CpuMeter
from ..transitions import KINDS
from .browser_docks import BrowserDock, BrowserDocksDialog
from .dialogs import AudioChannelDialog, SettingsDialog, SourceDialog, measure_text
from .filters_dialog import FiltersDialog
from .icons import TYPE_ICONS, accent_icon, app_icon, icon
from .locate import install_path, reveal, show_location_label
from .mixer import MixerPanel, channel_title
from .preview import Preview
from .style import COLORS, apply_theme
from .transform_dialog import TransformDialog
from .update import Updater
from .widgets import EditableLabel, card, tool

ID_ROLE = QtCore.Qt.ItemDataRole.UserRole


def transition_label(kind):
    """The name of a transition for the UI."""
    return {
        "cut": tr("Cut"),
        "fade": tr("Fade"),
        "fade_black": tr("Fade to black"),
        "slide": tr("Slide"),
    }[kind]


class SourceRow(QtWidgets.QWidget):
    visibilityToggled = QtCore.Signal(str, bool)
    lockToggled = QtCore.Signal(str, bool)

    renamed = QtCore.Signal(str, str)

    def __init__(self, item, source, scenes=1, armed=None):
        super().__init__()
        self.item = item
        self.source = source
        self.scenes = scenes
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 4, 2)
        layout.setSpacing(8)
        self.type_icon = QtWidgets.QLabel()
        layout.addWidget(self.type_icon)
        self.name = EditableLabel(source["name"], armed)
        self.name.value = source["name"]
        self.name.edited.connect(lambda text: text and self.renamed.emit(item["id"], text))
        self.name.setMinimumWidth(20)
        self.name.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Preferred)
        layout.addWidget(self.name, 1)
        self.eye = tool("eye", tr("Show/hide"), checkable=True)
        self.eye.setChecked(item.get("visible", True))
        self.lock = tool("lock", tr("Lock position"), checkable=True)
        self.lock.setChecked(item.get("locked", False))
        layout.addWidget(self.eye)
        layout.addWidget(self.lock)
        self.eye.toggled.connect(self._on_eye)
        self.lock.toggled.connect(self._on_lock)
        self.refresh()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        """Shortens the name with … to fit the row."""
        width = max(20, self.name.width())
        self.name.setText(self.name.fontMetrics().elidedText(self.source["name"],
                                                             QtCore.Qt.TextElideMode.ElideRight, width))

    def refresh(self):
        """Updates name, tooltip and the eye and lock icons. Hidden items are grayed out."""
        self._elide()
        tooltip = f"{self.source['name']} · {type_label(self.source['type'])}"
        if self.scenes > 1:
            tooltip += "\n" + tr("Used in {n} scenes", n=self.scenes)
        self.name.setToolTip(tooltip)
        self.type_icon.setPixmap(icon(TYPE_ICONS.get(self.source["type"], "image"), COLORS["muted"]).pixmap(16, 16))
        self.eye.setIcon(icon("eye" if self.eye.isChecked() else "eye_off",
                              None if self.eye.isChecked() else COLORS["muted"]))
        self.lock.setIcon(icon("lock" if self.lock.isChecked() else "unlock",
                               COLORS["accent"] if self.lock.isChecked() else COLORS["muted"]))
        self.name.setEnabled(self.eye.isChecked())

    def _on_eye(self, on):
        self.refresh()
        self.visibilityToggled.emit(self.item["id"], on)

    def _on_lock(self, on):
        self.refresh()
        self.lockToggled.emit(self.item["id"], on)


class MainWindow(QtWidgets.QMainWindow):
    shortcutsChanged = QtCore.Signal()

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.setWindowTitle(APP_TITLE)
        self.resize(1500, 940)
        self.engine = Engine(cfg, self)
        self.engine.preview_enabled = bool(cfg.get("preview", True))
        self.outputs = {"record": None, "stream": None}
        self.updating = False
        self.restart_command = None
        self.clipboard = None
        self.updater = Updater(self)
        self.cpu = CpuMeter()
        self.last_frames = (time.monotonic(), 0)

        self.save_timer = QtCore.QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(400)
        self.save_timer.timeout.connect(self.save_now)

        self.setDockNestingEnabled(True)
        self.setCorner(QtCore.Qt.Corner.BottomLeftCorner, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea)
        self.setCorner(QtCore.Qt.Corner.BottomRightCorner, QtCore.Qt.DockWidgetArea.BottomDockWidgetArea)
        self._build_central()
        self.docks = {}
        self._build_scenes()
        self._build_sources()
        self._build_mixer()
        self._build_transitions()
        self._build_controls()
        self._arrange_docks()
        self.default_state = self.saveState()
        self.browser_docks = {}
        for entry in self.cfg["browser_docks"]:
            self._add_browser_dock(entry)
        self._build_menu()
        self._source_shortcuts()
        if not self.cfg.get("preview", True):
            self._set_preview_enabled(False, save=False)
        self._build_statusbar()
        self._restore_window()
        self._apply_dock_limits()
        self._set_docks_locked(bool(self.cfg.get("docks_locked")))

        self.engine.frame.connect(self.preview.set_frame)
        self.engine.level.connect(self.mixer.push)
        self.engine.sourceSize.connect(self._on_source_size)
        self.engine.sourceFailed.connect(self._on_source_failed)
        self.engine.tokenChanged.connect(lambda _sid: self.schedule_save())
        self.engine.error.connect(lambda message: self.statusBar().showMessage(message, 10000))
        self.engine.audioFailed.connect(self._on_audio_failed)
        self.engine.audioRecovered.connect(self._on_audio_recovered)
        self.engine.rendererFallback.connect(self._on_renderer_fallback)
        self.preview.selected.connect(self._select_in_list)
        self.preview.transformed.connect(self._on_transformed)
        self.preview.contextRequested.connect(self._context_menu)
        self.preview.sizeRequested.connect(self.engine.set_preview_size)

        self.refresh_scenes()
        self.refresh_mixer()
        try:
            self.engine.start()
        except PipelineError as exc:
            QtWidgets.QMessageBox.critical(self, APP_TITLE, str(exc))

        self.shortcuts = None
        self.shortcuts_bound = None
        self.shortcuts_error = ""
        self.shortcut_recorder = None
        if self.cfg["hotkeys"].get("enabled"):
            QtCore.QTimer.singleShot(500, self._start_shortcuts)
        if self.cfg["updates"].get("check", True):
            QtCore.QTimer.singleShot(8000, lambda: self.updater.check_now(manual=False))
        QtCore.QTimer.singleShot(1500, self._check_app_menu)

        app = QtWidgets.QApplication.instance()
        if hasattr(app.styleHints(), "colorSchemeChanged"):
            app.styleHints().colorSchemeChanged.connect(self._on_color_scheme)

    def canvas_size(self):
        """The canvas width and height."""
        return self.cfg["video"]["width"], self.cfg["video"]["height"]

    def scene(self):
        """The current scene."""
        return self.cfg["scenes"][self.cfg["current_scene"]]

    def scene_items(self):
        """The items of the current scene, topmost first."""
        return self.scene()["items"]

    def source_of(self, item):
        """The source a scene item shows, or None."""
        return self.engine.find_source(item["source"]) if item is not None else None

    def _scene_count(self, source_id):
        """In how many scenes the source is used."""
        return sum(1 for scene in self.cfg["scenes"] if any(i["source"] == source_id for i in scene["items"]))

    def schedule_save(self):
        """Saves after a short delay, so many changes in a row are written once."""
        self.save_timer.start()

    def save_now(self):
        """Saves the config right away, with the window size and dock layout."""
        self.cfg["window"] = {
            "geometry": bytes(self.saveGeometry().toBase64()).decode(),
            "state": bytes(self.saveState().toBase64()).decode(),
        }
        config.save(self.cfg)

    def _restore_window(self):
        """Restores the saved window size and dock layout."""
        window = self.cfg.get("window") or {}
        if window.get("geometry"):
            self.restoreGeometry(QtCore.QByteArray.fromBase64(window["geometry"].encode()))
        if window.get("state"):
            self.restoreState(QtCore.QByteArray.fromBase64(window["state"].encode()))

    def _build_central(self):
        """Builds the preview with the bar below it for the selected source."""
        central = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(central)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(6)
        frame, frame_layout = card(object_name="previewCard", margins=(6, 6, 6, 6))
        self.preview = Preview(self)
        frame_layout.addWidget(self.preview)
        layout.addWidget(frame, 1)
        bar, bar_layout = card(QtWidgets.QHBoxLayout, "contextBar", (10, 4, 6, 4))
        self.context_icon = QtWidgets.QLabel()
        self.context_icon.setFixedSize(18, 18)
        self.context_label = QtWidgets.QLabel()
        self.context_label.setObjectName("status")
        bar_layout.addWidget(self.context_icon)
        bar_layout.addWidget(self.context_label, 1)
        self.context_reload = QtWidgets.QPushButton(tr("Reload"))
        self.context_reload.clicked.connect(self._reload_current)
        self.context_filters = QtWidgets.QPushButton(tr("Filters"))
        self.context_filters.setProperty("icon_name", "filter")
        self.context_filters.setIcon(icon("filter"))
        self.context_filters.clicked.connect(lambda: self._filters(self._current_source()))
        self.context_properties = QtWidgets.QPushButton(tr("Properties"))
        self.context_properties.clicked.connect(lambda: self._properties(self._current_source()))
        bar_layout.addWidget(self.context_reload)
        bar_layout.addWidget(self.context_filters)
        bar_layout.addWidget(self.context_properties)
        layout.addWidget(bar)
        self.setCentralWidget(central)

    def _reload_current(self):
        """Reloads the selected browser source."""
        source = self.source_of(self._find(self._current_source()))
        if source is not None:
            self.engine.reload_browser(source["id"])

    def _dock(self, key, title, widget):
        """Adds a dock at the bottom and remembers it under the key."""
        dock = QtWidgets.QDockWidget(title, self)
        dock.setObjectName(key)
        dock.setWidget(widget)
        dock.setFeatures(QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetFloatable
                         | QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.BottomDockWidgetArea, dock)
        dock.installEventFilter(self)
        self.docks[key] = dock
        return dock

    def eventFilter(self, watched, event):
        """Ignores double clicks on a docked dock's title bar, which would otherwise float it by accident."""
        if isinstance(watched, QtWidgets.QDockWidget) and event.type() == QtCore.QEvent.Type.MouseButtonDblClick \
                and not watched.isFloating():
            content = watched.widget()
            if content is None or event.position().y() < content.geometry().top():
                return True
        return super().eventFilter(watched, event)

    def _panel(self, content, buttons=None, margins=(0, 0, 0, 0)):
        """Wraps a dock's content in a framed panel, with a row of tool buttons below if given."""
        outer = QtWidgets.QWidget()
        outer_layout = QtWidgets.QVBoxLayout(outer)
        outer_layout.setContentsMargins(6, 0, 6, 6)
        frame = QtWidgets.QFrame()
        frame.setObjectName("panel")
        layout = QtWidgets.QVBoxLayout(frame)
        layout.setContentsMargins(*margins)
        layout.setSpacing(0)
        if isinstance(content, QtWidgets.QLayout):
            layout.addLayout(content, 1)
        else:
            layout.addWidget(content, 1)
        if buttons:
            bar = QtWidgets.QFrame()
            bar.setObjectName("panelBar")
            row = QtWidgets.QHBoxLayout(bar)
            row.setContentsMargins(6, 4, 6, 4)
            row.setSpacing(2)
            for button in buttons:
                row.addWidget(button)
            row.addStretch()
            layout.addWidget(bar)
        outer_layout.addWidget(frame)
        return outer

    def _list_panel(self, list_widget, buttons):
        return self._panel(list_widget, buttons)

    def _build_scenes(self):
        self.scene_list = QtWidgets.QListWidget()
        self.scene_list.setObjectName("scenes")
        self.scene_list.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.DoubleClicked
                                        | QtWidgets.QAbstractItemView.EditTrigger.SelectedClicked
                                        | QtWidgets.QAbstractItemView.EditTrigger.EditKeyPressed)
        self.scene_list.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.scene_list.setDefaultDropAction(QtCore.Qt.DropAction.MoveAction)
        self.scene_dragging = False
        self.scene_list.model().rowsAboutToBeMoved.connect(self._scenes_drag_started)
        self.scene_list.model().rowsMoved.connect(self._scenes_dragged)
        self.scene_list.currentRowChanged.connect(self._switch_scene)
        self.scene_list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.scene_list.customContextMenuRequested.connect(self._scene_menu)
        self.scene_list.itemChanged.connect(self._rename_scene)
        buttons = [
            tool("plus", tr("Add scene"), self._add_scene),
            tool("minus", tr("Remove scene"), self._remove_scene),
            tool("copy", tr("Duplicate scene"), self._duplicate_scene),
            tool("up", tr("Move up"), lambda: self._move_scene(-1)),
            tool("down", tr("Move down"), lambda: self._move_scene(1)),
        ]
        self._dock("scenes", tr("Scenes"), self._list_panel(self.scene_list, buttons))
        self._shortcut(self.scene_list, QtGui.QKeySequence(QtCore.Qt.Key.Key_F2), self._rename_scene_now)
        self._shortcut(self.scene_list, QtGui.QKeySequence.StandardKey.Delete, self._remove_scene)

    def _build_sources(self):
        self.source_list = QtWidgets.QListWidget()
        self.source_list.setDragDropMode(QtWidgets.QAbstractItemView.DragDropMode.InternalMove)
        self.source_list.setDefaultDropAction(QtCore.Qt.DropAction.MoveAction)
        self.source_list.model().rowsMoved.connect(self._sources_dragged)
        self.source_list.currentItemChanged.connect(self._source_selected)
        self.source_list.itemDoubleClicked.connect(lambda item: self._properties(item.data(ID_ROLE)))
        self.source_list.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.source_list.customContextMenuRequested.connect(self._source_list_menu)
        add = tool("plus", tr("Add source"))
        add.setPopupMode(QtWidgets.QToolButton.ToolButtonPopupMode.InstantPopup)
        self.add_menu = QtWidgets.QMenu(add)
        add.setMenu(self.add_menu)
        self._fill_add_menu()
        buttons = [
            add,
            tool("minus", tr("Remove source"), lambda: self._remove_source()),
            tool("gear", tr("Properties"), lambda: self._properties(self._current_source())),
            tool("filter", tr("Filters"), lambda: self._filters(self._current_source())),
            tool("up", tr("Move up"), lambda: self._move_source(-1)),
            tool("down", tr("Move down"), lambda: self._move_source(1)),
        ]
        self._dock("sources", tr("Sources"), self._list_panel(self.source_list, buttons))

    def _source_shortcuts(self):
        """Keyboard shortcuts for the selected source, in the source list and the preview:
        F2 rename, Delete remove, Ctrl+C/V copy and paste, Ctrl+Shift+V paste a copy, Ctrl+E transform.
        """
        for widget in (self.source_list, self.preview):
            self._shortcut(widget, QtGui.QKeySequence(QtCore.Qt.Key.Key_F2), lambda: self._rename_source())
            self._shortcut(widget, QtGui.QKeySequence.StandardKey.Delete, lambda: self._remove_source())
            self._shortcut(widget, QtGui.QKeySequence.StandardKey.Copy, lambda: self._copy_source())
            self._shortcut(widget, QtGui.QKeySequence.StandardKey.Paste, lambda: self._paste_source(False))
            self._shortcut(widget, QtGui.QKeySequence("Ctrl+Shift+V"), lambda: self._paste_source(True))
            self._shortcut(widget, QtGui.QKeySequence("Ctrl+E"), lambda: self._transform(self._current_source()))

    def _shortcut(self, widget, sequence, callback):
        """Adds a shortcut that only works while the widget or one of its children has the focus."""
        action = QtGui.QAction(widget)
        action.setShortcut(sequence)
        action.setShortcutContext(QtCore.Qt.ShortcutContext.WidgetWithChildrenShortcut)
        action.triggered.connect(callback)
        widget.addAction(action)
        return action

    def _fill_add_menu(self):
        """Fills the add source menu with all source types and the existing sources.
        Browser sources are disabled without QtWebEngine.
        """
        self.add_menu.clear()
        for kind in TYPES:
            action = self.add_menu.addAction(icon(TYPE_ICONS[kind]), type_label(kind),
                                             lambda k=kind: self._add_source(k))
            if kind == "browser" and not browser.available():
                action.setEnabled(False)
                action.setToolTip(tr("Browser sources need QtWebEngine (python3-pyside6 with WebEngine)."))
        self.add_menu.addSeparator()
        self.existing_menu = self.add_menu.addMenu(tr("Add existing"))
        self.existing_menu.aboutToShow.connect(self._fill_existing_menu)

    def _build_mixer(self):
        self.mixer = MixerPanel(bool(self.cfg["mixer"].get("horizontal")))
        self.mixer.addRequested.connect(self._add_audio)
        self.mixer.layoutChanged.connect(self._set_mixer_horizontal)
        self.mixer.reorderRequested.connect(self._reorder_audio)
        self._dock("mixer", tr("Audio Mixer"), self._panel(self.mixer))

    def _build_transitions(self):
        layout = QtWidgets.QVBoxLayout()
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self.transition_box = QtWidgets.QComboBox()
        for kind in KINDS:
            self.transition_box.addItem(transition_label(kind), kind)
        self.transition_box.setCurrentIndex(max(0, self.transition_box.findData(self.cfg["transition"]["kind"])))
        self.transition_box.currentIndexChanged.connect(self._transition_changed)
        layout.addWidget(self.transition_box)
        row = QtWidgets.QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(QtWidgets.QLabel(tr("Duration")))
        self.duration_box = QtWidgets.QSpinBox()
        self.duration_box.setRange(50, 10000)
        self.duration_box.setSingleStep(50)
        self.duration_box.setSuffix(" ms")
        self.duration_box.setValue(int(self.cfg["transition"]["duration"]))
        self.duration_box.valueChanged.connect(self._transition_changed)
        row.addWidget(self.duration_box, 1)
        layout.addLayout(row)
        layout.addStretch()
        self._transition_changed()
        self._dock("transitions", tr("Scene Transitions"), self._panel(layout))

    def _transition_changed(self):
        """Saves the chosen transition. A cut has no duration."""
        kind = self.transition_box.currentData()
        self.cfg["transition"] = {"kind": kind, "duration": self.duration_box.value()}
        self.duration_box.setEnabled(kind != "cut")
        self.schedule_save()

    def _build_controls(self):
        layout = QtWidgets.QVBoxLayout()
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        self.stream_button = self._control("broadcast", tr("Start Streaming"), lambda: self._toggle_output("stream"))
        self.record_button = self._control("record", tr("Start Recording"), lambda: self._toggle_output("record"))
        self.settings_button = self._control("settings", tr("Settings"), self._open_settings)
        self.exit_button = self._control("quit", tr("Quit"), self.close)
        for button in (self.stream_button, self.record_button, self.settings_button, self.exit_button):
            layout.addWidget(button)
        layout.addStretch()
        self._dock("controls", tr("Controls"), self._panel(layout))

    def _control(self, name, text, slot):
        """A large button for the controls dock. Its icon name is stored for redrawing it in another theme."""
        button = QtWidgets.QPushButton(text)
        button.setObjectName("control")
        button.setProperty("icon_name", name)
        button.setIcon(icon(name))
        button.clicked.connect(slot)
        return button

    DOCK_WIDTHS = {
        "scenes": (170, None),
        "sources": (220, None),
        "mixer": (170, None),
        "transitions": (210, None),
        "controls": (200, None),
    }

    def _apply_dock_limits(self):
        """Gives the docks their minimum widths. The mixer's depends on its layout and number of strips."""
        for key, (low, high) in self.DOCK_WIDTHS.items():
            if key == "mixer":
                low = self.mixer.minimum_width()
            for widget in (self.docks[key], self.docks[key].widget()):
                widget.setMinimumWidth(low)
                widget.setMaximumWidth(high if high is not None else 16777215)

    def _set_docks_locked(self, locked):
        """Locks or unlocks the docks. Locked docks can only be closed, not moved or floated."""
        self.cfg["docks_locked"] = bool(locked)
        features = QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetClosable
        if not locked:
            features |= (QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetMovable
                         | QtWidgets.QDockWidget.DockWidgetFeature.DockWidgetFloatable)
        for dock in self._all_docks():
            if locked and dock.isFloating():
                dock.setFloating(False)
            dock.setFeatures(features)
        self.schedule_save()

    def _all_docks(self):
        """The fixed docks and the browser docks."""
        return list(self.docks.values()) + list(getattr(self, "browser_docks", {}).values())

    def _add_browser_dock(self, entry):
        """Adds a browser dock on the right, in light or dark to match the theme.
        Returns None without QtWebEngine.
        """
        if not browser.available():
            return None
        dark = self.palette().color(QtGui.QPalette.ColorRole.Window).lightness() < 128
        dock = BrowserDock(entry, self, dark)
        dock.installEventFilter(self)
        self.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, dock)
        self.browser_docks[entry["id"]] = dock
        self.resizeDocks([dock], [340], QtCore.Qt.Orientation.Horizontal)
        return dock

    def _manage_browser_docks(self):
        """Edits the browser docks: removes the deleted ones, updates the changed ones and adds new ones."""
        dark = self.palette().color(QtGui.QPalette.ColorRole.Window).lightness() < 128
        dialog = BrowserDocksDialog(self.cfg["browser_docks"], dark, self)
        if not dialog.exec():
            return
        entries = dialog.entries()
        wanted = {entry["id"] for entry in entries}
        for entry_id in [entry_id for entry_id in self.browser_docks if entry_id not in wanted]:
            dock = self.browser_docks.pop(entry_id)
            self.removeDockWidget(dock)
            dock.deleteLater()
        for entry in entries:
            dock = self.browser_docks.get(entry["id"])
            if dock is None:
                dock = self._add_browser_dock(entry)
            else:
                dock.update_entry(entry)
            if dock is not None:
                dock.show()
        self.cfg["browser_docks"] = entries
        self._set_docks_locked(bool(self.cfg.get("docks_locked")))
        self._build_menu()
        self.schedule_save()

    def _arrange_docks(self):
        """Puts the docks next to each other at the bottom in their default widths."""
        self._apply_dock_limits()
        order = ["scenes", "sources", "mixer", "transitions", "controls"]
        for left, right in zip(order, order[1:], strict=False):
            self.splitDockWidget(self.docks[left], self.docks[right], QtCore.Qt.Orientation.Horizontal)
        self.resizeDocks([self.docks[k] for k in order], [220, 280, 560, 220, 220], QtCore.Qt.Orientation.Horizontal)
        self.resizeDocks([self.docks["mixer"]], [300], QtCore.Qt.Orientation.Vertical)

    def _build_menu(self):
        """Builds the menu bar. Called again when the browser docks change."""
        bar = self.menuBar()
        bar.clear()
        file_menu = bar.addMenu(tr("&File"))
        self._mark(file_menu.addAction(tr("Show recordings"), self._show_recordings), "folder")
        file_menu.addSeparator()
        file_menu.addAction(tr("Export scenes …"), self._export_scenes)
        file_menu.addAction(tr("Import scenes …"), lambda: self._import_scenes())
        self.backup_menu = file_menu.addMenu(tr("Restore backup"))
        self.backup_menu.aboutToShow.connect(self._fill_backup_menu)
        file_menu.addSeparator()
        quit_action = self._mark(file_menu.addAction(tr("Quit"), self.close), "quit")
        quit_action.setShortcut(QtGui.QKeySequence.StandardKey.Quit)

        view = bar.addMenu(tr("&View"))
        self.preview_action = view.addAction(tr("Show preview"))
        self.preview_action.setCheckable(True)
        self.preview_action.setChecked(bool(self.cfg.get("preview", True)))
        self.preview_action.toggled.connect(self._set_preview_enabled)
        self.mixer_layout_action = view.addAction(tr("Horizontal audio mixer"))
        self.mixer_layout_action.setCheckable(True)
        self.mixer_layout_action.setChecked(bool(self.cfg["mixer"].get("horizontal")))
        self.mixer_layout_action.toggled.connect(self._set_mixer_horizontal)
        docks_menu = view.addMenu(tr("Docks"))
        for dock in self.docks.values():
            docks_menu.addAction(dock.toggleViewAction())
        if self.browser_docks:
            docks_menu.addSeparator()
            for dock in self.browser_docks.values():
                docks_menu.addAction(dock.toggleViewAction())
        docks_menu.addSeparator()
        manage = self._mark(docks_menu.addAction(tr("Browser docks …"), self._manage_browser_docks), "browser")
        if not browser.available():
            manage.setEnabled(False)
            manage.setToolTip(tr("Browser sources need QtWebEngine (python3-pyside6 with WebEngine)."))
        docks_menu.addSeparator()
        lock = docks_menu.addAction(tr("Lock docks"))
        lock.setCheckable(True)
        lock.setChecked(bool(self.cfg.get("docks_locked")))
        lock.toggled.connect(self._set_docks_locked)
        self._mark(view.addAction(tr("Reset layout"), self._reset_layout), "layout")

        settings = bar.addMenu(tr("&Settings"))
        self._mark(settings.addAction(tr("All settings …"), self._open_settings), "settings")
        settings.addSeparator()
        theme_menu = settings.addMenu(tr("Theme"))
        self._mark(theme_menu.menuAction(), "theme")
        theme_group = QtGui.QActionGroup(self)
        for key, label in (("dark", tr("Dark")), ("light", tr("Light")), ("system", tr("System"))):
            action = theme_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.cfg["theme"] == key)
            action.triggered.connect(lambda _c=False, k=key: self.set_theme(k))
            theme_group.addAction(action)
        accent_menu = settings.addMenu(tr("Accent color"))
        self._mark(accent_menu.menuAction(), "palette")
        accent_group = QtGui.QActionGroup(self)
        for key, label in accent_names():
            action = accent_menu.addAction(accent_icon(key), label)
            action.setCheckable(True)
            action.setChecked(self.cfg["accent"] == key)
            action.triggered.connect(lambda _c=False, k=key: self.set_accent(k))
            accent_group.addAction(action)
        lang_menu = settings.addMenu(tr("Language"))
        self._mark(lang_menu.menuAction(), "language")
        lang_group = QtGui.QActionGroup(self)
        for code, label in [("", tr("System")), *available_languages().items()]:
            action = lang_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.cfg["language"] == code)
            action.triggered.connect(lambda _c=False, c=code: self.set_language(c))
            lang_group.addAction(action)
        settings.addSeparator()
        if desktop_entry.current_appimage() is not None:
            self._mark(settings.addAction(tr("Add to application menu"), self._add_to_app_menu), "menu_add")
            self._mark(settings.addAction(tr("Remove from application menu"), self._remove_from_app_menu),
                       "menu_remove")
            settings.addSeparator()
        auto_update = settings.addAction(tr("Check for updates at start"))
        auto_update.setCheckable(True)
        auto_update.setChecked(bool(self.cfg["updates"].get("check", True)))
        auto_update.toggled.connect(self._set_update_check)

        help_menu = bar.addMenu(tr("&Help"))
        self._mark(help_menu.addAction(tr("Project on GitHub"),
                                       lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(REPO_URL))), "github")
        self._mark(help_menu.addAction(show_location_label(), self.show_location), "folder")
        help_menu.addSeparator()
        self._mark(help_menu.addAction(tr("Check for updates …"), lambda: self.updater.check_now(manual=True)),
                   "update")
        help_menu.addSeparator()
        self._mark(help_menu.addAction(tr("About {app}", app=APP_TITLE), self._about), "info")

    def _save_icon(self, path):
        """Saves the app icon as PNG for the menu entry.

        Raises:
            OSError: If it can't be written.
        """
        if not app_icon().save(path, "PNG"):
            raise OSError(path)

    def _add_to_app_menu(self, quiet=False):
        """Adds the AppImage to the application menu. quiet skips the confirmation."""
        appimage = desktop_entry.current_appimage()
        if appimage is None:
            return
        try:
            desktop_entry.install(appimage, self._save_icon)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, APP_TITLE, tr("Could not create the menu entry: {error}", error=exc))
            return
        if not quiet:
            QtWidgets.QMessageBox.information(
                self, APP_TITLE,
                tr("{app} is now in your application menu. If you move the AppImage, add it again.", app=APP_TITLE))

    def _remove_from_app_menu(self):
        desktop_entry.remove()
        self.statusBar().showMessage(tr("Menu entry removed."), 5000)

    def _check_app_menu(self):
        """Keeps the menu entry pointing to the running AppImage. Updates an existing AppImage entry
        without asking, otherwise asks once whether to add one.
        """
        appimage = desktop_entry.current_appimage()
        if appimage is None or desktop_entry.is_installed(appimage):
            return
        if desktop_entry.is_appimage_entry():
            self._add_to_app_menu(quiet=True)
            return
        if self.cfg.get("menu_entry_asked"):
            return
        self.cfg["menu_entry_asked"] = True
        self.schedule_save()
        answer = QtWidgets.QMessageBox.question(self, APP_TITLE, tr("Add {app} to your application menu?",
                                                                     app=APP_TITLE))
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            self._add_to_app_menu()

    def _set_update_check(self, enabled):
        self.cfg["updates"]["check"] = bool(enabled)
        self.schedule_save()

    def _mark(self, action, name):
        """Stores the action's icon name, for redrawing it in another theme."""
        action.setProperty("icon_name", name)
        action.setIcon(icon(name))
        return action

    def _build_statusbar(self):
        """Builds the status bar: live and recording time, CPU and FPS, updated every second."""
        status = self.statusBar()
        self.live_label = QtWidgets.QLabel()
        self.live_label.setObjectName("live")
        self.rec_label = QtWidgets.QLabel()
        self.rec_label.setObjectName("rec")
        self.cpu_label = QtWidgets.QLabel()
        self.fps_label = QtWidgets.QLabel()
        for label in (self.live_label, self.rec_label, self.cpu_label, self.fps_label):
            status.addPermanentWidget(label)
        self.clock = QtCore.QTimer(self)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self._update_status)
        self.clock.start()
        self._update_status()

    def refresh_scenes(self):
        """Rebuilds the scene list and the sources of the current scene."""
        self.updating = True
        self.scene_list.clear()
        for index, scene in enumerate(self.cfg["scenes"]):
            item = QtWidgets.QListWidgetItem(scene["name"])
            item.setData(ID_ROLE, index)
            item.setFlags(item.flags() | QtCore.Qt.ItemFlag.ItemIsEditable)
            self.scene_list.addItem(item)
        self.scene_list.setCurrentRow(self.cfg["current_scene"])
        self.updating = False
        self.refresh_sources()

    def refresh_sources(self, select=None):
        """Rebuilds the source list of the current scene and keeps or sets the selection.
        Also rebuilds the mixer, because audio sources depend on the scene.
        """
        self.updating = True
        current = select or self._current_source()
        self.source_list.clear()
        for scene_item in self.scene_items():
            source = self.source_of(scene_item)
            if source is None:
                continue
            item = QtWidgets.QListWidgetItem()
            item.setData(ID_ROLE, scene_item["id"])
            row = SourceRow(scene_item, source, self._scene_count(source["id"]),
                            lambda iid=scene_item["id"]: self._current_source() == iid)
            row.renamed.connect(self._rename_source_to)
            row.visibilityToggled.connect(self._set_visible)
            row.lockToggled.connect(self._set_locked)
            item.setSizeHint(QtCore.QSize(10, 34))
            self.source_list.addItem(item)
            self.source_list.setItemWidget(item, row)
            if scene_item["id"] == current:
                self.source_list.setCurrentItem(item)
        self.updating = False
        if getattr(self, "mixer", None) is not None:
            self.refresh_mixer()
        self.preview.select(self._current_source())
        self._update_context()

    def mixer_channels(self):
        """The mixer's channels: the global audio, then the audio sources of the current scene,
        in the order the user arranged them.
        """
        channels = list(self.cfg["audio"])
        seen = {channel["id"] for channel in channels}
        for item in self.scene_items():
            source = self.source_of(item)
            if is_audio(source) and source["id"] not in seen:
                seen.add(source["id"])
                channels.append(source)
        order = {cid: index for index, cid in enumerate(self.cfg["mixer"].get("order", []))}
        return sorted(channels, key=lambda channel: order.get(channel["id"], len(order)))

    def refresh_mixer(self):
        """Rebuilds the mixer strips and connects them."""
        strips = self.mixer.set_channels(self.mixer_channels(), bool(self.cfg["mixer"].get("horizontal")))
        if "mixer" in getattr(self, "docks", {}):
            self._apply_dock_limits()
        for strip in strips.values():
            strip.gainChanged.connect(self._set_gain)
            strip.muteChanged.connect(self._set_mute)
            strip.propertiesRequested.connect(self._audio_properties)
            strip.removeRequested.connect(self._remove_audio)
            strip.renamed.connect(self._rename_audio)
            strip.colorChanged.connect(self._color_audio)
            strip.moveRequested.connect(self._move_audio)

    def _set_preview_enabled(self, enabled, save=True):
        """Turns the preview on or off. Off saves resources, streaming and recording keep running."""
        self.cfg["preview"] = bool(enabled)
        self.engine.set_preview_enabled(enabled)
        self.preview.disabled_text = "" if enabled else tr("Preview is off to save resources. "
                                                           "Streaming and recording keep running.\n"
                                                           "View → Show preview turns it back on.")
        if not enabled:
            self.preview.image = None
        self.preview.update()
        if save:
            self.schedule_save()

    def _set_mixer_horizontal(self, horizontal):
        """Switches the mixer between vertical and horizontal strips."""
        self.cfg["mixer"]["horizontal"] = bool(horizontal)
        if self.mixer_layout_action.isChecked() != bool(horizontal):
            self.mixer_layout_action.setChecked(bool(horizontal))
        QtCore.QTimer.singleShot(0, self.refresh_mixer)
        self.schedule_save()

    def _rename_audio(self, cid, name):
        channel = self._channel(cid)
        if channel is not None:
            channel["name"] = name
            self.mixer.strips[cid].refresh()
            self.schedule_save()

    def _color_audio(self, cid, color):
        channel = self._channel(cid)
        if channel is not None:
            channel["color"] = color
            self.mixer.strips[cid].refresh()
            self.schedule_save()

    def _store_mixer_order(self, ids):
        """Saves the order of the channels. Channels of other scenes keep their place after these."""
        rest = [cid for cid in self.cfg["mixer"].get("order", []) if cid not in ids]
        self.cfg["mixer"]["order"] = ids + rest

    def _reorder_audio(self, cid, index):
        """Moves a channel to a new position after it was dragged."""
        ids = [channel["id"] for channel in self.mixer_channels()]
        if cid not in ids:
            return
        ids.remove(cid)
        ids.insert(max(0, min(index, len(ids))), cid)
        self._store_mixer_order(ids)
        self.refresh_mixer()
        self.schedule_save()

    def _move_audio(self, cid, delta):
        """Moves a channel one place left or right (up or down when horizontal)."""
        ids = [channel["id"] for channel in self.mixer_channels()]
        if cid not in ids:
            return
        index = ids.index(cid)
        target = index + delta
        if 0 <= target < len(ids):
            ids.insert(target, ids.pop(index))
            self._store_mixer_order(ids)
            QtCore.QTimer.singleShot(0, self.refresh_mixer)
            self.schedule_save()

    def _current_source(self):
        """The ID of the selected scene item, or None."""
        item = self.source_list.currentItem()
        return item.data(ID_ROLE) if item else None

    def _find(self, sid):
        """The current scene's item with this ID, or None."""
        for source in self.scene_items():
            if source["id"] == sid:
                return source
        return None

    def _update_context(self):
        """Updates the bar below the preview for the selected source:
        name, filter count, and reload for browser sources.
        """
        source = self.source_of(self._find(self._current_source()))
        if source is None:
            self.context_icon.clear()
            self.context_label.setText(tr("No source selected"))
            self.context_properties.setEnabled(False)
            self.context_filters.setEnabled(False)
            self.context_reload.setVisible(False)
            return
        self.context_icon.setPixmap(icon(TYPE_ICONS.get(source["type"], "image"), COLORS["accent"]).pixmap(16, 16))
        self.context_label.setText(f"{source['name']}  ·  {type_label(source['type'])}")
        self.context_properties.setEnabled(True)
        self.context_filters.setEnabled(not is_audio(source))
        count = len(source.get("filters", []))
        self.context_filters.setText(tr("Filters ({n})", n=count) if count else tr("Filters"))
        self.context_filters.setMinimumWidth(self.context_filters.sizeHint().width())
        self.context_reload.setVisible(source["type"] == "browser")

    def _switch_scene(self, row):
        """Switches to the clicked scene with the chosen transition."""
        if self.updating or self.scene_dragging or row < 0 or row == self.cfg["current_scene"]:
            return
        transition = self.cfg["transition"]
        self.engine.transition_to(row, transition["kind"], int(transition["duration"]))
        self.refresh_sources()
        self.schedule_save()

    def _rename_scene(self, item):
        """Saves a scene's new name. An empty name restores the old one."""
        if self.updating:
            return
        name = item.text().strip()
        scene = self.cfg["scenes"][self.scene_list.row(item)]
        if not name:
            self.updating = True
            item.setText(scene["name"])
            self.updating = False
            return
        scene["name"] = name
        self.schedule_save()

    def _source_list_menu(self, pos):
        """Opens the source menu for the clicked row, or the general one on empty space."""
        row = self.source_list.itemAt(pos)
        if row is None:
            self.source_list.setCurrentItem(None)
            sid = ""
        else:
            self.source_list.setCurrentItem(row)
            sid = row.data(ID_ROLE)
        self._context_menu(sid, self.source_list.viewport().mapToGlobal(pos))

    def _scene_menu(self, pos):
        """The scene list's menu: rename, duplicate, paste, move, remove and add."""
        row = self.scene_list.itemAt(pos)
        menu = QtWidgets.QMenu(self)
        if row is not None:
            self.scene_list.setCurrentItem(row)
            index = self.scene_list.row(row)
            menu.addAction(tr("Rename …"), lambda: self.scene_list.editItem(row))
            menu.addAction(icon("copy"), tr("Duplicate"), self._duplicate_scene)
            paste = menu.addAction(tr("Paste source (reference)"), lambda: self._paste_source(False))
            paste_copy = menu.addAction(tr("Paste source (duplicate)"), lambda: self._paste_source(True))
            can_paste = self.clipboard is not None and self.engine.find_source(self.clipboard["source"]) is not None
            paste.setEnabled(can_paste)
            paste_copy.setEnabled(can_paste)
            menu.addSeparator()
            up = menu.addAction(icon("up"), tr("Move up"), lambda: self._move_scene(-1))
            down = menu.addAction(icon("down"), tr("Move down"), lambda: self._move_scene(1))
            up.setEnabled(index > 0)
            down.setEnabled(index < len(self.cfg["scenes"]) - 1)
            menu.addSeparator()
            remove = menu.addAction(icon("trash"), tr("Remove"), self._remove_scene)
            remove.setEnabled(len(self.cfg["scenes"]) > 1)
            menu.addSeparator()
        menu.addAction(icon("plus"), tr("Add scene"), self._add_scene)
        menu.exec(self.scene_list.viewport().mapToGlobal(pos))

    def _scenes_drag_started(self, *_args):
        """Ignores scene switches while a scene is dragged, Qt changes the current row meanwhile."""
        if not self.updating:
            self.scene_dragging = True

    def _scenes_dragged(self, *_args):
        """Applies the new scene order once Qt has finished moving the row."""
        if self.updating:
            return
        QtCore.QTimer.singleShot(0, self._apply_scene_order)

    def _apply_scene_order(self):
        """Takes over the scene order from the list and keeps the current scene."""
        scenes = self.cfg["scenes"]
        order = [self.scene_list.item(row).data(ID_ROLE) for row in range(self.scene_list.count())]
        if sorted(order) == list(range(len(scenes))):
            current = self.scene()
            scenes[:] = [scenes[index] for index in order]
            self.cfg["current_scene"] = next(i for i, scene in enumerate(scenes) if scene is current)
            self.engine.apply_layout()
            self.schedule_save()
        self.scene_dragging = False
        self.refresh_scenes()

    def _add_scene(self):
        name, ok = QtWidgets.QInputDialog.getText(self, tr("Add scene"), tr("Name:"),
                                                  text=tr("Scene {n}", n=len(self.cfg["scenes"]) + 1))
        if not ok:
            return
        self.cfg["scenes"].append({"name": name.strip() or tr("Scene {n}", n=len(self.cfg["scenes"]) + 1),
                                   "items": []})
        self.updating = True
        self.refresh_scenes()
        self.updating = False
        self.scene_list.setCurrentRow(len(self.cfg["scenes"]) - 1)
        self.schedule_save()

    def _remove_scene(self):
        """Removes the current scene after asking. Sources no other scene uses are removed too.
        The last scene can't be removed.
        """
        if len(self.cfg["scenes"]) <= 1:
            return
        index = self.cfg["current_scene"]
        scene = self.cfg["scenes"][index]
        answer = QtWidgets.QMessageBox.question(self, tr("Remove scene"),
                                                tr("Remove “{name}” with all its sources?", name=scene["name"]))
        if answer != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        del self.cfg["scenes"][index]
        self.cfg["current_scene"] = max(0, index - 1)
        self._drop_unused({item["source"] for item in scene["items"]})
        self.engine.apply_layout()
        self.refresh_scenes()
        self.schedule_save()

    def _drop_unused(self, source_ids):
        """Removes sources that no scene uses any more and updates the pipeline."""
        for source_id in source_ids:
            if not self.engine.items_of(source_id):
                self.cfg["sources"] = [s for s in self.cfg["sources"] if s["id"] != source_id]
            self.engine.sync_source(source_id)

    def _duplicate_scene(self):
        """Copies the current scene after it. The copy shows the same sources, not copies of them."""
        scene = self.scene()
        items = []
        for item in scene["items"]:
            copied = copy.deepcopy(item)
            copied["id"] = config.new_id()
            items.append(copied)
        index = self.cfg["current_scene"] + 1
        self.cfg["scenes"].insert(index, {"name": tr("{name} (copy)", name=scene["name"]), "items": items})
        for source_id in {item["source"] for item in items}:
            self.engine.sync_source(source_id)
        self.updating = True
        self.refresh_scenes()
        self.updating = False
        self.scene_list.setCurrentRow(index)
        self.schedule_save()

    def _rename_scene_now(self):
        item = self.scene_list.currentItem()
        if item is not None:
            self.scene_list.editItem(item)

    def _move_scene(self, delta):
        """Moves the current scene one place up or down."""
        scenes = self.cfg["scenes"]
        index = self.cfg["current_scene"]
        target = index + delta
        if 0 <= target < len(scenes):
            scenes[index], scenes[target] = scenes[target], scenes[index]
            self.cfg["current_scene"] = target
            self.engine.apply_layout()
            self.refresh_scenes()
            self.schedule_save()

    def _add_audio_source(self, kind):
        """Adds an audio source to the current scene after picking its device or app."""
        source = {"id": config.new_id(), "type": kind, "name": "", "settings": {}, "filters": [],
                  "kind": AUDIO_KIND[kind], "device": "", "device_label": "", "gain": 0.0, "muted": False,
                  "color": ""}
        dialog = AudioChannelDialog(source, self)
        if not dialog.exec():
            return
        dialog.apply()
        if not source["name"]:
            source["name"] = source.get("device_label") or type_label(kind)
        self.cfg["sources"].append(source)
        self._place(source)

    def _add_source(self, kind):
        """Adds a new source to the current scene. Most types open their properties first.
        Screen and window capture go straight to the portal's picker.
        """
        if kind in AUDIO_KIND:
            self._add_audio_source(kind)
            return
        name, ok = QtWidgets.QInputDialog.getText(self, tr("Add source"), tr("Name:"), text=type_label(kind))
        if not ok:
            return
        width, height = self.canvas_size()
        source = {
            "id": config.new_id(),
            "type": kind,
            "name": name.strip() or type_label(kind),
            "settings": default_settings(kind, width, height),
            "filters": [],
        }
        if kind == "text":
            source["settings"]["width"], source["settings"]["height"] = measure_text(source["settings"])
        if kind not in CAPTURE_TYPES:
            dialog = SourceDialog(source, (width, height), self)
            if not dialog.exec():
                return
            dialog.apply()
        self.cfg["sources"].append(source)
        self._place(source)
        if kind in CAPTURE_TYPES:
            self.statusBar().showMessage(
                tr("Pick the source in the sharing dialog and allow restoring it – Orbit will not ask again."),
                15000)

    def _place(self, source, template=None):
        """Adds an item for the source at the top of the current scene.
        It takes the position and size of the template, or of another item of the same source,
        or the source's natural size. Returns the new item.
        """
        item = {"id": config.new_id(), "source": source["id"], **copy.deepcopy(config.ITEM_DEFAULTS)}
        if template is None:
            template = next(iter(self.engine.items_of(source["id"])), None)
        if template is not None:
            item.update({key: template[key] for key in ("x", "y", "w", "h", "rotation", "flip")})
        elif source["id"] in self.engine.sizes:
            self._size_from(item, *self.engine.sizes[source["id"]])
        self.scene_items().insert(0, item)
        self.engine.sync_source(source["id"])
        self.refresh_sources(select=item["id"])
        self.schedule_save()
        return item

    def _add_existing(self, source_id):
        """Adds an existing source to the current scene, see _place()."""
        source = self.engine.find_source(source_id)
        if source is not None:
            self._place(source)

    def _fill_existing_menu(self):
        """Fills the menu of existing sources, sorted by name."""
        self.existing_menu.clear()
        for source in sorted(self.cfg["sources"], key=lambda s: s["name"].lower()):
            self.existing_menu.addAction(icon(TYPE_ICONS.get(source["type"], "image")), source["name"],
                                         lambda sid=source["id"]: self._add_existing(sid))
        if not self.cfg["sources"]:
            self.existing_menu.addAction(tr("No sources yet")).setEnabled(False)

    def _copy_source(self, sid=None):
        """Copies the scene item, with its position and size, to paste it into another scene."""
        item = self._find(sid or self._current_source())
        if item is not None:
            self.clipboard = copy.deepcopy(item)
            self.statusBar().showMessage(tr("Source copied"), 3000)

    def _paste_source(self, duplicate=False):
        """Pastes the copied item. By default it shows the same source,
        with duplicate a copy of the source that can be changed separately.
        """
        if self.clipboard is None:
            return
        source = self.engine.find_source(self.clipboard["source"])
        if source is None:
            return
        if duplicate:
            source = copy.deepcopy(source)
            source["id"] = config.new_id()
            source["name"] = tr("{name} (copy)", name=source["name"])
            source["settings"].pop("restore_token", None)
            for flt in source.get("filters", []):
                flt["id"] = config.new_id()
            self.cfg["sources"].append(source)
        self._place(source, self.clipboard)

    def _rename_source_to(self, sid, name):
        """Saves a source's new name from the inline editor."""
        source = self.source_of(self._find(sid))
        if source is not None and name.strip():
            source["name"] = name.strip()
            QtCore.QTimer.singleShot(0, lambda: self.refresh_sources(select=sid))
            self.schedule_save()

    def _rename_source(self, sid=None):
        """Starts renaming the source in the list, or asks for the name in a dialog."""
        sid = sid or self._current_source()
        source = self.source_of(self._find(sid))
        if source is None:
            return
        for row in range(self.source_list.count()):
            entry = self.source_list.item(row)
            if entry.data(ID_ROLE) == sid:
                self.source_list.setCurrentItem(entry)
                widget = self.source_list.itemWidget(entry)
                if widget is not None:
                    widget.name.start_edit()
                    return
        name, ok = QtWidgets.QInputDialog.getText(self, tr("Rename"), tr("Name:"), text=source["name"])
        if ok and name.strip():
            source["name"] = name.strip()
            self.refresh_sources()
            self.schedule_save()

    def _remove_source(self, sid=None):
        """Removes the item from the current scene. The source is only removed if no scene uses it any more."""
        sid = sid or self._current_source()
        item = self._find(sid)
        if item is None:
            return
        self.scene_items().remove(item)
        self._drop_unused({item["source"]})
        self.engine.apply_layout()
        self.refresh_sources()
        self.schedule_save()

    def _move_source(self, delta, sid=None):
        """Moves the item one place up or down in the stacking order."""
        sid = sid or self._current_source()
        source = self._find(sid)
        if source is not None:
            self._move_to(sid, self.scene_items().index(source) + delta)

    def _sources_dragged(self, *_args):
        """Applies the new source order once Qt has finished moving the row."""
        if self.updating:
            return
        QtCore.QTimer.singleShot(0, self._apply_drag_order)

    def _apply_drag_order(self):
        """Takes over the stacking order from the list. If the list got out of sync, it's rebuilt instead."""
        order = [self.source_list.item(row).data(ID_ROLE) for row in range(self.source_list.count())]
        items = self.scene_items()
        by_id = {source["id"]: source for source in items}
        if sorted(order) != sorted(by_id):
            self.refresh_sources()
            return
        items[:] = [by_id[sid] for sid in order]
        self.engine.apply_layout()
        self.refresh_sources(select=self._current_source())
        self.schedule_save()

    def _move_to(self, sid, target):
        """Moves the item to the position in the stacking order, 0 being the top."""
        items = self.scene_items()
        source = self._find(sid)
        if source is None:
            return
        index = items.index(source)
        target = max(0, min(len(items) - 1, target))
        items.insert(target, items.pop(index))
        self.engine.apply_layout()
        self.refresh_sources(select=sid)
        self.schedule_save()

    def _properties(self, sid):
        """Opens the source's properties. Cancelling restores the old settings.
        If the source has to be rebuilt, its items are refitted to the new size once it's known.
        """
        source = self.source_of(self._find(sid))
        if source is None:
            return
        if is_audio(source):
            self._audio_properties(source["id"])
            return
        backup = copy.deepcopy(source)
        dialog = SourceDialog(source, self.canvas_size(), self)
        if not dialog.exec():
            source.clear()
            source.update(backup)
            return
        if dialog.apply():
            natural = self.engine.sizes.get(source["id"])
            for item in self.engine.items_of(source["id"]):
                if source["type"] in ("image", "webcam") or natural is None:
                    item["refit"] = True
                else:
                    item["refit"] = list(natural)
            self.engine.rebuild_source(source)
        self.refresh_sources(select=sid)
        self.schedule_save()

    def _transform(self, sid):
        """Opens the transform dialog for exact position, size and rotation."""
        item = self._find(sid)
        source = self.source_of(item)
        if source is None:
            return
        dialog = TransformDialog(item, source["name"], self.canvas_size(), self)
        dialog.changed.connect(self._on_transformed)
        dialog.exec()
        self.engine.apply_layout()
        self.preview.update()
        self.schedule_save()

    def _rotate(self, item, degrees):
        """Rotates the item around its center. A quarter turn swaps width and height."""
        centre_x, centre_y = item["x"] + item["w"] / 2, item["y"] + item["h"] / 2
        if degrees % 180:
            item["w"], item["h"] = item["h"], item["w"]
        item["x"] = int(round(centre_x - item["w"] / 2))
        item["y"] = int(round(centre_y - item["h"] / 2))
        item["rotation"] = (int(item.get("rotation", 0)) + degrees) % 360
        self.engine.apply_layout()
        self.preview.update()
        self.schedule_save()

    def _mirror(self, item):
        """Mirrors the item horizontally, or back."""
        item["flip"] = not item.get("flip")
        self.engine.apply_layout()
        self.schedule_save()

    def _filters(self, sid):
        """Opens the filters of the source. Audio sources have none."""
        source = self.source_of(self._find(sid))
        if source is None or is_audio(source):
            return
        dialog = FiltersDialog(source, self.engine, self)
        dialog.changed.connect(self.schedule_save)
        dialog.exec()
        self._update_context()
        self.schedule_save()

    def _set_visible(self, sid, visible):
        """Shows or hides the item."""
        source = self._find(sid)
        if source is not None:
            source["visible"] = visible
            self.engine.apply_layout()
            self.preview.update()
            self.schedule_save()

    def set_item_visible(self, sid, visible):
        """Shows or hides the item like a click on its eye, e.g. from orbit ctl."""
        for row in range(self.source_list.count()):
            item = self.source_list.item(row)
            if item.data(ID_ROLE) == sid:
                self.source_list.itemWidget(item).eye.setChecked(visible)

    def _set_locked(self, sid, locked):
        """Locks the item's position and size in the preview, or unlocks it."""
        source = self._find(sid)
        if source is not None:
            source["locked"] = locked
            self.preview.update()
            self.schedule_save()

    def _source_selected(self, current, _previous):
        """Highlights the item selected in the list in the preview too."""
        if not self.updating:
            self.preview.select(current.data(ID_ROLE) if current else None)
        self._update_context()

    def _select_in_list(self, sid):
        """Selects the item clicked in the preview in the list too."""
        self.updating = True
        self.source_list.setCurrentItem(None)
        for row in range(self.source_list.count()):
            item = self.source_list.item(row)
            if item.data(ID_ROLE) == sid:
                self.source_list.setCurrentItem(item)
        self.updating = False
        self._update_context()

    def _on_transformed(self, *_args):
        """Applies an item's new position or size to the pipeline and saves."""
        self.engine.apply_layout()
        self.preview.update()
        self.schedule_save()

    def _natural(self, item):
        """The source's natural size, swapped if the item is turned sideways.
        The item's current size if the source's size isn't known yet.
        """
        natural = self.engine.sizes.get(item["source"])
        if natural is None:
            return item["w"], item["h"]
        if int(item.get("rotation", 0)) % 180:
            return natural[1], natural[0]
        return natural

    def _fit(self, source, mode):
        """Fits the item to the canvas.

        Args:
            source: The scene item.
            mode: fit (keep aspect ratio), stretch, center, or reset to the natural size.
        """
        width, height = self.canvas_size()
        natural = self._natural(source)
        if not natural[0] or not natural[1]:
            return
        if mode == "stretch":
            source.update(x=0, y=0, w=width, h=height)
        elif mode == "fit":
            scale = min(width / natural[0], height / natural[1])
            w, h = int(natural[0] * scale), int(natural[1] * scale)
            source.update(x=(width - w) // 2, y=(height - h) // 2, w=w, h=h)
        elif mode == "reset":
            source.update(x=0, y=0, w=natural[0], h=natural[1])
        elif mode == "center":
            source.update(x=(width - source["w"]) // 2, y=(height - source["h"]) // 2)
        self.engine.apply_layout()
        self.preview.update()
        self.schedule_save()

    def _context_menu(self, sid, position):
        """The menu for a source in the preview or list: transform, order, edit, copy and paste, add.
        Locked items and audio sources can't be transformed.
        """
        menu = QtWidgets.QMenu(self)
        item = self._find(sid)
        source = self.source_of(item)
        audio_source = is_audio(source)
        if source is not None:
            transform = menu.addMenu(tr("Transform"))
            transform.setEnabled(not item.get("locked") and not audio_source)
            transform.addAction(tr("Edit transform …"), lambda: self._transform(sid))
            transform.addSeparator()
            transform.addAction(tr("Fit to screen"), lambda: self._fit(item, "fit"))
            transform.addAction(tr("Stretch to screen"), lambda: self._fit(item, "stretch"))
            transform.addAction(tr("Center"), lambda: self._fit(item, "center"))
            transform.addAction(tr("Reset size"), lambda: self._fit(item, "reset"))
            transform.addSeparator()
            transform.addAction(tr("Rotate 90° right"), lambda: self._rotate(item, 90))
            transform.addAction(tr("Rotate 90° left"), lambda: self._rotate(item, 270))
            transform.addAction(tr("Rotate 180°"), lambda: self._rotate(item, 180))
            transform.addAction(tr("Mirror horizontally"), lambda: self._mirror(item))
            order = menu.addMenu(tr("Order"))
            order.addAction(tr("Move to top"), lambda: self._move_to(sid, 0))
            order.addAction(tr("Move to bottom"), lambda: self._move_to(sid, len(self.scene_items()) - 1))
            if source["type"] == "browser":
                menu.addAction(icon("refresh"), tr("Reload"), lambda: self.engine.reload_browser(source["id"]))
            menu.addSeparator()
            menu.addAction(tr("Rename …"), lambda: self._rename_source(sid))
            menu.addAction(tr("Copy"), lambda: self._copy_source(sid))
            menu.addAction(icon("filter"), tr("Filters …"), lambda: self._filters(sid)).setEnabled(not audio_source)
            menu.addAction(icon("gear"), tr("Properties …"), lambda: self._properties(sid))
            menu.addAction(icon("trash"), tr("Remove"), lambda: self._remove_source(sid))
            menu.addSeparator()
        paste = menu.addAction(tr("Paste (reference)"), lambda: self._paste_source(False))
        paste_copy = menu.addAction(tr("Paste (duplicate)"), lambda: self._paste_source(True))
        for action in (paste, paste_copy):
            action.setEnabled(self.clipboard is not None and self.engine.find_source(
                self.clipboard["source"]) is not None)
        menu.addMenu(self.add_menu).setText(tr("Add source"))
        menu.exec(position)

    def _size_from(self, item, width, height):
        """Sets the item's size to the source's size, scaled down to fit the canvas if it's bigger."""
        if int(item.get("rotation", 0)) % 180:
            width, height = height, width
        canvas_w, canvas_h = self.canvas_size()
        scale = min(1.0, canvas_w / width, canvas_h / height)
        item["w"] = int(round(width * scale))
        item["h"] = int(round(height * scale))

    def _on_source_size(self, sid, width, height):
        """Sizes new items once their source's size is known, and refits items after the source changed:
        to the same scale as before, or to the new aspect ratio.
        """
        if width <= 0 or height <= 0:
            return
        changed = False
        for item in self.engine.items_of(sid):
            refit = item.pop("refit", None)
            rotated = int(item.get("rotation", 0)) % 180
            natural_w, natural_h = (height, width) if rotated else (width, height)
            if item["w"] <= 0 or item["h"] <= 0:
                self._size_from(item, width, height)
            elif isinstance(refit, list) and refit[0] > 0:
                old_w = refit[1] if rotated else refit[0]
                scale = item["w"] / old_w
                item["w"] = int(round(natural_w * scale))
                item["h"] = int(round(natural_h * scale))
            elif refit:
                item["h"] = int(round(item["w"] * natural_h / natural_w))
            else:
                continue
            changed = True
        if changed:
            self.engine.apply_layout()
            self.preview.update()
            self.schedule_save()

    def _on_source_failed(self, sid, message):
        source = self.engine.find_source(sid)
        name = source["name"] if source else sid
        self.statusBar().showMessage(tr("Source “{name}”: {error}", name=name, error=message), 15000)

    def _on_audio_failed(self, cid, message):
        channel = self._channel(cid)
        name = channel_title(channel) if channel else cid
        self.statusBar().showMessage(tr("Audio “{name}”: {error}", name=name, error=message), 15000)

    def _on_audio_recovered(self, cid):
        channel = self._channel(cid)
        name = channel_title(channel) if channel else cid
        self.statusBar().showMessage(tr("Audio “{name}” is connected again", name=name), 15000)

    def _on_renderer_fallback(self, message):
        self.statusBar().showMessage(tr("GPU renderer unavailable, using the CPU until Orbit restarts: {error}",
                                        error=message), 60000)

    def _shortcut_channels(self):
        """The audio channels with a shortcut, by shortcut ID: the global audio and the audio sources
        of every scene. The microphone and desktop audio keep fixed IDs, so their keys survive
        when the channel is replaced.
        """
        channels = [*self.cfg["audio"], *(source for source in self.cfg["sources"] if is_audio(source))]
        result = {}
        for sid, cid, kind in (("toggle-mic", "mic", "input"), ("toggle-desktop", "desktop", "output")):
            channel = next((c for c in channels if c["id"] == cid), None)
            channel = channel or next((c for c in self.cfg["audio"] if c["kind"] == kind), None)
            if channel is not None:
                result[sid] = channel
        taken = {channel["id"] for channel in result.values()}
        result.update({f"mute-{c['id']}": c for c in channels if c["id"] not in taken})
        return result

    def shortcut_list(self):
        """The global shortcuts with their description and suggested keys, empty if there is no suggestion."""
        items = [
            ("toggle-stream", tr("Start/stop streaming"), "CTRL+SHIFT+F9"),
            ("toggle-record", tr("Start/stop recording"), "CTRL+SHIFT+F10"),
        ]
        triggers = {"toggle-mic": "CTRL+SHIFT+M", "toggle-desktop": "CTRL+SHIFT+D"}
        for sid, channel in self._shortcut_channels().items():
            items.append((sid, tr("Mute/unmute {name}", name=channel_title(channel)), triggers.get(sid, "")))
        for n in range(1, 10):
            items.append((f"scene-{n}", tr("Switch to scene {n}", n=n), f"CTRL+ALT+{n}"))
        return items

    def _refresh_shortcuts(self):
        """Registers the shortcuts again if audio channels were added, removed or renamed since.
        Only done when the settings open, because the desktop may ask to confirm new shortcuts.
        """
        if self.shortcuts is not None and self.shortcuts.shortcuts != self.shortcut_list():
            self._start_shortcuts()

    def _start_shortcuts(self, portal=False):
        """Registers the global shortcuts: with KDE's own service, where Orbit can set the keys itself,
        or on other desktops with the portal.
        """
        if self.shortcuts is not None:
            self.shortcuts.close()
        self.shortcuts_bound = None
        self.shortcuts_error = ""
        backend = KdeShortcuts if kde_shortcuts_available() and not portal else GlobalShortcuts
        self.shortcuts = backend(self.shortcut_list(), self._on_shortcut, self._on_shortcuts_bound,
                                 self._on_shortcuts_failed)
        self.shortcuts.start()
        self.shortcutsChanged.emit()

    def _on_shortcuts_bound(self, bound):
        if self.shortcuts_bound is None:
            self.statusBar().showMessage(tr("Global shortcuts active ({n})", n=sum(map(bool, bound.values()))), 8000)
        self.shortcuts_bound = bound
        self.shortcutsChanged.emit()

    def _on_shortcuts_failed(self, client, message, _cancelled):
        if isinstance(client, KdeShortcuts):
            self._start_shortcuts(portal=True)
            return
        self.shortcuts = None
        self.shortcuts_bound = None
        self.shortcuts_error = message
        self.statusBar().showMessage(tr("Global shortcuts: {error}", error=message), 15000)
        self.shortcutsChanged.emit()

    def set_shortcuts_enabled(self, enabled):
        """Turns the global shortcuts on or off."""
        self.cfg["hotkeys"]["enabled"] = enabled
        self.schedule_save()
        if enabled:
            self._start_shortcuts()
            return
        if self.shortcuts is not None:
            self.shortcuts.close()
            self.shortcuts = None
        self.shortcuts_bound = None
        self.shortcuts_error = ""
        self.shortcutsChanged.emit()

    def shortcuts_editable(self):
        """Whether the keys are set in Orbit, rather than in the desktop's own dialog."""
        if self.shortcuts is None:
            return kde_shortcuts_available()
        return isinstance(self.shortcuts, KdeShortcuts)

    def set_shortcut_key(self, sid, key):
        """Changes a shortcut's key, or removes it with None. Returns an error message, or None if it worked."""
        if not isinstance(self.shortcuts, KdeShortcuts):
            return None
        try:
            user = self.shortcuts.conflict(sid, key) if key is not None else None
            if user:
                return tr("{key} is already used by: {name}", key=key_text(key), name=user)
            self.shortcuts.set_key(sid, key)
        except GLib.Error as error:
            return tr("Global shortcuts: {error}", error=error.message)
        return None

    def configure_shortcuts(self):
        """Opens the desktop's dialog to change the shortcut keys. Desktops whose portal can't do that
        get the KDE system settings, or an explanation where to change the keys.
        """
        if self.shortcuts is not None and self.shortcuts.configure():
            return
        settings = shutil.which("systemsettings")
        if settings:
            subprocess.Popen([settings, "kcm_keys"], env=updater.clean_environment(os.environ),
                             start_new_session=True)
            return
        QtWidgets.QMessageBox.information(
            self, tr("Global shortcuts"),
            tr("Change the keys in the system settings under Keyboard → Shortcuts → Orbit."))

    def _on_shortcut(self, sid):
        """Runs a pressed global shortcut: stream, record, mute an audio channel or switch scene."""
        if self.shortcut_recorder is not None:
            self.shortcut_recorder(sid)
            return
        if sid == "toggle-stream":
            self._toggle_output("stream")
        elif sid == "toggle-record":
            self._toggle_output("record")
        elif sid.startswith("scene-"):
            index = int(sid.split("-", 1)[1]) - 1
            if 0 <= index < len(self.cfg["scenes"]):
                self.scene_list.setCurrentRow(index)
        else:
            channel = self._shortcut_channels().get(sid)
            if channel is not None:
                self.set_channel_mute(channel["id"], not channel.get("muted"))

    def _set_gain(self, cid, gain):
        channel = self._channel(cid)
        if channel is not None:
            channel["gain"] = gain
        self.engine.set_gain(cid, gain)
        self.schedule_save()

    def _set_mute(self, cid, muted):
        channel = self._channel(cid)
        if channel is not None:
            channel["muted"] = muted
        self.engine.set_mute(cid, muted)
        self.schedule_save()

    def set_channel_mute(self, cid, muted):
        """Mutes or unmutes a channel and updates its strip, e.g. from orbit ctl."""
        self._set_mute(cid, muted)
        strip = self.mixer.strips.get(cid)
        if strip is not None:
            strip.refresh_state()

    def set_channel_gain(self, cid, gain):
        """Sets a channel's volume and updates its strip, e.g. from orbit ctl."""
        self._set_gain(cid, gain)
        strip = self.mixer.strips.get(cid)
        if strip is not None:
            strip.refresh_state()

    def switch_scene_to(self, index, cut=False):
        """Switches to the scene, with the chosen transition or as a cut, e.g. from orbit ctl."""
        if index == self.cfg["current_scene"]:
            return
        self.updating = True
        self.scene_list.setCurrentRow(index)
        self.updating = False
        transition = self.cfg["transition"]
        kind, duration = ("cut", 0) if cut else (transition["kind"], int(transition["duration"]))
        self.engine.transition_to(index, kind, duration)
        self.refresh_sources()
        self.schedule_save()

    def _channel(self, cid):
        """The global audio channel or audio source with this ID, or None."""
        channel = next((channel for channel in self.cfg["audio"] if channel["id"] == cid), None)
        if channel is None:
            source = self.engine.find_source(cid)
            if is_audio(source):
                return source
        return channel

    def _is_global(self, cid):
        """Whether the channel is global audio, heard in every scene."""
        return any(channel["id"] == cid for channel in self.cfg["audio"])

    def _add_audio(self, kind):
        """Adds a global audio channel after picking its device."""
        channel = {"id": config.new_id(), "kind": kind, "name": "", "device": "", "gain": 0.0, "muted": False}
        dialog = AudioChannelDialog(channel, self)
        if not dialog.exec():
            return
        dialog.apply()
        self.cfg["audio"].append(channel)
        self.engine.add_audio(channel)
        self.refresh_mixer()
        self.schedule_save()

    def _audio_properties(self, cid):
        """Opens the properties of an audio channel or source and rebuilds it if its device changed."""
        channel = self._channel(cid)
        if channel is None:
            return
        dialog = AudioChannelDialog(channel, self)
        if not dialog.exec():
            return
        if dialog.apply():
            self.engine.rebuild_audio(channel)
            self.engine.apply_layout()
        if cid in self.mixer.strips:
            self.mixer.strips[cid].refresh()
        if not self._is_global(cid):
            self.refresh_sources()
        self.schedule_save()

    def _remove_audio(self, cid):
        """Removes an audio source from the current scene, or a global channel for good."""
        channel = self._channel(cid)
        if channel is None:
            return
        if not self._is_global(cid):
            items = [item for item in self.scene_items() if item["source"] == cid]
            for item in items:
                self.scene_items().remove(item)
            self._drop_unused({cid})
            self.engine.apply_layout()
            self.refresh_sources()
            self.schedule_save()
            return
        self.cfg["audio"].remove(channel)
        self.engine.forget_audio(cid)
        self.refresh_mixer()
        self.schedule_save()

    def _toggle_output(self, kind):
        """Starts or stops streaming or recording and shows an error if starting fails."""
        if self.outputs[kind] is not None:
            self.stop_output(kind)
            return
        error = self.start_output(kind)
        if error:
            if kind == "stream" and not self.cfg["stream"]["key"]:
                QtWidgets.QMessageBox.information(self, tr("Stream"), error)
            else:
                QtWidgets.QMessageBox.warning(self, APP_TITLE, error)

    def stop_output(self, kind):
        """Stops streaming or recording. The button shows that it's stopping until the file is closed."""
        running = self.outputs[kind]
        if running is None:
            return
        button = self.record_button if kind == "record" else self.stream_button
        button.setEnabled(False)
        button.setText(tr("Stopping …"))
        running.stop()

    def start_output(self, kind):
        """Starts streaming or recording. Settings can't be changed while it runs.
        Returns an error message, or None if it started.
        """
        if self.outputs[kind] is not None:
            return None
        button = self.record_button if kind == "record" else self.stream_button
        if kind == "stream" and not self.cfg["stream"]["key"]:
            return tr("Enter a server and stream key in the settings first.")
        output = Output(kind, self.cfg, self.engine, self)
        output.failed.connect(lambda message, k=kind: self._output_failed(k, message))
        output.finished.connect(lambda k=kind: self._output_finished(k))
        try:
            output.start()
        except PipelineError as exc:
            return str(exc)
        output.started_monotonic = time.monotonic()
        self.outputs[kind] = output
        button.setText(tr("Stop Recording") if kind == "record" else tr("Stop Streaming"))
        self._set_active(button, True)
        self.settings_button.setEnabled(False)
        self._update_status()
        return None

    def _set_active(self, button, active):
        """Shows the button as active or not, e.g. red while recording."""
        button.setProperty("active", "true" if active else "false")
        button.style().unpolish(button)
        button.style().polish(button)
        name = button.property("icon_name")
        button.setIcon(icon(name, "white" if active else None))

    def _output_failed(self, kind, message):
        """Reports that streaming or recording stopped because of an error."""
        label = tr("Recording") if kind == "record" else tr("Stream")
        QtWidgets.QMessageBox.warning(self, label, tr("{what} stopped: {error}", what=label, error=message))

    def _output_finished(self, kind):
        """Resets the button after streaming or recording ended and shows where the recording was saved."""
        output = self.outputs[kind]
        self.outputs[kind] = None
        button = self.record_button if kind == "record" else self.stream_button
        button.setEnabled(True)
        self._set_active(button, False)
        button.setText(tr("Start Recording") if kind == "record" else tr("Start Streaming"))
        if kind == "record" and output is not None and output.path:
            self.statusBar().showMessage(tr("Recording saved: {path}", path=output.path), 15000)
        if not any(self.outputs.values()):
            self.settings_button.setEnabled(True)
        self._update_status()

    def _elapsed(self, output):
        """How long the output has been running, as hh:mm:ss."""
        seconds = int(time.monotonic() - output.started_monotonic)
        return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"

    def _update_status(self):
        """Updates the status bar: live and recording time, CPU usage and the actual frame rate."""
        stream, record = self.outputs["stream"], self.outputs["record"]
        self.live_label.setText(f"● LIVE {self._elapsed(stream)}" if stream else "")
        self.live_label.setVisible(stream is not None)
        self.rec_label.setText(f"● REC {self._elapsed(record)}" if record else "")
        self.rec_label.setVisible(record is not None)
        now = time.monotonic()
        last_time, last_frames = self.last_frames
        fps = (self.engine.frames - last_frames) / max(0.001, now - last_time)
        self.last_frames = (now, self.engine.frames)
        self.cpu_label.setText(tr("CPU: {value} %", value=f"{self.cpu.percent():.1f}"))
        self.fps_label.setText(f"{fps:.2f} / {self.cfg['video']['fps']:.2f} FPS")

    def _open_settings(self):
        """Opens the settings and applies them. Restarts the pipeline if the canvas or renderer changed."""
        self._refresh_shortcuts()
        dialog = SettingsDialog(self.cfg, self)
        dialog.finished.connect(dialog.deleteLater)
        if not dialog.exec():
            return
        restart = dialog.apply()
        for cid in dialog.apply_audio():
            channel = self._channel(cid)
            if channel is not None and self._is_global(cid):
                self.engine.rebuild_audio(channel)
            else:
                self.engine.forget_audio(cid)
        self.engine.apply_layout()
        self.refresh_mixer()
        self.save_now()
        if restart:
            self.engine.force_cpu = False
            try:
                self.engine.restart()
            except PipelineError as exc:
                QtWidgets.QMessageBox.critical(self, APP_TITLE, str(exc))
            self.preview._request_size()
            self.preview.update()

    def _export_scenes(self):
        """Exports the scenes and sources as a file, see config.export_scenes()."""
        default = Path.home() / f"Orbit-{tr('Scenes')}-{time.strftime('%Y-%m-%d')}.json"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, tr("Export scenes …"), str(default),
                                                        tr("Orbit scenes (*.json)"))
        if not path:
            return
        if not path.lower().endswith(".json"):
            path += ".json"
        try:
            config.export_scenes(self.cfg, path)
        except OSError as exc:
            QtWidgets.QMessageBox.warning(self, tr("Export scenes …"), str(exc))
            return
        self.statusBar().showMessage(tr("Scenes exported to {path}", path=path), 6000)

    def _fill_backup_menu(self):
        """Lists the config backups by date and why they were made."""
        self.backup_menu.clear()
        backups = config.list_backups()
        reasons = {"start": tr("start"), "import": tr("before import")}
        for path in backups:
            parts = path.stem.split("_")
            reason = reasons.get(parts[3].split("-")[0], "") if len(parts) > 3 else ""
            stamp = time.strftime("%d.%m.%Y %H:%M:%S", time.localtime(path.stat().st_mtime))
            label = f"{stamp} · {reason}" if reason else stamp
            self.backup_menu.addAction(label, lambda p=path, t=label: self._import_scenes(p, t))
        if not backups:
            self.backup_menu.addAction(tr("No backups yet")).setEnabled(False)
        self.backup_menu.addSeparator()
        self.backup_menu.addAction(tr("Open backup folder"), self._open_backups)

    def _open_backups(self):
        """Opens the backup folder in the file manager."""
        config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(config.BACKUP_DIR)))

    def _import_scenes(self, path=None, title=None):
        """Imports scenes from a file or a backup and asks whether to replace or add them.
        The current state is backed up first.

        Args:
            path: The file, or None to ask for one.
            title: The backup's label, when restoring a backup.
        """
        if path is None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, tr("Import scenes …"), str(Path.home()),
                                                            tr("Orbit scenes (*.json)"))
            if not path:
                return
        try:
            collection = config.read_scenes(path)
        except ValueError:
            QtWidgets.QMessageBox.warning(self, tr("Import scenes …"), tr("This file contains no Orbit scenes."))
            return
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle(tr("Restore backup") if title else tr("Import scenes …"))
        box.setIcon(QtWidgets.QMessageBox.Icon.Question)
        box.setText(tr("{scenes} scenes with {sources} sources", scenes=len(collection["scenes"]),
                       sources=len(collection["sources"])) + (f" · {title}" if title else ""))
        box.setInformativeText(tr("Replace your current scenes or add these scenes to them? "
                                  "Your current state is backed up first."))
        replace = box.addButton(tr("Replace scenes"), QtWidgets.QMessageBox.ButtonRole.DestructiveRole)
        add = box.addButton(tr("Add scenes"), QtWidgets.QMessageBox.ButtonRole.AcceptRole)
        box.addButton(tr("Cancel"), QtWidgets.QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(add)
        box.exec()
        clicked = box.clickedButton()
        if clicked not in (replace, add):
            return
        self.save_now()
        config.backup("import")
        if clicked is replace:
            for source_id in [source["id"] for source in self.cfg["sources"]]:
                self.engine.remove_source(source_id)
            config.replace_scenes(self.cfg, collection)
            sources = self.cfg["sources"]
        else:
            known = {source["id"] for source in self.cfg["sources"]}
            config.merge_scenes(self.cfg, collection)
            sources = [source for source in self.cfg["sources"] if source["id"] not in known]
        for source in sources:
            self.engine.sync_source(source["id"])
        self.engine.apply_layout()
        self.updating = True
        self.refresh_scenes()
        self.updating = False
        self.refresh_sources()
        self.save_now()
        self.statusBar().showMessage(tr("Scenes imported"), 5000)

    def _show_recordings(self):
        """Opens the recording folder in the file manager."""
        folder = Path(self.cfg["recording"]["path"]).expanduser()
        folder.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))

    def _reset_layout(self):
        """Puts all docks back to the default layout."""
        for dock in self._all_docks():
            dock.setFloating(False)
        self.restoreState(self.default_state)
        for dock in self.docks.values():
            dock.show()
        self._apply_dock_limits()

    def _about(self):
        QtWidgets.QMessageBox.about(
            self, tr("About {app}", app=APP_TITLE),
            f"<h3>{APP_TITLE} {__version__}</h3>"
            f"<p>{tr('Scenes, screen capture, browser overlays, recording and streaming for Linux.')}</p>"
            f'<p><a href="{REPO_URL}">{REPO_URL}</a></p>'
            f"<p>{tr('Unofficial project, not affiliated with OBS Studio.')}</p>")

    def show_location(self):
        """Shows the AppImage or install folder in the file manager, or its path if that doesn't work."""
        path = install_path()
        if not reveal(path):
            QtWidgets.QMessageBox.information(self, APP_TITLE, str(path))

    def set_theme(self, name):
        self.cfg["theme"] = name
        self.restyle()
        self.schedule_save()

    def set_accent(self, name):
        self.cfg["accent"] = name
        self.restyle()
        self.schedule_save()

    def _on_color_scheme(self, _scheme):
        """Follows the system's light or dark mode when the theme is set to system."""
        if self.cfg["theme"] == "system":
            self.restyle()

    def restyle(self):
        """Applies the theme and redraws all icons in its colors."""
        apply_theme(QtWidgets.QApplication.instance(), self.cfg["theme"], self.cfg["accent"])
        for widget in self.findChildren(QtWidgets.QAbstractButton):
            name = widget.property("icon_name")
            if name:
                active = widget.property("active") == "true"
                widget.setIcon(icon(name, "white" if active else None))
        for action in self.findChildren(QtGui.QAction):
            name = action.property("icon_name")
            if name:
                action.setIcon(icon(name))
        self._fill_add_menu()
        self.mixer.restyle()
        self.refresh_sources()
        self.preview.update()

    def set_language(self, code):
        """Saves the language and offers to restart. Not possible while streaming or recording."""
        if code == self.cfg["language"]:
            return
        self.cfg["language"] = code
        self.save_now()
        answer = QtWidgets.QMessageBox.question(
            self, APP_TITLE, tr("The language will change after a restart. Restart now?"))
        if answer == QtWidgets.QMessageBox.StandardButton.Yes:
            if any(self.outputs.values()):
                QtWidgets.QMessageBox.information(self, APP_TITLE, tr("Stop streaming and recording first."))
                return
            self.restart_command = updater.relaunch_command()
            self.close()

    def closeEvent(self, event):
        """Asks before quitting while streaming or recording, then stops them so the file is closed properly.
        Ends the screen sharing sessions and saves.
        """
        if any(self.outputs.values()):
            answer = QtWidgets.QMessageBox.question(
                self, APP_TITLE, tr("Streaming or recording is still running. Stop it and exit?"))
            if answer != QtWidgets.QMessageBox.StandardButton.Yes:
                self.restart_command = None
                event.ignore()
                return
        for output in list(self.outputs.values()):
            if output is not None:
                output.stop_blocking()
        if self.shortcuts is not None:
            self.shortcuts.close()
        self.engine.stop(close_portals=True)
        self.save_now()
        super().closeEvent(event)
