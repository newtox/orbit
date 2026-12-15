import gi

from .i18n import tr

gi.require_version("Gst", "1.0")
from gi.repository import GLib, GObject, Gst


class PipelineError(Exception):
    pass


def has(factory):
    return Gst.ElementFactory.find(factory) is not None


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
