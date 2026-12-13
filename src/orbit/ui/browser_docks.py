from urllib.parse import quote

from PySide6 import QtCore, QtWidgets

from .. import browser, config
from ..i18n import tr


def twitch_chat_url(channel, dark=True):
    name = quote(channel.strip().lstrip("@").lower())
    return f"https://www.twitch.tv/popout/{name}/chat" + ("?darkpopout" if dark else "?popout=")


class BrowserDock(QtWidgets.QDockWidget):
    def __init__(self, entry, parent=None):
        super().__init__(entry["title"], parent)
        self.entry = entry
        self.url = entry["url"]
        self.setObjectName(f"browser-{entry['id']}")
        self.setMinimumWidth(240)
        self.view = browser.dock_view(entry["url"], self)
        self.view.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)
        outer = QtWidgets.QWidget()
        outer_layout = QtWidgets.QVBoxLayout(outer)
        outer_layout.setContentsMargins(6, 0, 6, 6)
        frame = QtWidgets.QFrame()
        frame.setObjectName("panel")
        frame_layout = QtWidgets.QVBoxLayout(frame)
        frame_layout.setContentsMargins(4, 4, 4, 4)
        frame_layout.addWidget(self.view)
        outer_layout.addWidget(frame)
        self.setWidget(outer)

    def update_entry(self, entry):
        self.entry = entry
        self.setWindowTitle(entry["title"])
        if entry["url"] != self.url:
            self.url = entry["url"]
            self.view.setUrl(browser.resolve_url(entry["url"]))

    def _menu(self, position):
        menu = QtWidgets.QMenu(self)
        menu.addAction(tr("Back"), self.view.back).setEnabled(self.view.history().canGoBack())
        menu.addAction(tr("Reload"), self.view.reload)
        menu.addAction(tr("Open start page"), lambda: self.view.setUrl(browser.resolve_url(self.url)))
        menu.exec(self.view.mapToGlobal(position))


class BrowserDocksDialog(QtWidgets.QDialog):
    def __init__(self, entries, dark=True, parent=None):
        super().__init__(parent)
        self.dark = dark
        self.setWindowTitle(tr("Browser docks"))
        self.setWindowFlag(QtCore.Qt.WindowType.WindowMaximizeButtonHint, False)
        self.resize(640, 340)
        layout = QtWidgets.QVBoxLayout(self)
        hint = QtWidgets.QLabel(tr("Every entry becomes its own dock, for example a stream chat, an activity feed "
                                   "or a dashboard. You can log in inside the dock, the login is kept."))
        hint.setObjectName("sub")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QtWidgets.QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels([tr("Title"), tr("URL")])
        self.table.horizontalHeader().setSectionResizeMode(0, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        self.table.setSelectionBehavior(QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(self.table, 1)
        for entry in entries:
            self._add_row(entry["title"], entry["url"], entry["id"])

        row = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton(tr("Add"))
        add.clicked.connect(self._add_empty)
        twitch = QtWidgets.QPushButton(tr("Add Twitch chat …"))
        twitch.clicked.connect(self._add_twitch)
        remove = QtWidgets.QPushButton(tr("Remove"))
        remove.clicked.connect(self._remove)
        for button in (add, twitch, remove):
            row.addWidget(button)
        row.addStretch()
        layout.addLayout(row)

        buttons = QtWidgets.QDialogButtonBox()
        ok = buttons.addButton(tr("OK"), QtWidgets.QDialogButtonBox.ButtonRole.AcceptRole)
        ok.setObjectName("primary")
        buttons.addButton(tr("Cancel"), QtWidgets.QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _add_row(self, title, url, entry_id=None):
        row = self.table.rowCount()
        self.table.insertRow(row)
        title_item = QtWidgets.QTableWidgetItem(title)
        title_item.setData(QtCore.Qt.ItemDataRole.UserRole, entry_id or config.new_id())
        self.table.setItem(row, 0, title_item)
        self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(url))
        return row

    def _add_empty(self):
        row = self._add_row(tr("Browser"), "https://")
        self.table.setCurrentCell(row, 1)
        self.table.editItem(self.table.item(row, 1))

    def _add_twitch(self):
        channel, ok = QtWidgets.QInputDialog.getText(self, tr("Add Twitch chat …"), tr("Twitch channel:"))
        if ok and channel.strip():
            self._add_row(tr("Twitch chat"), twitch_chat_url(channel, self.dark))

    def _remove(self):
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            self.table.removeRow(row)

    def entries(self):
        result = []
        for row in range(self.table.rowCount()):
            title_item, url_item = self.table.item(row, 0), self.table.item(row, 1)
            url = url_item.text().strip() if url_item else ""
            if not url or url == "https://":
                continue
            title = (title_item.text().strip() if title_item else "") or url
            entry_id = title_item.data(QtCore.Qt.ItemDataRole.UserRole) if title_item else config.new_id()
            result.append({"id": entry_id, "title": title, "url": url})
        return result
