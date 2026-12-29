import itertools

from . import filters, v4l2
from .audio import capture_device, gain_to_volume
from .gst import Gst, PipelineError, capsfilter, device_path, find_device, has, link_many, make, set_prop
from .i18n import tr

TEXT_PADDING = 12
_BIN_IDS = itertools.count(1)
TYPES = ["screen", "window", "browser", "webcam", "image", "color", "text", "audio_output", "audio_input"]
CAPTURE_TYPES = ("screen", "window")
AUDIO_TYPES = ("audio_output", "audio_input")
AUDIO_KIND = {"audio_output": "output", "audio_input": "input"}


def type_label(kind):
    """The name of a source type for the UI."""
    return {
        "screen": tr("Screen Capture"),
        "window": tr("Window Capture"),
        "browser": tr("Browser"),
        "webcam": tr("Video Capture Device"),
        "image": tr("Image"),
        "color": tr("Color Source"),
        "text": tr("Text"),
        "audio_output": tr("Audio output capture"),
        "audio_input": tr("Audio input capture"),
    }.get(kind, kind)


def is_audio(source):
    """Whether the source only provides audio."""
    return source is not None and source.get("type") in AUDIO_TYPES


def default_settings(kind, width, height):
    """The settings a new source of this type starts with, sized to the canvas where that matters."""
    if kind in CAPTURE_TYPES:
        return {"cursor": True, "restore_token": ""}
    if kind in AUDIO_TYPES:
        return {}
    if kind == "browser":
        return {"url": "https://", "width": width, "height": height, "fps": 30, "css": "", "muted": False}
    if kind == "webcam":
        return {"device": "", "path": "", "resolution": "Auto", "fps": "Auto", "controls": {}}
    if kind == "image":
        return {"path": ""}
    if kind == "color":
        return {"color": "#ff2a2a35", "width": width, "height": height}
    if kind == "text":
        return {
            "text": "TuxStudio",
            "family": "Sans",
            "size": 72,
            "bold": True,
            "italic": False,
            "color": "#ffffffff",
            "outline": True,
            "width": 320,
            "height": 120,
        }
    return {}


def argb(text):
    """Reads #rrggbb or #aarrggbb as the 0xAARRGGBB number GStreamer uses for colors."""
    value = text.lstrip("#")
    if len(value) == 6:
        value = "ff" + value
    return int(value, 16) & 0xFFFFFFFF


def _queue():
    """A small leaky queue, so a slow source drops frames instead of stalling the mixer."""
    return make("queue", leaky="downstream", max_size_buffers=2, max_size_bytes=0, max_size_time=0)


def _tail():
    """The usual end of a video source: convert, then a leaky queue."""
    return make("videoconvert", n_threads=0), _queue()


def _bin(sid, elements, output):
    """Puts the elements into a bin whose src pad is the output's src pad. Bin names are unique."""
    bin_ = Gst.Bin.new(f"src-{sid}-{next(_BIN_IDS)}")
    for element in elements:
        bin_.add(element)
    bin_.add_pad(Gst.GhostPad.new("src", output.get_static_pad("src")))
    return bin_


def _linear(sid, elements):
    """Puts the elements into a bin and links them in order."""
    bin_ = _bin(sid, elements, elements[-1])
    link_many(*elements)
    return bin_


def _decoded(sid, head, after):
    """A bin with decodebin between head and after. Only decodebin's first video pad is linked."""
    decoder = make("decodebin")
    bin_ = _bin(sid, head + [decoder] + after, after[-1])
    link_many(*(head + [decoder]))
    link_many(*after)
    sink = after[0].get_static_pad("sink")

    def on_pad(_decoder, pad):
        if sink.is_linked():
            return
        caps = pad.get_current_caps() or pad.query_caps(None)
        if caps and caps.get_size() and caps.get_structure(0).get_name().startswith("video/"):
            pad.link(sink)

    decoder.connect("pad-added", on_pad)
    return bin_


def pipewire_bin(sid, fd, node_id):
    """The bin for a screen or window shared through the portal, read from its PipeWire stream."""
    source = make("pipewiresrc", fd=fd, path=str(node_id), do_timestamp=True, always_copy=True,
                  keepalive_time=1000)
    convert, queue = _tail()
    return _linear(sid, [source, capsfilter("video/x-raw"), convert, queue])


