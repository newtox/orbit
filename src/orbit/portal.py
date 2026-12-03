import os
import secrets

from gi.repository import Gio, GLib

from .i18n import tr

BUS_NAME = "org.freedesktop.portal.Desktop"
OBJECT_PATH = "/org/freedesktop/portal/desktop"
SCREENCAST = "org.freedesktop.portal.ScreenCast"

MONITOR = 1
WINDOW = 2

CURSOR_HIDDEN = 1
CURSOR_EMBEDDED = 2

PERSIST_PERMANENT = 2

_registered = False


def _bus():
    return Gio.bus_get_sync(Gio.BusType.SESSION, None)


def register_app(app_id):
    global _registered
    if _registered:
        return
    _registered = True
    try:
        bus = _bus()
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
    except GLib.Error:
        pass


class ScreenCastRequest:
    def __init__(self, sid, source_type, restore_token, cursor, on_done, on_fail):
        self.sid = sid
        self.source_type = source_type
        self.restore_token = restore_token or ""
        self.cursor = cursor
        self.on_done = on_done
        self.on_fail = on_fail
        self.bus = None
        self.sender = ""
        self.session = None
        self.subscriptions = []
        self.fd = -1
        self.node_id = None
        self.ready = False
        self.closed = False

    def start(self):
        try:
            self.bus = _bus()
            self.sender = self.bus.get_unique_name()[1:].replace(".", "_")
            self._request(
                "CreateSession",
                "(a{sv})",
                lambda options: (options,),
                {"session_handle_token": GLib.Variant("s", self._token())},
                self._on_session,
            )
        except GLib.Error as error:
            self._fail(error.message)

    def close(self):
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
                self.bus.call_sync(
                    BUS_NAME,
                    self.session,
                    "org.freedesktop.portal.Session",
                    "Close",
                    None,
                    None,
                    Gio.DBusCallFlags.NONE,
                    -1,
                    None,
                )
            except GLib.Error:
                pass
            self.session = None
        if self.fd >= 0:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = -1
        self.ready = False

    def _token(self):
        return "orbit_" + secrets.token_hex(6)

    def _property(self, name):
        try:
            result = self.bus.call_sync(
                BUS_NAME,
                OBJECT_PATH,
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant("(ss)", (SCREENCAST, name)),
                GLib.VariantType("(v)"),
                Gio.DBusCallFlags.NONE,
                -1,
                None,
            )
            return result.unpack()[0]
        except GLib.Error:
            return None

    def _request(self, method, signature, build_args, options, then):
        token = self._token()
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
                    self._fail(error.message)
            elif code == 1:
                self._fail(tr("Sharing was cancelled"), cancelled=True)
            else:
                self._fail(tr("Portal error in {method}", method=method))

        sub = self.bus.signal_subscribe(
            BUS_NAME,
            "org.freedesktop.portal.Request",
            "Response",
            path,
            None,
            Gio.DBusSignalFlags.NONE,
            on_response,
        )
        holder.append(sub)
        self.subscriptions.append(sub)
        self.bus.call_sync(
            BUS_NAME,
            OBJECT_PATH,
            SCREENCAST,
            method,
            GLib.Variant(signature, build_args(options)),
            GLib.VariantType("(o)"),
            Gio.DBusCallFlags.NONE,
            -1,
            None,
        )

    def _on_session(self, results):
        self.session = results["session_handle"]
        options = {
            "types": GLib.Variant("u", self.source_type),
            "multiple": GLib.Variant("b", False),
        }
        modes = self._property("AvailableCursorModes") or 0
        if self.cursor and modes & CURSOR_EMBEDDED:
            options["cursor_mode"] = GLib.Variant("u", CURSOR_EMBEDDED)
        elif modes & CURSOR_HIDDEN:
            options["cursor_mode"] = GLib.Variant("u", CURSOR_HIDDEN)
        version = self._property("version") or 0
        if version >= 4:
            options["persist_mode"] = GLib.Variant("u", PERSIST_PERMANENT)
            if self.restore_token:
                options["restore_token"] = GLib.Variant("s", self.restore_token)
        self._request(
            "SelectSources",
            "(oa{sv})",
            lambda opts: (self.session, opts),
            options,
            self._on_selected,
        )

    def _on_selected(self, _results):
        self._request(
            "Start",
            "(osa{sv})",
            lambda opts: (self.session, "", opts),
            {},
            self._on_started,
        )

    def _on_started(self, results):
        streams = results.get("streams") or []
        if not streams:
            self._fail(tr("No source selected"))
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

    def _fail(self, message, cancelled=False):
        self.close()
        self.on_fail(self, message, cancelled)
