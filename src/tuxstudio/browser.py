from pathlib import Path

from PySide6.QtCore import QObject, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImage

from .constants import BROWSER_CSS, DATA_DIR
from .gst import Gst

try:
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile, QWebEngineScript, QWebEngineSettings
    from PySide6.QtWebEngineWidgets import QWebEngineView
except ImportError:
    QWebEngineView = None

_profile = None


def available():
    """Whether browser sources can be used, which needs QtWebEngine."""
    return QWebEngineView is not None


def profile():
    """The shared browser profile. It keeps cookies, so logins to Twitch or YouTube stay.
    The QtWebEngine part is removed from the user agent, because some sites block it.
    """
    global _profile
    if _profile is None:
        _profile = QWebEngineProfile("tuxstudio")
        storage = DATA_DIR / "browser"
        storage.mkdir(parents=True, exist_ok=True)
        _profile.setPersistentStoragePath(str(storage))
        _profile.setCachePath(str(storage / "cache"))
        _profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies)
        agent = _profile.httpUserAgent()
        _profile.setHttpUserAgent(" ".join(part for part in agent.split() if not part.startswith("QtWebEngine/")))
    return _profile


LOGIN_HOSTS = (
    "accounts.google.com",
    "accounts.youtube.com",
    "consent.youtube.com",
    "consent.google.com",
    "id.twitch.tv",
    "passport.twitch.tv",
)


def is_login(url):
    """Whether the URL is a Google, YouTube or Twitch login page."""
    host = url.host().lower()
    if any(host == name or host.endswith("." + name) for name in LOGIN_HOSTS):
        return True
    return host.endswith("twitch.tv") and url.path().startswith(("/login", "/signup", "/passport"))


class PopupPage(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.window = None
        self.page = _dock_page_class()(profile(), self)
        self.page.urlChanged.connect(self._route)
        self.page.windowCloseRequested.connect(self._close)

    def _route(self, url):
        """Decides where a popup goes: login pages open in their own window,
        anything else in the normal browser.
        """
        if self.window is not None or not url.isValid() or url.isEmpty():
            return
        if is_login(url):
            self.window = QWebEngineView()
            self.window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            self.window.setPage(self.page)
            self.window.setWindowTitle(url.host())
            self.window.resize(520, 720)
            self.window.destroyed.connect(self.deleteLater)
            self.window.show()
            return
        if url.scheme() in ("http", "https"):
            QDesktopServices.openUrl(url)
        self.deleteLater()

    def _close(self):
        """Closes the popup when the page asks for it."""
        if self.window is not None:
            self.window.close()
        else:
            self.deleteLater()


def _dock_page_class():
    """A page class whose popups go through PopupPage. Built lazily, because QtWebEngine may be missing."""
    class DockPage(QWebEnginePage):
        def createWindow(self, _type):
            return PopupPage(self.parent()).page

    return DockPage


def dock_view(url, parent=None):
    """A browser view for a dock, e.g. a Twitch chat, using the shared profile."""
    view = QWebEngineView(parent)
    page = _dock_page_class()(profile(), view)
    view.setPage(page)
    if url:
        view.setUrl(resolve_url(url))
    return view


def resolve_url(text):
    """Turns the text into a URL. Existing local paths become file URLs."""
    text = (text or "").strip()
    path = Path(text).expanduser()
    if text and not text.startswith(("http://", "https://", "file://")) and path.exists():
        return QUrl.fromLocalFile(str(path.resolve()))
    return QUrl.fromUserInput(text)


def _css_script(css):
    """A script that adds the CSS to every page once it's loaded, e.g. to make the background transparent."""
    script = QWebEngineScript()
    script.setName("tuxstudio-css")
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    script.setWorldId(QWebEngineScript.ScriptWorldId.ApplicationWorld)
    script.setRunsOnSubFrames(False)
    escaped = css.replace("\\", "\\\\").replace("`", "\\`")
    script.setSourceCode(
        "(function(){var s=document.createElement('style');s.id='tuxstudio-css';"
        f"s.textContent=`{escaped}`;(document.head||document.documentElement).appendChild(s);}})();"
    )
    return script


class BrowserFeed(QObject):
    def __init__(self, settings, appsrc, parent=None):
        super().__init__(parent)
        self.width = int(settings.get("width", 1920))
        self.height = int(settings.get("height", 1080))
        self.appsrc = appsrc
        self.view = QWebEngineView()
        page = QWebEnginePage(profile(), self.view)
        self.view.setPage(page)
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.PlaybackRequiresUserGesture, False)
        page.settings().setAttribute(QWebEngineSettings.WebAttribute.ShowScrollBars, False)
        page.setBackgroundColor(Qt.GlobalColor.transparent)
        page.setAudioMuted(bool(settings.get("muted")))
        css = BROWSER_CSS + "\n" + (settings.get("css") or "")
        page.scripts().insert(_css_script(css))
        self.view.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.view.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.view.resize(self.width, self.height)
        self.view.show()
        self.view.setUrl(resolve_url(settings.get("url", "")))
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(max(1, round(1000 / max(1, int(settings.get("fps", 30))))))
        self.timer.timeout.connect(self.push)
        self.timer.start()

    def reload(self):
        """Reloads the page."""
        self.view.reload()

    def push(self):
        """Grabs the page as an image and pushes it into the pipeline as a video frame, at the source's frame rate."""
        image = self.view.grab().toImage()
        if image.isNull():
            return
        if image.width() != self.width or image.height() != self.height:
            image = image.scaled(self.width, self.height, Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation)
        image = image.convertToFormat(QImage.Format.Format_ARGB32)
        if image.bytesPerLine() != self.width * 4:
            image = image.copy()
        data = bytes(image.constBits())[: self.width * self.height * 4]
        self.appsrc.emit("push-buffer", Gst.Buffer.new_wrapped(data))

    def stop(self):
        """Stops grabbing and unloads the page, so its audio and scripts stop too."""
        self.timer.stop()
        self.view.setUrl(QUrl("about:blank"))
        self.view.hide()
        self.view.deleteLater()
        self.deleteLater()
