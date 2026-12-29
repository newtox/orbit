import ctypes
import fcntl
import os
from dataclasses import dataclass, field

INTEGER = 1
BOOLEAN = 2
MENU = 3
BUTTON = 4
INTEGER_MENU = 9
SUPPORTED = (INTEGER, BOOLEAN, MENU, INTEGER_MENU)

FLAG_DISABLED = 0x0001
FLAG_GRABBED = 0x0002
FLAG_READ_ONLY = 0x0004
FLAG_INACTIVE = 0x0010
FLAG_WRITE_ONLY = 0x0040
FLAG_NEXT_CTRL = 0x80000000


class QueryCtrl(ctypes.Structure):
    _fields_ = [
        ("id", ctypes.c_uint32),
        ("type", ctypes.c_uint32),
        ("name", ctypes.c_char * 32),
        ("minimum", ctypes.c_int32),
        ("maximum", ctypes.c_int32),
        ("step", ctypes.c_int32),
        ("default_value", ctypes.c_int32),
        ("flags", ctypes.c_uint32),
        ("reserved", ctypes.c_uint32 * 2),
    ]


class Control(ctypes.Structure):
    _fields_ = [("id", ctypes.c_uint32), ("value", ctypes.c_int32)]


class _MenuValue(ctypes.Union):
    _pack_ = 1
    _fields_ = [("name", ctypes.c_char * 32), ("value", ctypes.c_int64)]


class QueryMenu(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("id", ctypes.c_uint32),
        ("index", ctypes.c_uint32),
        ("item", _MenuValue),
        ("reserved", ctypes.c_uint32),
    ]


def _iowr(nr, struct):
    """Builds an ioctl request number like the kernel's _IOWR macro."""
    return (3 << 30) | (ctypes.sizeof(struct) << 16) | (ord("V") << 8) | nr


VIDIOC_G_CTRL = _iowr(27, Control)
VIDIOC_S_CTRL = _iowr(28, Control)
VIDIOC_QUERYCTRL = _iowr(36, QueryCtrl)
VIDIOC_QUERYMENU = _iowr(37, QueryMenu)


@dataclass
class Setting:
    id: int
    kind: int
    name: str
    minimum: int
    maximum: int
    step: int
    default: int
    value: int
    flags: int
    options: list = field(default_factory=list)

    @property
    def inactive(self):
        return bool(self.flags & FLAG_INACTIVE)


def is_device(path):
    """Whether the path is a V4L2 device file."""
    return isinstance(path, str) and path.startswith("/dev/video")


class Device:
    def __init__(self, path):
        self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()

    def _query(self, query):
        """Asks the driver about a control. False if there is no such control."""
        try:
            fcntl.ioctl(self.fd, VIDIOC_QUERYCTRL, query)
        except OSError:
            return False
        return True

    def _menu(self, query):
        """The options of a menu control, as (index, label)."""
        options = []
        for index in range(query.minimum, query.maximum + 1):
            item = QueryMenu(id=query.id, index=index)
            try:
                fcntl.ioctl(self.fd, VIDIOC_QUERYMENU, item)
            except OSError:
                continue
            if query.type == INTEGER_MENU:
                label = str(item.item.value)
            else:
                label = item.item.name.decode("utf-8", "replace")
            options.append((index, label))
        return options

    def get(self, cid):
        """The control's current value."""
        control = Control(id=cid)
        fcntl.ioctl(self.fd, VIDIOC_G_CTRL, control)
        return control.value

    def set(self, cid, value):
        """Sets the control's value."""
        fcntl.ioctl(self.fd, VIDIOC_S_CTRL, Control(id=cid, value=int(value)))

    def flags(self, cid):
        """The control's flags, or disabled if it doesn't exist."""
        query = QueryCtrl(id=cid)
        return query.flags if self._query(query) else FLAG_DISABLED

    def settings(self):
        """All controls the camera has that can be read and set, with their range, value and menu options."""
        result = []
        query = QueryCtrl(id=FLAG_NEXT_CTRL)
        while self._query(query):
            cid = query.id
            usable = query.type in SUPPORTED and not query.flags & (FLAG_DISABLED | FLAG_READ_ONLY
                                                                     | FLAG_WRITE_ONLY)
            if usable:
                try:
                    value = self.get(cid)
                except OSError:
                    value = query.default_value
                options = self._menu(query) if query.type in (MENU, INTEGER_MENU) else []
                result.append(Setting(cid, query.type, query.name.decode("utf-8", "replace"), query.minimum,
                                      query.maximum, query.step, query.default_value, value, query.flags,
                                      options))
            query = QueryCtrl(id=cid | FLAG_NEXT_CTRL)
        return result


def read(path):
    """The camera's controls, see Device.settings()."""
    with Device(path) as device:
        return device.settings()


def apply(path, values):
    """Sets the saved control values on the camera. Runs twice, because some controls
    only become active after another one is set, e.g. manual exposure after turning auto exposure off.

    Args:
        path: The device file.
        values: The values by control ID.
    """
    if not values or not is_device(path):
        return
    try:
        device = Device(path)
    except OSError:
        return
    with device:
        pending = [(int(cid), value) for cid, value in values.items()]
        for _round in range(2):
            for cid, value in pending:
                try:
                    if not device.flags(cid) & FLAG_INACTIVE:
                        device.set(cid, value)
                except OSError:
                    continue
