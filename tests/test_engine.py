import copy
import os
import time

import pytest

pytest.importorskip("gi")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
QtCore = pytest.importorskip("PySide6.QtCore")

from tuxstudio import config  # noqa: E402
from tuxstudio.gst import Gst, has  # noqa: E402

Gst.init(None)
if not all(has(name) for name in ("compositor", "videotestsrc", "videoflip", "tee", "imagefreeze")):
    pytest.skip("GStreamer plugins missing", allow_module_level=True)

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="module")
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


def pump(app, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.ProcessEventsFlag.AllEvents, 20)
        time.sleep(0.005)


def wait_for(app, condition, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        pump(app, 0.05)
    return condition()


def item(item_id, source_id):
    return {"id": item_id, "source": source_id, **copy.deepcopy(config.ITEM_DEFAULTS), "w": 64, "h": 36}


@pytest.fixture
def engine(app):
    from tuxstudio.engine import Engine

    cfg = config.normalize(config.merge(config.DEFAULTS, {}))
    cfg["video"].update(width=320, height=180, fps=30, renderer="cpu")
    cfg["audio"] = []
    cfg["sources"] = [{"id": "box", "type": "color", "name": "Box", "filters": [],
                       "settings": {"color": "#ffff0000", "width": 64, "height": 36}}]
    cfg["scenes"] = [{"name": "A", "items": [item("a", "box")]}, {"name": "B", "items": [item("b", "box")]}]
    engine = Engine(cfg)
    engine.errors = []
    engine.sourceFailed.connect(lambda sid, message: engine.errors.append((sid, message)))
    engine.start()
    pump(app, 0.5)
    yield engine
    engine.stop(close_portals=True)


def branches(engine):
    return {sid: sorted(runtime.branches) for sid, runtime in engine.runtimes.items()}


def test_a_source_runs_once_for_all_scenes(app, engine):
    assert branches(engine) == {"box": ["a", "b"]}
    assert engine.errors == []


def test_rebuild_waits_for_the_old_source(app, engine):
    source = engine.find_source("box")
    engine.rebuild_source(source)
    engine.rebuild_source(source)
    assert wait_for(app, lambda: branches(engine) == {"box": ["a", "b"]} and not engine.closing)
    assert engine.errors == []


def test_removing_references(app, engine):
    engine.cfg["scenes"][1]["items"] = []
    engine.sync_source("box")
    assert branches(engine) == {"box": ["a"]}
    engine.cfg["scenes"][0]["items"] = []
    engine.sync_source("box")
    assert wait_for(app, lambda: engine.runtimes == {} and not engine.closing)


def test_rotation_and_restart(app, engine):
    engine.cfg["scenes"][0]["items"][0]["rotation"] = 90
    engine.cfg["scenes"][0]["items"][0]["flip"] = True
    engine.apply_layout()
    pump(app, 0.3)
    engine.restart()
    assert wait_for(app, lambda: branches(engine) == {"box": ["a", "b"]})
    assert engine.errors == []


def test_output_branch_only_runs_with_outputs(app, engine):
    class Output:
        def __init__(self):
            self.frames = 0

        def push_video(self, _sample):
            self.frames += 1

        def push_audio(self, _sample):
            pass

    start = engine.frames
    output = Output()
    pump(app, 0.6)
    assert engine.frames - start > 5
    assert output.frames == 0
    engine.add_output(output)
    assert wait_for(app, lambda: output.frames > 5)
    engine.remove_output(output)
    engine.set_preview_enabled(False)
    start = engine.frames
    pump(app, 0.5)
    assert engine.frames - start > 5
