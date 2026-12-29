import html
import re
from urllib.parse import parse_qs, quote, urlencode

from PySide6 import QtCore, QtWidgets

from .. import browser, config
from ..i18n import tr

YOUTUBE_LIVE = re.compile(r"^https?://(?:www\.|m\.)?youtube\.com/(@[\w.\-]+|channel/UC[\w\-]+|c/[\w.\-]+)/live/?$",
                          re.IGNORECASE)
RETRY_MS = 60_000


def twitch_name(channel):
    """The Twitch channel name from a name, @name or a Twitch link, URL-encoded."""
    text = channel.strip()
    match = re.search(r"twitch\.tv/(?:popout/|moderator/)?([\w]+)", text, re.IGNORECASE)
    if match:
        text = match.group(1)
    return quote(text.lstrip("@").lower())


def twitch_chat_url(channel, dark=True):
    """The popout chat of the Twitch channel, dark or light."""
    return f"https://www.twitch.tv/popout/{twitch_name(channel)}/chat" + ("?darkpopout" if dark else "?popout=")


def twitch_mod_url(channel):
    """The mod view of the Twitch channel."""
    return f"https://www.twitch.tv/moderator/{twitch_name(channel)}"


def youtube_live_url(channel):
    """The /live page of a YouTube channel, from @name, a channel ID or a link."""
    text = channel.strip()
    match = re.search(r"youtube\.com/(@[\w.\-]+|channel/UC[\w\-]+|c/[\w.\-]+)", text, re.IGNORECASE)
    if match:
        path = match.group(1)
    elif text.startswith("UC") and len(text) == 24:
        path = f"channel/{text}"
    else:
        path = "@" + text.lstrip("@")
    return f"https://www.youtube.com/{path}/live"


def is_youtube_live(url):
    """Whether the URL is a YouTube channel's /live page, which the dock turns into its chat."""
    return bool(YOUTUBE_LIVE.match(url.strip()))


def youtube_chat_url(video_id, dark=True):
    """The popout chat of a YouTube live video."""
    query = {"is_popout": "1", "v": video_id}
    if dark:
        query["dark_theme"] = "1"
    return "https://www.youtube.com/live_chat?" + urlencode(query)


def video_id(url):
    """The video ID of a YouTube watch URL, or an empty string."""
    if url.host().lower().endswith("youtube.com") and url.path() == "/watch":
        values = parse_qs(url.query()).get("v")
        return values[0] if values else ""
    return ""


def login_url(url):
    """The login page for Twitch or YouTube URLs, or an empty string for other pages."""
    if "twitch.tv" in url:
        return "https://www.twitch.tv/login"
    if "youtube.com" in url:
        return "https://accounts.google.com/ServiceLogin?" + urlencode(
            {"service": "youtube", "continue": "https://www.youtube.com/"})
    return ""


class BrowserDock(QtWidgets.QDockWidget):
    def __init__(self, entry, parent=None, dark=True):
        super().__init__(entry["title"], parent)
        self.entry = entry
        self.url = entry["url"]
        self.dark = dark
        self.setObjectName(f"browser-{entry['id']}")
        self.setMinimumWidth(240)
        self.view = browser.dock_view("", self)
        self.view.setContextMenuPolicy(QtCore.Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)
        self.view.urlChanged.connect(self._url_changed)
        self.view.loadFinished.connect(self._loaded)
        self.retry = QtCore.QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.setInterval(RETRY_MS)
        self.retry.timeout.connect(self.home)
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
        self.home()

    def youtube(self):
        """Whether this dock shows a YouTube channel's chat."""
        return is_youtube_live(self.url)

    def home(self):
        """Loads the dock's start page again."""
        self.retry.stop()
        self.view.setUrl(browser.resolve_url(self.url))

    def update_entry(self, entry):
        """Applies a changed title or URL."""
        self.entry = entry
        self.setWindowTitle(entry["title"])
        if entry["url"] != self.url:
            self.url = entry["url"]
            self.home()

    def _url_changed(self, url):
        """When the /live page redirects to the running video, switches to its chat."""
        if not self.youtube():
            return
        found = video_id(url)
        if found:
            self.view.setUrl(QtCore.QUrl(youtube_chat_url(found, self.dark)))

    def _loaded(self, _ok):
        """Asks a loaded YouTube page whether it's a live broadcast and for its canonical URL.
        YouTube doesn't always redirect /live to the video.
        """
        if not self.youtube():
            return
        url = self.view.url()
        host = url.host().lower()
        if browser.is_login(url) or video_id(url) or url.path().startswith("/live_chat"):
            return
        if host.endswith("youtube.com"):
            self.view.page().runJavaScript(
                "(function(){var l=document.querySelector('link[rel=canonical]');"
                "var m=document.querySelector('meta[itemprop=isLiveBroadcast]');"
                "return (l?l.href:'')+'|'+(m?'1':'');})()", 0, self._canonical)

    def _canonical(self, result):
        """Opens the chat if the page is a live broadcast, otherwise shows the offline note."""
        if not self.youtube():
            return
        href, _, live = str(result or "").partition("|")
        found = video_id(QtCore.QUrl(href)) if href else ""
        if found and live:
            self.view.setUrl(QtCore.QUrl(youtube_chat_url(found, self.dark)))
        else:
            self._show_offline()

    def _show_offline(self):
        """Shows that the channel isn't live and checks again in a minute."""
        title = html.escape(tr("No live stream right now"))
        text = html.escape(tr("The chat appears as soon as the channel is live or has a scheduled stream. "
                              "TuxStudio checks again every minute, or use Reload in the right-click menu."))
        colors = ("#18181b", "#efeff1", "#adadb8") if self.dark else ("#ffffff", "#0e0e10", "#53535f")
        self.view.setHtml(
            f"<html><body style='background:{colors[0]};color:{colors[1]};font-family:sans-serif;"
            f"padding:24px'><h3>{title}</h3><p style='color:{colors[2]}'>{text}</p></body></html>")
        self.retry.start()

    def _login(self):
        """Opens the login page in the dock. The login is kept in the browser profile."""
        target = login_url(self.url)
        if target:
            self.retry.stop()
            self.view.setUrl(QtCore.QUrl(target))

    def _menu(self, position):
        """Right-click menu: back, reload, start page and log in."""
        menu = QtWidgets.QMenu(self)
        menu.addAction(tr("Back"), self.view.back).setEnabled(self.view.history().canGoBack())
        menu.addAction(tr("Reload"), self.home if self.youtube() else self.view.reload)
        menu.addAction(tr("Open start page"), self.home)
        if login_url(self.url):
            menu.addSeparator()
            menu.addAction(tr("Log in …"), self._login)
        menu.exec(self.view.mapToGlobal(position))


