from .gst import Gst, PipelineError, has, make, set_prop
from .i18n import tr

VIDEO_ENCODERS = [
    ("nvcudah264enc", "NVIDIA NVENC"),
    ("nvh264enc", "NVIDIA NVENC (alt)"),
    ("vah264enc", "VA-API (AMD/Intel)"),
    ("vah264lpenc", "VA-API (Low-Power)"),
    ("x264enc", "x264 (CPU)"),
    ("openh264enc", "OpenH264 (CPU)"),
    ("vaapih264enc", "VA-API (gstreamer-vaapi)"),
]

AAC_ENCODERS = ["fdkaacenc", "avenc_aac", "voaacenc"]


def available_video():
    return [(name, label) for name, label in VIDEO_ENCODERS if has(name)]


def _configure(element, name, kbps, fps, streaming):
    gop = max(1, fps * 2)
    if name == "x264enc":
        set_prop(element, "bitrate", kbps)
        set_prop(element, "speed-preset", "veryfast")
        set_prop(element, "tune", "zerolatency")
        set_prop(element, "key-int-max", gop)
        if streaming:
            set_prop(element, "bframes", 0)
    elif name.startswith("vah264"):
        set_prop(element, "rate-control", "cbr")
        set_prop(element, "bitrate", kbps)
        set_prop(element, "key-int-max", gop)
        if streaming:
            set_prop(element, "b-frames", 0)
    elif name == "vaapih264enc":
        set_prop(element, "rate-control", "cbr")
        set_prop(element, "bitrate", kbps)
        set_prop(element, "keyframe-period", gop)
    elif name.startswith("nv"):
        set_prop(element, "rate-control", "cbr")
        set_prop(element, "rc-mode", "cbr")
        set_prop(element, "bitrate", kbps)
        set_prop(element, "gop-size", gop)
        set_prop(element, "bframes", 0)
        set_prop(element, "b-frames", 0)
    elif name == "openh264enc":
        set_prop(element, "bitrate", kbps * 1000)
        set_prop(element, "gop-size", gop)


def video(choice, kbps, fps, streaming):
    names = [name for name, _ in VIDEO_ENCODERS] if choice in ("", "auto") else [choice]
    for name in names:
        if not has(name):
            continue
        element = Gst.ElementFactory.make(name, None)
        if element is None:
            continue
        _configure(element, name, int(kbps), int(fps), streaming)
        return element
    raise PipelineError(tr("No H.264 encoder found. Install gstreamer1-plugins-ugly (x264) or "
                           "gstreamer1-plugins-bad-free (VA-API)."))


def audio(require_aac, kbps=160):
    for name in AAC_ENCODERS:
        if has(name):
            return make(name, bitrate=kbps * 1000), True
    if not require_aac and has("opusenc"):
        return make("opusenc", bitrate=kbps * 1000), False
    raise PipelineError(tr("No AAC encoder found. Install gstreamer1-libav (RPM Fusion)."))