def appsrc_bin(sid, width, height, fps):
    """A bin fed with BGRA frames from Python, e.g. a browser source.

    Returns:
        The bin and its appsrc to push frames into.
    """
    source = make("appsrc", is_live=True, format="time", do_timestamp=True, block=False,
                  caps=Gst.Caps.from_string(
                      f"video/x-raw,format=BGRA,width={width},height={height},framerate={fps}/1"))
    set_prop(source, "max-buffers", 2)
    set_prop(source, "leaky-type", "downstream")
    return _linear(sid, [source, _queue()]), source


def webcam_bin(sid, settings):
    """The bin for a camera: applies the saved camera controls and asks for the chosen
    resolution and frame rate, as MJPEG or raw.

    Raises:
        PipelineError: If the chosen camera isn't connected.
    """
    name = settings.get("device", "")
    device = find_device("Video/Source", name)
    if name and device is None:
        raise PipelineError(tr("Video capture device “{name}” is not connected", name=name))
    path = device_path(device).removeprefix("v4l2:") if device else ""
    if not path.startswith("/dev/"):
        stored = str(settings.get("path", "")).removeprefix("v4l2:")
        path = stored if stored.startswith("/dev/") and not name else ""
    source = None
    if path:
        v4l2.apply(path, settings.get("controls"))
        source = make("v4l2src", device=path)
    elif device is not None:
        source = device.create_element(None)
    if source is None:
        source = make("v4l2src")
    head = [source]
    parts = []
    resolution = str(settings.get("resolution", "Auto"))
    if resolution != "Auto" and "x" in resolution:
        w, h = resolution.lower().split("x", 1)
        parts.append(f"width={int(w)},height={int(h)}")
    fps = str(settings.get("fps", "Auto"))
    if fps != "Auto":
        parts.append(f"framerate={int(fps)}/1")
    spec = "".join(f",{part}" for part in parts)
    head.append(capsfilter(f"image/jpeg{spec}; video/x-raw{spec}"))
    convert, queue = _tail()
    return _decoded(sid, head, [convert, queue])


def image_bin(sid, settings):
    """The bin for an image file, repeated as a live video.

    Raises:
        PipelineError: If no file is set.
    """
    path = settings.get("path", "")
    if not path:
        raise PipelineError(tr("No image file selected"))
    source = make("filesrc", location=path)
    first = make("videoconvert")
    freeze = make("imagefreeze", is_live=True)
    convert, queue = _tail()
    return _decoded(sid, [source], [first, freeze, convert, queue])


def _bgra(settings, fps):
    """A capsfilter for BGRA at the source's size and the canvas frame rate."""
    return capsfilter(
        f"video/x-raw,format=BGRA,width={int(settings['width'])},height={int(settings['height'])},framerate={fps}/1"
    )


def color_bin(sid, settings, fps):
    """The bin for a solid color."""
    source = make("videotestsrc", is_live=True, pattern="solid-color", foreground_color=argb(settings["color"]))
    return _linear(sid, [source, _bgra(settings, fps), _queue()])


def font_description(settings):
    """The Pango font description for the text settings, e.g. "Sans, Bold 72px"."""
    styles = [name for key, name in (("bold", "Bold"), ("italic", "Italic")) if settings.get(key)]
    parts = [f"{settings.get('family', 'Sans')},", *styles, f"{int(settings.get('size', 48))}px"]
    return " ".join(parts)


def text_bin(sid, settings, fps):
    """The bin for a text source: the text drawn on a transparent background,
    left-aligned with a small padding and an optional outline.
    """
    source = make("videotestsrc", is_live=True, pattern="solid-color", foreground_color=0)
    overlay = make(
        "textoverlay",
        text=settings.get("text", ""),
        font_desc=font_description(settings),
        color=argb(settings.get("color", "#ffffffff")),
        halignment="left",
        valignment="top",
        line_alignment="left",
        xpad=TEXT_PADDING,
        ypad=TEXT_PADDING,
        auto_resize=False,
        wrap_mode="none",
        draw_outline=bool(settings.get("outline", True)),
        draw_shadow=False,
        shaded_background=False,
    )
    return _linear(sid, [source, _bgra(settings, fps), overlay, _queue()])


def _append(bin_, chain):
    """Adds the elements to the end of the bin and moves the bin's src pad behind them."""
    ghost = bin_.get_static_pad("src")
    last = ghost.get_target().get_parent_element()
    ghost.set_target(None)
    for element in chain:
        bin_.add(element)
    link_many(last, *chain)
    ghost.set_target(chain[-1].get_static_pad("src"))


