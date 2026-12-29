import os

from gi.repository import Gio, GLib
from PySide6.QtCore import QKeyCombination
from PySide6.QtGui import QKeySequence

from .constants import APP_TITLE, DESKTOP_ID, OLD_DESKTOP_ID
from .i18n import tr

SERVICE = "org.kde.kglobalaccel"
PATH = "/kglobalaccel"
INTERFACE = "org.kde.KGlobalAccel"
COMPONENT = "org.kde.kglobalaccel.Component"

SET_PRESENT = 2
NO_AUTOLOADING = 4
IS_DEFAULT = 8


def available():
    """Whether KDE's shortcut service is running. Outside of Plasma it may be installed, but gets no keys."""
    if "KDE" not in os.environ.get("XDG_CURRENT_DESKTOP", "").upper().split(":"):
        return False
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        return bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "NameHasOwner",
                             GLib.Variant("(s)", (SERVICE,)), None, Gio.DBusCallFlags.NONE, 2000, None).unpack()[0]
    except GLib.Error:
        return False


def key_text(key):
    """The name of a key combination for the UI, empty for None."""
    if not key:
        return ""
    text = QKeySequence(QKeyCombination.fromCombined(key)).toString(QKeySequence.SequenceFormat.NativeText)
    # Qt only translates the modifiers if its own translations are installed.
    return text.replace("Ctrl+", tr("Ctrl") + "+").replace("Shift+", tr("Shift") + "+")


def _keys(key):
    """A key combination in the format of the service, where a sequence always has four places."""
    return [([key, 0, 0, 0],)] if key else []


def _first(keys):
    return next((sequence[0][0] for sequence in keys if sequence[0] and sequence[0][0]), None)


def _old_scene_key(trigger):
    """The key a scene had before version 0.6, e.g. Ctrl+Shift+1 instead of Ctrl+Alt+1."""
    return QKeySequence(trigger.replace("ALT", "SHIFT"))[0].toCombined()


class KdeShortcuts:
    """Global shortcuts through KDE's own service. Unlike with the desktop portal, TuxStudio can set the keys itself.
    KDE stores them, so they stay the same when they are changed in the system settings.
    """

    editable = True

    def __init__(self, shortcuts, on_activated, on_bound, on_fail):
        self.shortcuts = shortcuts
        self.on_activated = on_activated
        self.on_bound = on_bound
        self.on_fail = on_fail
        self.bus = None
        self.subscriptions = []
        self.keys = {}

    def _action(self, sid):
        """The service's ID for a shortcut: component and action, each with its name for the system settings."""
        description = next((text for known, text, _trigger in self.shortcuts if known == sid), sid)
        return [DESKTOP_ID, sid, APP_TITLE, description]

    def _call(self, method, signature, *args):
        return self.bus.call_sync(SERVICE, PATH, INTERFACE, method, GLib.Variant(signature, args), None,
                                  Gio.DBusCallFlags.NONE, 3000, None).unpack()

    def start(self):
        """Registers the shortcuts. New ones get their suggested keys, the others keep the keys KDE stored."""
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            old_keys = self._take_over_old_keys()
            for sid, _description, trigger in self.shortcuts:
                default = QKeySequence(trigger)[0].toCombined() if trigger else None
                if default and self.conflict(sid, default):
                    default = None
                self._call("doRegister", "(as)", self._action(sid))
                self._call("setShortcutKeys", "(asa(ai)u)", self._action(sid), _keys(default), IS_DEFAULT)
                present = old_keys.get(sid, default)
                keys, = self._call("setShortcutKeys", "(asa(ai)u)", self._action(sid), _keys(present), SET_PRESENT)
                self.keys[sid] = _first(keys)
                # The old keys never worked on KDE, see combination() in ui/key_field.py about Shift and digits.
                if default and trigger.startswith("CTRL+ALT+") and self.keys[sid] == _old_scene_key(trigger):
                    self.set_key(sid, default)
            path, = self._call("getComponent", "(s)", DESKTOP_ID)
            self._subscribe(path, COMPONENT, "globalShortcutPressed", self._pressed)
            self._subscribe(PATH, INTERFACE, "yourShortcutsChanged", self._changed)
            self._forget_removed_channels()
        except GLib.Error as error:
            self.close()
            self.on_fail(self, error.message, False)
            return
        self._report()

    def _subscribe(self, path, interface, signal, callback):
        self.subscriptions.append(self.bus.signal_subscribe(
            SERVICE, interface, signal, path, None, Gio.DBusSignalFlags.NONE, callback))

    def _take_over_old_keys(self):
        """Frees the keys KDE stored under the program's old name, and returns them by the shortcuts' IDs."""
        found = {}
        actions, = self._call("allActionsForComponent", "(as)", [OLD_DESKTOP_ID, "", "", ""])
        for action in actions:
            keys, = self._call("shortcutKeys", "(as)", action)
            found[action[1]] = _first(keys)
            self._call("unregister", "(ss)", OLD_DESKTOP_ID, action[1])
        return found

    def _forget_removed_channels(self):
        """Frees the keys of audio channels that no longer exist."""
        known = {sid for sid, _description, _trigger in self.shortcuts}
        actions, = self._call("allActionsForComponent", "(as)", [DESKTOP_ID, "", "", ""])
        for action in actions:
            if action[1].startswith("mute-") and action[1] not in known:
                self._call("unregister", "(ss)", DESKTOP_ID, action[1])

    def _report(self):
        self.on_bound({sid: key_text(key) for sid, key in self.keys.items()})

    def _pressed(self, _conn, _sender, _path, _iface, _signal, params):
        _component, sid, _timestamp = params.unpack()
        self.on_activated(sid)

    def _changed(self, _conn, _sender, _path, _iface, _signal, params):
        """Takes over a key that was changed in the system settings."""
        action, keys = params.unpack()
        if action[0] == DESKTOP_ID and action[1] in self.keys:
            self.keys[action[1]] = _first(keys)
            self._report()

    def conflict(self, sid, key):
        """Who already uses the key, as "action (program)". None if it's free or used by this shortcut."""
        found, = self._call("globalShortcutsByKey", "((ai)(i))", ([key, 0, 0, 0],), (0,))
        for unique, name, component, component_name, *_rest in found:
            if (component, unique) != (DESKTOP_ID, sid):
                return f"{name} ({component_name})"
        return None

    def set_key(self, sid, key):
        """Gives the shortcut a new key, or none. Raises GLib.Error if the service fails."""
        keys, = self._call("setShortcutKeys", "(asa(ai)u)", self._action(sid), _keys(key),
                           SET_PRESENT | NO_AUTOLOADING)
        self.keys[sid] = _first(keys)
        if self.subscriptions:
            self._report()

    def close(self):
        """Releases the keys, so other programs get them while TuxStudio isn't running."""
        if self.bus is None:
            return
        for subscription in self.subscriptions:
            self.bus.signal_unsubscribe(subscription)
        self.subscriptions.clear()
        for sid in self.keys:
            try:
                self._call("setInactive", "(as)", self._action(sid))
            except GLib.Error:
                break
        self.bus = None
