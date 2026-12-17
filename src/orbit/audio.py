from .gst import list_devices


def _props(device):
    return device.get_properties()


def _get(device, key):
    props = _props(device)
    return props.get_string(key) if props is not None and props.has_field(key) else None


def node_name(device):
    """The PipeWire/PulseAudio name of a GStreamer audio device, or an empty string."""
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
    """Whether the device is the monitor of an output rather than a real input."""
    if (_get(device, "device.class") or "") == "monitor":
        return True
    return node_name(device).endswith(".monitor")


def outputs():
    """The audio outputs as (label, node name)."""
    result = []
    for device in list_devices("Audio/Sink"):
        name = node_name(device)
        if name:
            result.append((device.get_display_name(), name))
    return result


def inputs():
    """The audio inputs as (label, node name), without monitors."""
    result = []
    for device in list_devices("Audio/Source"):
        name = node_name(device)
        if name and not is_monitor(device):
            result.append((device.get_display_name(), name))
    return result


def capture_device(kind, device):
    """The device pulsesrc records from: an output's monitor, or the input itself.

    Args:
        kind: output or input.
        device: The node name, empty for the default device.

    Returns:
        The device name, or None for the default input.
    """
    if kind == "output":
        return f"{device}.monitor" if device else "@DEFAULT_MONITOR@"
    return device or None


def gain_to_volume(gain):
    """Turns a fader value in dB into a linear volume. -60 dB and below is silence."""
    return 0.0 if gain <= -60 else 10 ** (gain / 20)