def attach_filters(bin_, item, states):
    """Adds the item's active filters to the end of its bin and applies their parameters.

    Args:
        bin_: The source's bin.
        item: The source config with its filters.
        states: Collects the mask filters' states, see filters.build().
    """
    active = filters.active(item)
    chain = []
    for flt in active:
        chain += filters.build(flt, states)
    if not chain:
        return
    _append(bin_, chain + [make("videoconvert", n_threads=0), _queue()])
    for flt in active:
        filters.apply(bin_, flt, states)


def finish_with_tee(bin_):
    """Replaces the bin's src pad with a tee, so one source can feed several scene items.
    Returns the tee.
    """
    ghost = bin_.get_static_pad("src")
    last = ghost.get_target().get_parent_element()
    ghost.set_target(None)
    bin_.remove_pad(ghost)
    tee = make("tee", allow_not_linked=True)
    bin_.add(tee)
    link_many(last, tee)
    return tee


def flip_element(gpu):
    """An element for rotating and flipping, on the GPU or CPU.

    Returns:
        The element and whether it can flip. Without a flip element it's a pass-through.
    """
    for factory in (("glvideoflip",) if gpu else ("videoflip",)):
        if has(factory):
            return make(factory), True
    return make("identity"), False


DIRECTIONS = {
    (0, False): "identity",
    (0, True): "horiz",
    (90, False): "90r",
    (90, True): "ul-lr",
    (180, False): "180",
    (180, True): "vert",
    (270, False): "90l",
    (270, True): "ur-ll",
}


def direction(item):
    """The video-direction for the item's rotation (rounded down to 90°) and mirroring."""
    rotation = int(item.get("rotation", 0)) % 360
    return DIRECTIONS.get((rotation - rotation % 90, bool(item.get("flip"))), "identity")


def attach_gpu(bin_):
    """Uploads the bin's output to the GPU for the GL mixer."""
    _append(bin_, [make("glupload"), make("glcolorconvert")])


def build(item, fps):
    """The bin for a camera, image, color or text source. Capture and browser sources are built elsewhere.

    Raises:
        PipelineError: For other types, or if the source can't be built.
    """
    kind = item["type"]
    sid = item["id"]
    settings = item["settings"]
    if kind == "webcam":
        return webcam_bin(sid, settings)
    if kind == "image":
        return image_bin(sid, settings)
    if kind == "color":
        return color_bin(sid, settings, fps)
    if kind == "text":
        return text_bin(sid, settings, fps)
    raise PipelineError(tr("Unknown source type {kind}", kind=kind))


def audio_bin(channel, app_sink=None):
    """The bin that captures an audio channel or source, at 48 kHz stereo.

    Args:
        channel: The channel or audio source config.
        app_sink: Record from this app sink's monitor instead of the configured device.

    Returns:
        The bin, its volume element for fader and mute, and a second volume element
        the engine uses to silence audio sources that aren't in the visible scene.
    """
    source = make("pulsesrc")
    if app_sink:
        device = f"{app_sink}.monitor"
    else:
        device = capture_device(channel["kind"], channel.get("device", ""))
    if device:
        set_prop(source, "device", device)
    set_prop(source, "provide-clock", False)
    set_prop(source, "client-name", "TuxStudio")
    convert = make("audioconvert")
    resample = make("audioresample")
    caps = capsfilter("audio/x-raw,rate=48000,channels=2")
    volume = make("volume", f"vol-{channel['id']}")
    volume.set_property("volume", gain_to_volume(float(channel.get("gain", 0.0))))
    volume.set_property("mute", bool(channel.get("muted")))
    level = make("level", f"level-{channel['id']}", interval=50_000_000, post_messages=True)
    gate = make("volume", f"gate-{channel['id']}")
    queue = make("queue", f"aq-{channel['id']}", leaky="downstream", max_size_buffers=0, max_size_bytes=0,
                 max_size_time=300_000_000)
    elements = [source, convert, resample, caps, volume, level, gate, queue]
    bin_ = Gst.Bin.new(f"audio-{channel['id']}")
    for element in elements:
        bin_.add(element)
    link_many(*elements)
    bin_.add_pad(Gst.GhostPad.new("src", queue.get_static_pad("src")))
    return bin_, volume, gate
