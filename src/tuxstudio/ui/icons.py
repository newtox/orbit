from PySide6 import QtCore, QtGui, QtSvg, QtWidgets

from .style import COLORS

PATHS = {
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "close": '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    "minus": '<path d="M5 12h14"/>',
    "up": '<path d="M6 15l6-6 6 6"/>',
    "down": '<path d="M6 9l6 6 6-6"/>',
    "gear": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1'
            'a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3'
            'l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0'
            ' 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3'
            'a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0'
            '-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    "eye": '<path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12z"/>'
           '<circle cx="12" cy="12" r="2.8"/>',
    "eye_off": '<path d="M2.5 12s3.5-6.5 9.5-6.5c1.6 0 3 .4 4.2 1M21.5 12s-3.5 6.5-9.5 6.5c-1.6 0-3-.4-4.2-1"/>'
               '<path d="M3.5 3.5l17 17"/>',
    "lock": '<rect x="5" y="11" width="14" height="9.5" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "unlock": '<rect x="5" y="11" width="14" height="9.5" rx="2"/><path d="M8 11V8a4 4 0 0 1 7.7-1.5"/>',
    "screen": '<rect x="3" y="4" width="18" height="12.5" rx="2"/><path d="M8.5 20h7M12 16.5V20"/>',
    "window": '<rect x="3.5" y="5" width="17" height="14" rx="2"/><path d="M3.5 9h17"/>',
    "browser": '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.3 2.3 3.5 5.2 3.5 8.5s-1.2 6.2-3.5'
               ' 8.5c-2.3-2.3-3.5-5.2-3.5-8.5S9.7 5.8 12 3.5z"/>',
    "webcam": '<circle cx="12" cy="10" r="6.5"/><circle cx="12" cy="10" r="2.5"/><path d="M8 20.5h8M12 16.5v4"/>',
    "image": '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><circle cx="9" cy="9.5" r="1.6"/>'
             '<path d="M20.5 15.5l-4.5-4.5-8.5 8.5"/>',
    "color": '<path d="M12 3.5s6 6.3 6 10.5a6 6 0 0 1-12 0c0-4.2 6-10.5 6-10.5z"/>',
    "text": '<path d="M5 6.5V5h14v1.5M12 5v14M9 19h6"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/>'
           '<path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/>',
    "speaker": '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/>'
               '<path d="M15.5 9a4 4 0 0 1 0 6M18.5 6.5a7.5 7.5 0 0 1 0 11"/>',
    "speaker_off": '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M16 9.5l5 5M21 9.5l-5 5"/>',
    "record": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4" fill="COLOR"/>',
    "broadcast": '<circle cx="12" cy="12" r="2"/><path d="M8.5 15.5a5 5 0 0 1 0-7M15.5 8.5a5 5 0 0 1 0 7'
                 'M5.6 18.4a9 9 0 0 1 0-12.8M18.4 5.6a9 9 0 0 1 0 12.8"/>',
    "settings": '<path d="M5 20v-5M5 11V4M12 20v-7M12 9V4M19 20v-3M19 13V4M3 15h4M10 9h4M17 17h4"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.35-5.65"/><path d="M20 4v5h-5"/>',
    "copy": '<rect x="8.5" y="8.5" width="12" height="12" rx="2"/><path d="M15.5 8.5V5.5a2 2 0 0 0-2-2h-8a2 2 0 0 '
            '0-2 2v8a2 2 0 0 0 2 2h3"/>',
    "trash": '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>',
    "theme": '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 1 0 17z" fill="COLOR"/>',
    "language": '<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.3 2.3 3.5 5.2 3.5 8.5s-1.2 6.2-3.5'
                ' 8.5c-2.3-2.3-3.5-5.2-3.5-8.5S9.7 5.8 12 3.5z"/>',
    "github": '<path d="M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3'
              '-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0'
              '-.1 3.2 4.6 4.6 0 0 0-1.3 3.2c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21"/>',
    "folder": '<path d="M3.5 7.5a2 2 0 0 1 2-2h4l2 2.5h7a2 2 0 0 1 2 2V17a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/>',
    "update": '<path d="M7 17.5a4.5 4.5 0 0 1-.5-9 6 6 0 0 1 11.3 1.6 3.8 3.8 0 0 1-.3 7.4"/>'
              '<path d="M12 11.5v8M9 16.5l3 3 3-3"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5.5M12 7.5v.01"/>',
    "quit": '<path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4"/><path d="M15 16.5 19.5 12 15 7.5M19.5 12H9"/>',
    "layout": '<rect x="3.5" y="4" width="17" height="16" rx="2"/><path d="M3.5 14h17M12 14v6"/>',
    "transition": '<rect x="3" y="6" width="10" height="12" rx="2"/><rect x="11" y="6" width="10" height="12" rx="2"'
                  ' fill="COLOR" fill-opacity="0.35"/>',
    "filter": '<path d="M4 5h16l-6.2 7.5V19l-3.6-1.8v-4.7z"/>',
    "keyboard": '<rect x="2.5" y="6" width="19" height="12" rx="2"/>'
                '<path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
    "scenes": '<rect x="3" y="7" width="14" height="11" rx="2"/><path d="M7 4h12a2 2 0 0 1 2 2v9"/>',
}

