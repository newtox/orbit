import time

import pytest

pytest.importorskip("gi")
pytest.importorskip("PySide6")

from PySide6.QtCore import QCoreApplication, QEventLoop  # noqa: E402

from tuxstudio import config, engine, gst, sources  # noqa: E402

gst.init()
Gst = gst.Gst


def fake_audio_bin(channel, app_sink=None):
    cid = channel["id"]
    elements = [
        gst.make("audiotestsrc", f"fake-{cid}", is_live=True, wave="sine", volume=0.3),
        gst.make("identity", f"delay-{cid}"),
        gst.make("audioconvert"),
        gst.capsfilter("audio/x-raw,rate=48000,channels=2"),
        gst.make("volume", f"vol-{cid}"),
        gst.make("volume", f"gate-{cid}"),
        gst.make("queue", f"aq-{cid}", leaky="downstream", max_size_buffers=0, max_size_bytes=0,
                 max_size_time=300_000_000),
    ]
    bin_ = Gst.Bin.new(f"audio-{cid}")
    for element in elements:
        bin_.add(element)
    gst.link_many(*elements)
    bin_.add_pad(Gst.GhostPad.new("src", elements[-1].get_static_pad("src")))
    return bin_, elements[4], elements[5]


@pytest.fixture
def running(monkeypatch):
    monkeypatch.setattr(sources, "audio_bin", fake_audio_bin)
    monkeypatch.setattr(engine, "AUDIO_REBUILD_GAP", 1.0)
    monkeypatch.setattr(engine, "AUDIO_SILENT_AFTER", 1.0)
    monkeypatch.setattr(engine, "AUDIO_LATE_FOR", 0.5)
    monkeypatch.setattr(engine, "AUDIO_RETRY_MIN", 0.5)
    app = QCoreApplication.instance() or QCoreApplication([])
    cfg = config.normalize(config.merge(config.DEFAULTS, {
        "audio": [{"id": "mic", "kind": "input", "name": "Mic", "device": "", "gain": 0.0, "muted": False}],
        "video": {"width": 160, "height": 90, "fps": 15, "renderer": "cpu"},
        "sources": [], "scenes": [{"name": "A", "items": []}],
    }))
    eng = engine.Engine(cfg)
    events = []
    eng.audioFailed.connect(lambda cid, message: events.append(("failed", cid, message)))
    eng.audioRecovered.connect(lambda cid: events.append(("recovered", cid)))
    eng.start()

    def pump(seconds, until=None):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
            if until is not None and until():
                return
            time.sleep(0.005)

    pump(1.5)
    yield eng, events, pump
    eng.stop()


def test_reports_signal(running):
    eng, _events, _pump = running
    status = eng.audio_status("mic")
    assert status["connected"] and status["age"] < 0.5 and status["peak"] > 0.1


def test_reconnects_after_error(running):
    eng, events, pump = running
    source = eng.pipeline.get_by_name("fake-mic")
    from gi.repository import GLib
    error = GLib.GError.new_literal(Gst.ResourceError.quark(), "device gone", Gst.ResourceError.NOT_FOUND)
    source.post_message(Gst.Message.new_error(source, error, "test"))
    pump(5, until=lambda: ("recovered", "mic") in events)
    assert ("recovered", "mic") in events and "mic" in eng.audio


def test_rebuilds_when_data_stops(running):
    eng, events, pump = running
    pad = eng.pipeline.get_by_name("fake-mic").get_static_pad("src")
    pad.add_probe(Gst.PadProbeType.BLOCK_DOWNSTREAM, lambda _pad, _info: Gst.PadProbeReturn.OK)
    pump(6, until=lambda: ("recovered", "mic") in events)
    assert any(event[0] == "failed" for event in events)
    pump(1)
    assert eng.audio_status("mic")["age"] < 0.5


def test_resyncs_when_audio_falls_behind(running):
    eng, events, pump = running
    eng.pipeline.get_by_name("delay-mic").set_property("sleep-time", 40000)
    pump(10, until=lambda: ("recovered", "mic") in events)
    assert any(event[0] == "failed" and "late" in event[2] for event in events)


def test_forget_stops_retrying(running):
    eng, _events, pump = running
    eng.forget_audio("mic")
    pump(2)
    assert "mic" not in eng.audio and "mic" not in eng.audio_wanted
