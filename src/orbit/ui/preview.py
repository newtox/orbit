from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .style import COLORS

HANDLE = 9
SNAP = 12


class Preview(QWidget):
    selected = Signal(str)
    transformed = Signal(str)
    contextRequested = Signal(str, object)
    sizeRequested = Signal(int, int)

    def __init__(self, provider, parent=None):
        super().__init__(parent)
        self.provider = provider
        self.image = None
        self.disabled_text = ""
        self.selection = None
        self.drag = None
        self.setMouseTracking(True)
        self.setMinimumSize(320, 180)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.resize_timer = QTimer(self)
        self.resize_timer.setSingleShot(True)
        self.resize_timer.setInterval(150)
        self.resize_timer.timeout.connect(self._request_size)

    def sizeHint(self):
        return QSize(960, 540)

    def set_frame(self, image):
        """Shows a new frame from the engine."""
        self.image = image
        self.update()

    def select(self, sid):
        """Highlights the scene item with this ID, or nothing for None."""
        self.selection = sid
        self.update()

    def resizeEvent(self, event):
        """Asks for a new preview size once resizing has paused, so the engine doesn't rescale on every step."""
        super().resizeEvent(event)
        self.resize_timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        self.resize_timer.start()

    def _request_size(self):
        """Asks the engine for frames in the size the canvas is drawn at, in device pixels."""
        scale, _ox, _oy = self._geometry()
        width, height = self.provider.canvas_size()
        ratio = self.devicePixelRatioF()
        self.sizeRequested.emit(round(width * scale * ratio), round(height * scale * ratio))

    def _geometry(self):
        """Where the canvas is drawn: its scale and offset to fit the widget, keeping the aspect ratio.

        Returns:
            The scale and the x and y offset.
        """
        width, height = self.provider.canvas_size()
        scale = min(self.width() / width, self.height() / height)
        ox = (self.width() - width * scale) / 2
        oy = (self.height() - height * scale) / 2
        return scale, ox, oy

    def _to_canvas(self, point):
        """Converts a widget position to canvas coordinates."""
        scale, ox, oy = self._geometry()
        return QPointF((point.x() - ox) / scale, (point.y() - oy) / scale)

    def _to_widget(self, rect):
        """Converts a canvas rectangle to widget coordinates."""
        scale, ox, oy = self._geometry()
        return QRectF(ox + rect.x() * scale, oy + rect.y() * scale, rect.width() * scale, rect.height() * scale)

    def _rect(self, item):
        """The item's rectangle in canvas coordinates."""
        return QRectF(item["x"], item["y"], item["w"], item["h"])

    def _items(self):
        """The visible items of the current scene that have a size, topmost first."""
        return [item for item in self.provider.scene_items() if item.get("visible", True) and item["w"] > 0]

    def _selected_item(self):
        """The selected item of the current scene, or None."""
        if self.selection is None:
            return None
        for item in self.provider.scene_items():
            if item["id"] == self.selection:
                return item
        return None

    def _corners(self, rect):
        """The rectangle's corners, clockwise from the top left."""
        return [rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()]

    def _handle_at(self, pos):
        """The index of the selected item's resize handle under the position, or None.
        Locked items have no handles.
        """
        item = self._selected_item()
        if item is None or item["w"] <= 0 or item.get("locked"):
            return None
        for index, corner in enumerate(self._corners(self._to_widget(self._rect(item)))):
            if abs(pos.x() - corner.x()) <= HANDLE and abs(pos.y() - corner.y()) <= HANDLE:
                return index
        return None

    def _item_at(self, pos):
        """The topmost visible item under the position, or None."""
        point = self._to_canvas(pos)
        for item in self._items():
            if self._rect(item).contains(point):
                return item
        return None

    def paintEvent(self, _event):
        """Draws the frame, or a note if the preview is off, and the selection with its handles.
        Locked items get a gray frame without handles.
        """
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(COLORS["canvas"]))
        width, height = self.provider.canvas_size()
        target = self._to_widget(QRectF(0, 0, width, height))
        if self.disabled_text:
            painter.fillRect(target, Qt.GlobalColor.black)
            painter.setPen(QColor(COLORS["muted"]))
            painter.drawText(target, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.disabled_text)
        elif self.image is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(target, self.image)
        else:
            painter.fillRect(target, Qt.GlobalColor.black)
        item = self._selected_item()
        if item is not None and item["w"] > 0 and item.get("visible", True):
            rect = self._to_widget(self._rect(item))
            color = QColor(COLORS["muted"] if item.get("locked") else COLORS["accent"])
            painter.setPen(QPen(color, 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
            if not item.get("locked"):
                painter.setPen(QPen(QColor("white"), 1.5))
                painter.setBrush(color)
                for corner in self._corners(rect):
                    painter.drawEllipse(corner, HANDLE / 2, HANDLE / 2)
        painter.end()

    def mousePressEvent(self, event):
        """Selects the item under the mouse and starts moving it, or resizing it from a handle.
        Right-click opens the context menu for the item. Clicking empty space clears the selection.
        """
        pos = event.position()
        if event.button() == Qt.MouseButton.RightButton:
            item = self._item_at(pos)
            if item is not None:
                self.selection = item["id"]
                self.selected.emit(item["id"])
                self.update()
            self.contextRequested.emit(self.selection or "", event.globalPosition().toPoint())
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        handle = self._handle_at(pos)
        if handle is not None:
            item = self._selected_item()
            rect = self._rect(item)
            anchor = self._corners(rect)[(handle + 2) % 4]
            self.drag = ("resize", item, anchor, rect.width() / max(1.0, rect.height()))
            return
        item = self._item_at(pos)
        if item is None:
            self.selection = None
            self.selected.emit("")
            self.update()
            return
        self.selection = item["id"]
        self.selected.emit(item["id"])
        if not item.get("locked"):
            point = self._to_canvas(pos)
            self.drag = ("move", item, QPointF(point.x() - item["x"], point.y() - item["y"]), None)
        self.update()

    def _snap(self, value, size, limit, scale):
        """Snaps a position to the canvas edges or center if it's within a few screen pixels of them.

        Args:
            value: The item's x or y on the canvas.
            size: The item's width or height.
            limit: The canvas width or height.
            scale: The preview scale, so the snap distance is the same on screen at any size.
        """
        threshold = SNAP / scale
        if abs(value) < threshold:
            return 0
        if abs(value + size - limit) < threshold:
            return limit - size
        if abs(value + size / 2 - limit / 2) < threshold:
            return (limit - size) / 2
        return value

    def mouseMoveEvent(self, event):
        """Moves or resizes the dragged item. Moving snaps to edges and center unless Ctrl is held.
        Resizing keeps the aspect ratio unless Shift is held. Without a drag, the cursor shows what a click would do.
        """
        pos = event.position()
        if self.drag is None:
            handle = self._handle_at(pos)
            hovered = self._item_at(pos)
            if handle is not None:
                diagonal = handle in (0, 2)
                self.setCursor(Qt.CursorShape.SizeFDiagCursor if diagonal else Qt.CursorShape.SizeBDiagCursor)
            elif hovered is not None and not hovered.get("locked"):
                self.setCursor(Qt.CursorShape.SizeAllCursor)
            else:
                self.unsetCursor()
            return
        mode, item, ref, aspect = self.drag
        point = self._to_canvas(pos)
        width, height = self.provider.canvas_size()
        scale = self._geometry()[0]
        if mode == "move":
            x = point.x() - ref.x()
            y = point.y() - ref.y()
            if not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                x = self._snap(x, item["w"], width, scale)
                y = self._snap(y, item["h"], height, scale)
            item["x"] = int(round(x))
            item["y"] = int(round(y))
        else:
            w = max(8.0, abs(point.x() - ref.x()))
            h = max(8.0, abs(point.y() - ref.y()))
            if not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                if w / aspect > h:
                    h = w / aspect
                else:
                    w = h * aspect
            x = ref.x() if point.x() >= ref.x() else ref.x() - w
            y = ref.y() if point.y() >= ref.y() else ref.y() - h
            item["x"], item["y"] = int(round(x)), int(round(y))
            item["w"], item["h"] = int(round(w)), int(round(h))
        self.transformed.emit(item["id"])
        self.update()

    def mouseReleaseEvent(self, _event):
        self.drag = None

    def keyPressEvent(self, event):
        """The arrow keys move the selected item by one pixel, or ten with Shift."""
        item = self._selected_item()
        step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        moves = {
            Qt.Key.Key_Left: (-step, 0),
            Qt.Key.Key_Right: (step, 0),
            Qt.Key.Key_Up: (0, -step),
            Qt.Key.Key_Down: (0, step),
        }
        if item is not None and not item.get("locked") and event.key() in moves:
            dx, dy = moves[event.key()]
            item["x"] += dx
            item["y"] += dy
            self.transformed.emit(item["id"])
            self.update()
            return
        super().keyPressEvent(event)
