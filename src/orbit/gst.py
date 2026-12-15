import os

import gi

from .i18n import tr

gi.require_version("Gst", "1.0")
from gi.repository import GLib, GObject, Gst


class PipelineError(Exception):
    pass


def has(factory):
    return Gst.ElementFactory.find(factory) is not None


def usable(factory):
    return Gst.ElementFactory.make(factory, None) is not None


def set_prop(obj, key, value):
    spec = obj.find_property(key)
    if spec is None:
        return False
    if isinstance(value, str) and (
        GObject.type_is_a(spec.value_type, GObject.TYPE_ENUM)
        or GObject.type_is_a(spec.value_type, GObject.TYPE_FLAGS)
    ):
        Gst.util_set_object_arg(obj, key, value)
    else:
        obj.set_property(key, value)
    return True


def init():
    if Gst.is_initialized():
        return
    try:
        Gst.init(None)
    except TypeError:
        Gst.init([])
    load_fallback()


FALLBACK_PLUGINS = {
    "openh264enc": "libgstopenh264.so",
    "vah264enc": "libgstva.so",
    "vaapih264enc": "libgstvaapi.so",
    "voaacenc": "libgstvoaacenc.so",
    "h264parse": "libgstvideoparsersbad.so",
    "rtmp2sink": "libgstrtmp2.so",
    "flvmux": "libgstflv.so",
    "mp4mux": "libgstisomp4.so",
    "matroskamux": "libgstmatroska.so",
    "aacparse": "libgstaudioparsers.so",
}
FALLBACK_SETS = ((24, "1.24"), (20, "1.20"))
fallback_loaded = []
fallback_errors = []


def fallback_dir():
    path = os.environ.get("ORBIT_GST_FALLBACK")
    if not path and os.environ.get("APPDIR"):
        path = os.path.join(os.environ["APPDIR"], "opt", "gst-fallback")
    return path if path and os.path.isdir(path) else ""


def fallback_set(folder, version=None):
    major, minor = (version or Gst.version())[:2]
    subdirs = [name for _minor, name in FALLBACK_SETS if os.path.isdir(os.path.join(folder, name))]
    if not subdirs:
        return folder
    if major != 1:
        return ""
    for needed, name in FALLBACK_SETS:
        if minor >= needed and name in subdirs:
            return os.path.join(folder, name)
    return ""


def load_fallback():
    folder = fallback_dir()
    if not folder:
        return []
    folder = fallback_set(folder)
    if not folder:
        version = ".".join(str(n) for n in Gst.version()[:3])
        fallback_errors.append(("GStreamer", f"{version} is too old for the bundled plugins (needs 1.20)"))
        return []
    registry = Gst.Registry.get()
    for element, filename in FALLBACK_PLUGINS.items():
        if Gst.ElementFactory.find(element) is not None or filename in fallback_loaded:
            continue
        path = os.path.join(folder, filename)
        if not os.path.isfile(path):
            continue
        try:
            plugin = Gst.Plugin.load_file(path)
        except GLib.Error as exc:
            fallback_errors.append((filename, exc.message))
            continue
        registry.add_plugin(plugin)
        fallback_loaded.append(filename)
    return fallback_loaded


def make(factory, name=None, **props):
    element = Gst.ElementFactory.make(factory, name)
    if element is None:
        raise PipelineError(tr("GStreamer element “{name}” is missing", name=factory))
    for key, value in props.items():
        set_prop(element, key.replace("_", "-"), value)
    return element


def capsfilter(text):
    return make("capsfilter", caps=Gst.Caps.from_string(text))


def link_many(*elements):
    for a, b in zip(elements, elements[1:], strict=False):
        if not a.link(b):
            raise PipelineError(tr("Could not link {a} to {b}", a=a.get_name(), b=b.get_name()))


def request_pad(element, template):
    if hasattr(element, "request_pad_simple"):
        return element.request_pad_simple(template)
    return element.get_request_pad(template)


def list_devices(klass):
    monitor = Gst.DeviceMonitor.new()
    monitor.add_filter(klass, None)
    devices = []
    try:
        if monitor.start():
            devices = monitor.get_devices() or []
            monitor.stop()
    except GLib.Error:
        pass
    seen = set()
    result = []
    for device in devices:
        name = device.get_display_name()
        if name in seen:
            continue
        seen.add(name)
        result.append(device)
    return result


def device_path(device):
    props = device.get_properties()
    if props is None:
        return ""
    for key in ("api.v4l2.path", "device.path", "object.path"):
        value = props.get_string(key)
        if value:
            return value
    return ""


def find_device(klass, name):
    if not name:
        return None
    for device in list_devices(klass):
        if device.get_display_name() == name:
            return device
    return None
