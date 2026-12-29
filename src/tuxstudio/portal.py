import os
import secrets
import time

from gi.repository import Gio, GLib

from .i18n import tr

BUS_NAME = "org.freedesktop.portal.Desktop"
OBJECT_PATH = "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"
GLOBAL_SHORTCUTS = "org.freedesktop.portal.GlobalShortcuts"

MONITOR = 1
WINDOW = 2

CURSOR_HIDDEN = 1
CURSOR_EMBEDDED = 2

PERSIST_PERMANENT = 2

_connection = None
_app_id_error = ""


def _bus():
    return _connection or Gio.bus_get_sync(Gio.BusType.SESSION, None)


def _private_bus():
    """A new session bus connection. The portal remembers the app ID per connection from the first call on,
    so every attempt to set it needs a fresh one.
    """
    return Gio.DBusConnection.new_for_address_sync(
        Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)


def register_app(app_id, attempts=5):
    """Tells the desktop portal our app ID, once, so permissions are stored for TuxStudio.
    Global shortcuts don't work without it. Tries again for a moment, because the portal
    may not have noticed a new menu entry yet. If it fails for good, the reason is kept
    for app_id_error() and TuxStudio goes on without an ID.
    """
    global _connection, _app_id_error
    if _connection is not None:
        return
    for attempt in range(attempts):
        if attempt:
            time.sleep(0.3)
        try:
            bus = _private_bus()
            bus.call_sync(
                BUS_NAME,
                OBJECT_PATH,
                "org.freedesktop.host.portal.Registry",
                "Register",
                GLib.Variant("(sa{sv})", (app_id, {})),
                None,
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
            _connection, _app_id_error = bus, ""
            return
        except GLib.Error as error:
            _app_id_error = error.message
            # Older portals have no registry, trying again wouldn't help.
            if any(error.matches(Gio.dbus_error_quark(), code) for code in (
                    Gio.DBusError.UNKNOWN_METHOD, Gio.DBusError.UNKNOWN_INTERFACE,
                    Gio.DBusError.UNKNOWN_OBJECT, Gio.DBusError.SERVICE_UNKNOWN)):
                return


def app_id_error():
    """Why the portal didn't accept our app ID, empty if it did."""
    return _app_id_error


class PortalClient:
    interface = ""

    def __init__(self, on_fail):
        self.on_fail = on_fail
        self.bus = None
        self.sender = ""
        self.session = None
        self.subscriptions = []
        self.closed = False

    def connect(self):
        """Connects to the session bus and works out the sender name used in request paths."""
        self.bus = _bus()
        self.sender = self.bus.get_unique_name()[1:].replace(".", "_")

    def token(self):
        """A random token for a request or session handle."""
        return "tuxstudio_" + secrets.token_hex(6)

    def property(self, name):
        """Reads a property of the portal interface, or None if it isn't there."""
        try:
            result = self.bus.call_sync(
                BUS_NAME,
                OBJECT_PATH,
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", (self.interface, name)),
                GLib.VariantType("(v)"),
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
            return result.unpack()[0]
        except GLib.Error:
            return None

    def call(self, method, signature, args, reply=None):
        """Calls a portal method and returns the reply."""
        return self.bus.call_sync(
            BUS_NAME,
            OBJECT_PATH,
            self.interface,
            method,
            GLib.Variant(signature, args) if signature else None,
            GLib.VariantType(reply) if reply else None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
        )

    def subscribe(self, member, callback, path=None, interface=None):
        """Listens to a portal signal. The subscription is removed on close()."""
        sub = self.bus.signal_subscribe(
            BUS_NAME,
            interface or self.interface,
            member,
            path or OBJECT_PATH,
            None,
            Gio.DBusSignalFlags.NONE,
            callback,
        )
        self.subscriptions.append(sub)
        return sub

    def request(self, method, signature, build_args, options, then):
        """Calls a portal method that answers through a Request object, and calls then with the results.
        Cancelling or an error calls fail() instead.

        Args:
            method: The portal method.
            signature: The GVariant signature of its arguments.
            build_args: Builds the arguments from the options, which get the handle token added.
            options: The method's options.
            then: Called with the results on success.
        """
        token = self.token()
        options = dict(options)
        options["handle_token"] = GLib.Variant("s", token)
        path = f"/org/freedesktop/portal/desktop/request/{self.sender}/{token}"
        holder = []

        def on_response(_conn, _sender, _path, _iface, _signal, params):
            if holder:
                self.bus.signal_unsubscribe(holder[0])
                if holder[0] in self.subscriptions:
                    self.subscriptions.remove(holder[0])
            if self.closed:
                return
            code, results = params.unpack()
            if code == 0:
                try:
                    then(results)
                except GLib.Error as error:
                    self.fail(error.message)
            elif code == 1:
                self.fail(tr("Sharing was cancelled"), cancelled=True)
            else:
                self.fail(tr("Portal error in {method}", method=method))

        holder.append(self.subscribe("Response", on_response, path, "org.freedesktop.portal.Request"))
        self.call(method, signature, build_args(options), "(o)")

    def create_session(self, then):
        """Creates a portal session and calls then once it exists."""
        def on_session(results):
            self.session = results["session_handle"]
            then()

        self.request(
            "CreateSession",
            "(a{sv})",
            lambda options: (options,),
            {"session_handle_token": GLib.Variant("s", self.token())},
            on_session,
        )

    def close(self):
        """Ends the session and stops listening to signals. Safe to call more than once."""
        if self.closed:
            return
        self.closed = True
        if self.bus is None:
            return
        for sub in self.subscriptions:
            self.bus.signal_unsubscribe(sub)
        self.subscriptions.clear()
        if self.session:
            try:
                self.bus.call_sync(BUS_NAME, self.session, "org.freedesktop.portal.Session", "Close", None, None,
                                   Gio.DBusCallFlags.NONE, -1, None)
            except GLib.Error:
                pass
            self.session = None

    def fail(self, message, cancelled=False):
        """Closes and reports the error. cancelled means the user cancelled the dialog."""
        self.close()
        self.on_fail(self, message, cancelled)


class ScreenCastRequest(PortalClient):
    interface = SCREENCAST

    def __init__(self, sid, source_type, restore_token, cursor, on_done, on_fail):
        super().__init__(on_fail)
        self.sid = sid
        self.source_type = source_type
        self.restore_token = restore_token or ""
        self.cursor = cursor
        self.on_done = on_done
        self.fd = -1
        self.node_id = None
        self.ready = False

    def start(self):
        """Starts the screen sharing request. The portal shows its picker, unless a restore token skips it."""
        try:
            self.connect()
            self.create_session(self._select)
        except GLib.Error as error:
            self.fail(error.message)

    def close(self):
        """Also closes the PipeWire fd, if the stream was opened."""
        super().close()
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1
        self.ready = False

    def _select(self):
        """Asks for one monitor or window, with or without the cursor, and with a token
        to restore the choice next time where the portal supports it.
        """
        options = {
            "types": GLib.Variant("u", self.source_type),
            "multiple": GLib.Variant("b", False),
        }
        modes = self.property("AvailableCursorModes") or 0
        if self.cursor and modes & CURSOR_EMBEDDED:
            options["cursor_mode"] = GLib.Variant("u", CURSOR_EMBEDDED)
        elif modes & CURSOR_HIDDEN:
            options["cursor_mode"] = GLib.Variant("u", CURSOR_HIDDEN)
        if (self.property("version") or 0) >= 4:
            options["persist_mode"] = GLib.Variant("u", PERSIST_PERMANENT)
            if self.restore_token:
                options["restore_token"] = GLib.Variant("s", self.restore_token)
        self.request("SelectSources", "(oa{sv})", lambda opts: (self.session, opts), options, self._start)

    def _start(self, _results):
        """Starts the session after the source was selected."""
        self.request("Start", "(osa{sv})", lambda opts: (self.session, "", opts), {}, self._started)

    def _started(self, results):
        """Opens the PipeWire connection for the shared stream and reports it with the new restore token."""
        streams = results.get("streams") or []
        if not streams:
            self.fail(tr("No source selected"))
            return
        self.node_id = int(streams[0][0])
        token = results.get("restore_token") or ""
        if token:
            self.restore_token = token
        result, fd_list = self.bus.call_with_unix_fd_list_sync(
            BUS_NAME,
            OBJECT_PATH,
            SCREENCAST,
            "OpenPipeWireRemote",
            GLib.Variant("(oa{sv})", (self.session, {})),
            GLib.VariantType("(h)"),
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            None,
        )
        self.fd = fd_list.get(result.unpack()[0])
        self.ready = True
        self.on_done(self, token)


class GlobalShortcuts(PortalClient):
    interface = GLOBAL_SHORTCUTS

    def __init__(self, shortcuts, on_activated, on_bound, on_fail):
        super().__init__(on_fail)
        self.shortcuts = shortcuts
        self.on_activated = on_activated
        self.on_bound = on_bound
        self.version = 0

    def start(self):
        """Registers the shortcuts. Fails if the desktop has no global shortcuts portal."""
        try:
            self.connect()
            self.version = self.property("version") or 0
            if not self.version:
                self.fail(tr("Global shortcuts are not supported by this desktop"))
                return
            self.subscribe("Activated", self._activated)
            self.subscribe("ShortcutsChanged", self._changed)
            self.create_session(self._bind)
        except GLib.Error as error:
            self.fail(" – ".join(filter(None, (error.message, app_id_error()))))

    def _bind(self):
        """Registers the shortcuts with their description and suggested keys."""
        shortcuts = [
            (sid, {
                "description": GLib.Variant("s", description),
                **({"preferred_trigger": GLib.Variant("s", trigger)} if trigger else {}),
            })
            for sid, description, trigger in self.shortcuts
        ]
        self.request(
            "BindShortcuts",
            "(oa(sa{sv})sa{sv})",
            lambda opts: (self.session, shortcuts, "", opts),
            {},
            self._bound,
        )

    def _bound(self, results):
        """Reports which keys the desktop assigned to the shortcuts."""
        bound = {}
        for sid, props in results.get("shortcuts") or []:
            bound[sid] = props.get("trigger_description", "")
        self.on_bound(bound)

    def _changed(self, _conn, _sender, _path, _iface, _signal, params):
        """Reports the new keys after the user changed them in the desktop's settings."""
        session, shortcuts = params.unpack()
        if session == self.session:
            self._bound({"shortcuts": shortcuts})

    def _activated(self, _conn, _sender, _path, _iface, _signal, params):
        """Reports a pressed shortcut of our session."""
        session, sid, _timestamp, _options = params.unpack()
        if session == self.session:
            self.on_activated(sid)

    def configure(self):
        """Opens the desktop's dialog to change the shortcuts. Needs portal version 2.
        Returns False if that isn't possible.
        """
        if self.session is None or self.version < 2:
            return False
        try:
            self.call("ConfigureShortcuts", "(osa{sv})", (self.session, "", {}))
            return True
        except GLib.Error:
            return False
