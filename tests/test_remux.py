import os
import struct

import pytest

pytest.importorskip("gi")

from tuxstudio import gst  # noqa: E402
from tuxstudio.gst import Gst  # noqa: E402

gst.init()
ENCODER = next((name for name in ("x264enc", "openh264enc") if gst.has(name)), None)
AAC = next((name for name in ("avenc_aac", "fdkaacenc", "voaacenc") if gst.has(name)), None)
if not (ENCODER and AAC and gst.has("mp4mux") and gst.has("qtdemux")):
    pytest.skip("GStreamer encoders or mp4mux missing", allow_module_level=True)

from tuxstudio.outputs import remux_mp4  # noqa: E402


def top_boxes(path):
    data = open(path, "rb").read()
    boxes, offset = [], 0
    while offset < len(data):
        size, kind = struct.unpack(">I4s", data[offset:offset + 8])
        if size == 1:
            size = struct.unpack(">Q", data[offset + 8:offset + 16])[0]
        boxes.append(kind.decode())
        offset += size
    return boxes


def test_remux_turns_fragmented_mp4_into_regular_mp4(tmp_path):
    path = tmp_path / "2026-12-15 18-57-51.mp4"
    pipeline = Gst.parse_launch(
        f"videotestsrc num-buffers=90 ! video/x-raw,width=320,height=180,framerate=30/1 ! videoconvert ! "
        f"{ENCODER} ! h264parse ! queue ! mux.video_%u "
        f"audiotestsrc num-buffers=140 ! audioconvert ! {AAC} ! aacparse ! queue ! mux.audio_%u "
        "mp4mux name=mux fragment-duration=1000 ! filesink name=sink"
    )
    pipeline.get_by_name("sink").set_property("location", str(path))
    pipeline.set_state(Gst.State.PLAYING)
    pipeline.get_bus().timed_pop_filtered(30 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    pipeline.set_state(Gst.State.NULL)
    assert "moof" in top_boxes(path)
    assert remux_mp4(str(path))
    boxes = top_boxes(path)
    assert "moof" not in boxes
    assert boxes.index("moov") < boxes.index("mdat")
    assert os.listdir(tmp_path) == [path.name]