TYPE_ICONS = {"screen": "screen", "window": "window", "browser": "browser", "webcam": "webcam", "image": "image",
              "color": "color", "text": "text", "audio_output": "speaker", "audio_input": "mic"}

SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" stroke-width="2"'
       ' stroke-linecap="round" stroke-linejoin="round">{body}</svg>')


def ratio():
    """The pixel ratio to render icons at, at least 2, so they stay sharp on scaled screens."""
    app = QtWidgets.QApplication.instance()
    screen = app.primaryScreen() if app is not None else None
    return max(2.0, screen.devicePixelRatio() if screen is not None else 1.0)


def pixmap(name, color=None, size=18):
    """Renders one of the line icons in the given color and size."""
    scale = ratio()
    px = QtGui.QPixmap(round(size * scale), round(size * scale))
    px.fill(QtCore.Qt.GlobalColor.transparent)
    color = color or COLORS["text"]
    data = SVG.format(color=color, body=PATHS[name].replace("COLOR", color)).encode()
    renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(data))
    painter = QtGui.QPainter(px)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QtCore.QRectF(0, 0, size * scale, size * scale))
    painter.end()
    px.setDevicePixelRatio(scale)
    return px


def icon(name, color=None, checked=None, size=18):
    """A QIcon with a normal, a disabled and a checked look. checked is the color when it's on."""
    result = QtGui.QIcon()
    result.addPixmap(pixmap(name, color, size), QtGui.QIcon.Mode.Normal, QtGui.QIcon.State.Off)
    result.addPixmap(pixmap(name, COLORS["muted"], size), QtGui.QIcon.Mode.Disabled, QtGui.QIcon.State.Off)
    result.addPixmap(pixmap(name, checked or color, size), QtGui.QIcon.Mode.Normal, QtGui.QIcon.State.On)
    return result


def app_icon(size=256):
    """Draws the TuxStudio app icon: a camera with a recording light on the accent gradient."""
    image = QtGui.QImage(size, size, QtGui.QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    gradient = QtGui.QLinearGradient(0, 0, size, size)
    gradient.setColorAt(0.0, QtGui.QColor("#8b6cff"))
    gradient.setColorAt(1.0, QtGui.QColor("#22c3ff"))
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(QtCore.QRectF(size * 0.04, size * 0.04, size * 0.92, size * 0.92), size * 0.22, size * 0.22)
    painter.setBrush(QtGui.QColor("white"))
    painter.drawRoundedRect(QtCore.QRectF(size * 0.17, size * 0.31, size * 0.44, size * 0.38), size * 0.08, size * 0.08)
    lens = QtGui.QPolygonF([QtCore.QPointF(size * x, size * y) for x, y in
                            ((0.67, 0.45), (0.81, 0.35), (0.81, 0.65), (0.67, 0.55))])
    # The thick outline rounds the corners.
    painter.setPen(QtGui.QPen(QtGui.QColor("white"), size * 0.05, QtCore.Qt.PenStyle.SolidLine,
                              QtCore.Qt.PenCapStyle.RoundCap, QtCore.Qt.PenJoinStyle.RoundJoin))
    painter.drawPolygon(lens)
    painter.setPen(QtCore.Qt.PenStyle.NoPen)
    painter.setBrush(QtGui.QColor("#ef4b5c"))
    painter.drawEllipse(QtCore.QPointF(size * 0.39, size * 0.5), size * 0.085, size * 0.085)
    painter.end()
    return image