class BrowserDocksDialog(QtWidgets.QDialog):
    def __init__(self, entries, dark=True, parent=None):
        super().__init__(parent)
        self.dark = dark
        self.setWindowTitle(tr("Browser docks"))
        self.setWindowFlag(QtCore.Qt.WindowType.WindowMaximizeButtonHint, False)
        self.resize(680, 360)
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
        twitch = QtWidgets.QPushButton(tr("Twitch …"))
        twitch_menu = QtWidgets.QMenu(twitch)
        twitch_menu.addAction(tr("Twitch chat"), self._add_twitch_chat)
        twitch_menu.addAction(tr("Twitch mod view"), self._add_twitch_mod)
        twitch.setMenu(twitch_menu)
        youtube = QtWidgets.QPushButton(tr("YouTube chat …"))
        youtube.clicked.connect(self._add_youtube)
        add = QtWidgets.QPushButton(tr("Other page"))
        add.clicked.connect(self._add_empty)
        remove = QtWidgets.QPushButton(tr("Remove"))
        remove.clicked.connect(self._remove)
        for button in (twitch, youtube, add, remove):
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
        """Adds an entry to the table, with a new ID if it doesn't have one. Returns its row."""
        row = self.table.rowCount()
        self.table.insertRow(row)
        title_item = QtWidgets.QTableWidgetItem(title)
        title_item.setData(QtCore.Qt.ItemDataRole.UserRole, entry_id or config.new_id())
        self.table.setItem(row, 0, title_item)
        self.table.setItem(row, 1, QtWidgets.QTableWidgetItem(url))
        return row

    def _add_empty(self):
        """Adds an entry for any page and starts editing its URL."""
        row = self._add_row(tr("Browser"), "https://")
        self.table.setCurrentCell(row, 1)
        self.table.editItem(self.table.item(row, 1))

    def _ask(self, title, label):
        """Asks for a text. Returns it trimmed, or an empty string if cancelled."""
        text, ok = QtWidgets.QInputDialog.getText(self, title, label)
        return text.strip() if ok else ""

    def _add_twitch_chat(self):
        channel = self._ask(tr("Twitch chat"), tr("Twitch channel:"))
        if channel:
            self._add_row(tr("Twitch chat"), twitch_chat_url(channel, self.dark))

    def _add_twitch_mod(self):
        channel = self._ask(tr("Twitch mod view"), tr("Twitch channel:"))
        if channel:
            self._add_row(tr("Twitch mod view"), twitch_mod_url(channel))

    def _add_youtube(self):
        channel = self._ask(tr("YouTube chat …"), tr("YouTube channel (@name, channel ID or link):"))
        if channel:
            self._add_row(tr("YouTube chat"), youtube_live_url(channel))

    def _remove(self):
        """Removes the selected entries."""
        rows = sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True)
        for row in rows:
            self.table.removeRow(row)

    def entries(self):
        """The docks from the table. Entries without a URL are dropped, a missing title becomes the URL.

        Returns:
            A list of dicts with id, title and url.
        """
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
