import threading

from .gst import capsfilter, has, make, set_prop
from .i18n import tr

try:
    import cairo
    import gi

    gi.require_foreign("cairo")
except (ImportError, AttributeError):
    cairo = None

KINDS = ["chroma_key", "crop", "color", "mask", "flip"]

DEFAULTS = {
    "chroma_key": {"color": "#ff00ff00", "similarity": 40, "smoothness": 8},
    "crop": {"left": 0, "top": 0, "right": 0, "bottom": 0},
    "color": {"brightness": 0, "contrast": 100, "saturation": 100, "hue": 0, "gamma": 100, "opacity": 100},
    "mask": {"shape": "rounded", "radius": 32, "image": ""},
    "flip": {"direction": "horizontal"},
}

ELEMENTS = {
    "chroma_key": ["alpha"],
    "crop": ["videocrop"],
    "color": ["videobalance", "gamma"],
    "mask": ["cairooverlay"],
    "flip": ["videoflip"],
}


def label(kind):
    """The name of a filter type for the UI."""
    return {
        "chroma_key": tr("Chroma Key"),
        "crop": tr("Crop"),
        "color": tr("Color Correction"),
        "mask": tr("Mask"),
        "flip": tr("Flip"),
    }.get(kind, kind)


def available(kind):
    """Whether the filter type can be used: its GStreamer elements exist, and cairo for the mask."""
    if kind == "mask" and cairo is None:
        return False
    return all(has(name) for name in ELEMENTS.get(kind, []))


def new_filter(kind, fid):
    """A new filter config with default parameters."""
    return {"id": fid, "type": kind, "enabled": True, "params": dict(DEFAULTS[kind])}


def params(flt):
    """The filter's parameters with defaults filled in for missing ones."""
    merged = dict(DEFAULTS.get(flt["type"], {}))
    merged.update(flt.get("params", {}))
    return merged


def active(item):
    """The source's filters that are switched on and available."""
    return [f for f in item.get("filters", []) if f.get("enabled", True) and f.get("type") in DEFAULTS
            and available(f["type"])]


def opacity(item):
    """The source's opacity from its color correction filters, from 0 to 1."""
    value = 1.0
    for flt in active(item):
        if flt["type"] == "color":
            value *= max(0, min(100, params(flt)["opacity"])) / 100
    return value


def _rgb(text):
    """Reads #rrggbb or #aarrggbb as an (r, g, b) tuple."""
    value = text.lstrip("#")
    if len(value) == 8:
        value = value[2:]
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _name(flt, part):
    """The element name for part of a filter, so apply() can find it in the bin."""
    return f"flt-{flt['id']}-{part}"


class MaskState:
    def __init__(self, values):
        self.lock = threading.Lock()
        self.values = dict(values)
        self.surface = None
        self.surface_path = None

    def update(self, values):
        """Sets new mask parameters from the UI thread."""
        with self.lock:
            self.values = dict(values)

    def _image(self, path):
        """The mask image as a cairo surface, loaded once per path. None if it can't be loaded."""
        if path != self.surface_path:
            self.surface_path = path
            self.surface = None
            if path:
                try:
                    self.surface = cairo.ImageSurface.create_from_png(path)
                except (OSError, cairo.Error):
                    self.surface = None
        return self.surface

    def draw(self, _overlay, context, _timestamp, _duration):
        """Cuts the video frame to the mask shape: rounded corners, a circle or the alpha of an image.
        Runs in the streaming thread for every frame.
        """
        with self.lock:
            values = dict(self.values)
        target = context.get_target()
        width, height = target.get_width(), target.get_height()
        context.set_operator(cairo.OPERATOR_DEST_IN)
        shape = values.get("shape", "rounded")
        if shape == "image":
            surface = self._image(values.get("image", ""))
            if surface is None:
                return
            context.scale(width / max(1, surface.get_width()), height / max(1, surface.get_height()))
            context.mask_surface(surface, 0, 0)
            return
        if shape == "circle":
            radius = min(width, height) / 2
            context.arc(width / 2, height / 2, radius, 0, 6.283185307179586)
        else:
            radius = max(0.0, min(float(values.get("radius", 0)), width / 2, height / 2))
            context.new_sub_path()
            context.arc(width - radius, radius, radius, -1.5707963267948966, 0)
            context.arc(width - radius, height - radius, radius, 0, 1.5707963267948966)
            context.arc(radius, height - radius, radius, 1.5707963267948966, 3.141592653589793)
            context.arc(radius, radius, radius, 3.141592653589793, 4.71238898038469)
            context.close_path()
        context.fill()


def build(flt, states):
    """Creates the elements for a filter. The mask keeps its state in states,
    so its parameters can change while the pipeline runs.

    Args:
        flt: The filter config.
        states: The mask states by filter ID, filled for mask filters.

    Returns:
        The elements to link in order.
    """
    kind = flt["type"]
    values = params(flt)
    if kind == "chroma_key":
        elements = [make("videoconvert"), make("alpha", _name(flt, "alpha"), method="custom")]
    elif kind == "crop":
        elements = [make("videocrop", _name(flt, "crop"))]
    elif kind == "color":
        elements = [make("videoconvert"), make("videobalance", _name(flt, "balance")),
                    make("videoconvert"), make("gamma", _name(flt, "gamma"))]
    elif kind == "mask":
        overlay = make("cairooverlay", _name(flt, "mask"))
        state = MaskState(values)
        overlay.connect("draw", state.draw)
        states[flt["id"]] = state
        elements = [make("videoconvert"), capsfilter("video/x-raw,format=BGRA"), overlay]
    elif kind == "flip":
        elements = [make("videoflip", _name(flt, "flip"))]
    else:
        return []
    return elements


def apply(bin_, flt, states):
    """Applies the filter's parameters to its elements in the running bin."""
    kind = flt["type"]
    values = params(flt)
    if kind == "chroma_key":
        element = bin_.get_by_name(_name(flt, "alpha"))
        if element is not None:
            r, g, b = _rgb(values["color"])
            set_prop(element, "target-r", r)
            set_prop(element, "target-g", g)
            set_prop(element, "target-b", b)
            set_prop(element, "angle", float(max(1, min(90, values["similarity"]))))
            set_prop(element, "noise-level", float(max(0, min(64, values["smoothness"]))))
    elif kind == "crop":
        element = bin_.get_by_name(_name(flt, "crop"))
        if element is not None:
            for side in ("left", "top", "right", "bottom"):
                set_prop(element, side, max(0, int(values[side])))
    elif kind == "color":
        balance = bin_.get_by_name(_name(flt, "balance"))
        if balance is not None:
            set_prop(balance, "brightness", max(-100, min(100, values["brightness"])) / 100)
            set_prop(balance, "contrast", max(0, min(200, values["contrast"])) / 100)
            set_prop(balance, "saturation", max(0, min(200, values["saturation"])) / 100)
            set_prop(balance, "hue", max(-100, min(100, values["hue"])) / 100)
        gamma = bin_.get_by_name(_name(flt, "gamma"))
        if gamma is not None:
            set_prop(gamma, "gamma", max(1, min(1000, values["gamma"])) / 100)
    elif kind == "mask":
        state = states.get(flt["id"])
        if state is not None:
            state.update(values)
    elif kind == "flip":
        element = bin_.get_by_name(_name(flt, "flip"))
        if element is not None:
            set_prop(element, "video-direction", {
                "horizontal": "horiz",
                "vertical": "vert",
                "rotate180": "180",
                "rotate90": "90r",
                "rotate270": "90l",
            }.get(values["direction"], "identity"))
