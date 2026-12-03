from .gst import list_devices


def _props(device):
    return device.get_properties()


def _get(device, key):
    props = _props(device)
    return props.get_string(key) if props is not None and props.has_field(key) else None


def node_name(device):
    for key in ("node.name", "device.name"):
        value = _get(device, key)
        if value:
            return value
    if device.find_property("internal-name") is not None:
        value = device.get_property("internal-name")
        if value:
            return value
    return ""


def is_monitor(device):
    if (_get(device, "device.class") or "") == "monitor":
        return True
    return node_name(device).endswith(".monitor")


def outputs():
    result = []
    for device in list_devices("Audio/Sink"):
        name = node_name(device)
        if name:
            result.append((device.get_display_name(), name))
    return result


def inputs():
    result = []
    for device in list_devices("Audio/Source"):
        name = node_name(device)
        if name and not is_monitor(device):
            result.append((device.get_display_name(), name))
    return result


def capture_device(kind, device):
    if kind == "output":
        return f"{device}.monitor" if device else "@DEFAULT_MONITOR@"
    return device or None


def gain_to_volume(gain):
    return 0.0 if gain <= -60 else 10 ** (gain / 20)
