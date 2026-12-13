import os
import re
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from . import browser, filters, sources, transitions
from .audio import gain_to_volume
from .constants import PREVIEW_FPS
from .gst import GLib, Gst, PipelineError, capsfilter, link_many, make, request_pad, set_prop
from .i18n import tr
from .portal import MONITOR, WINDOW, ScreenCastRequest

_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?")


class Slot:
    def __init__(self, bin_, pad, feed=None, states=None):
        self.bin = bin_
        self.pad = pad
        self.feed = feed
        self.states = states or {}


class Engine(QObject):
    frame = Signal(QImage)
    level = Signal(str, list)
    sourceSize = Signal(str, int, int)
    sourceFailed = Signal(str, str)
    audioFailed = Signal(str, str)
    tokenChanged = Signal(str)
    error = Signal(str)
    transitionFinished = Signal()
    rendererFallback = Signal(str)

    def __init__(self, cfg, parent=None):
        super().__init__(parent)
        self.cfg = cfg
        self.pipeline = None
        self.comp = None
        self.amix = None
        self.preview_caps = None
        self.preview_size = (960, 540)
        self.slots = {}
        self.closing = {}
        self.audio = {}
        self.portals = {}
        self.portal_queue = []
        self.portal_busy = None
        self.outputs = []
        self.lock = threading.Lock()
        self.sizes = {}
        self.frames = 0
        self.reported = {}
        self.transition = None
        self.transition_timer = QTimer(self)
        self.transition_timer.setInterval(16)
        self.transition_timer.timeout.connect(self._step_transition)

    def gpu(self):
        return self.cfg["video"].get("renderer", "cpu") == "gpu"

    def canvas(self):
        video = self.cfg["video"]
        return int(video["width"]), int(video["height"]), int(video["fps"])

    def start(self):
        self._build()
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            if self.gpu():
                self.stop()
                self.cfg["video"]["renderer"] = "cpu"
                self.rendererFallback.emit(tr("OpenGL is not available"))
                self._build()
                if self.pipeline.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE:
                    return self._populate()
            raise PipelineError(tr("The pipeline could not be started"))
        self._populate()

    def _populate(self):
        for channel in self.cfg["audio"]:
            self.add_audio(channel)
        for scene in self.cfg["scenes"]:
            for item in scene["sources"]:
                self.add_source(item)
        self.apply_layout()

    def stop(self, close_portals=False):
        self._end_transition()
        for slot in self.slots.values():
            if slot.feed is not None:
                slot.feed.stop()
        if self.pipeline is not None:
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline.set_state(Gst.State.NULL)
        self.pipeline = None
        self.comp = None
        self.amix = None
        self.preview_caps = None
        self.slots.clear()
        self.audio.clear()
        self.portal_queue.clear()
        if close_portals:
            for portal in self.portals.values():
                portal.close()
            self.portals.clear()
            if self.portal_busy:
                self.portal_busy.close()
                self.portal_busy = None

    def restart(self):
        self.stop()
        self.start()

    def find_item(self, sid):
        for scene in self.cfg["scenes"]:
            for item in scene["sources"]:
                if item["id"] == sid:
                    return item
        return None

    def add_output(self, output):
        with self.lock:
            self.outputs.append(output)

    def remove_output(self, output):
        with self.lock:
            if output in self.outputs:
                self.outputs.remove(output)

    def _preview_caps_string(self):
        width, height = self.preview_size
        return f"video/x-raw,format=RGBx,width={width},height={height},pixel-aspect-ratio=1/1"

    def set_preview_size(self, width, height):
        canvas_w, canvas_h, _ = self.canvas()
        scale = min(1.0, width / canvas_w, height / canvas_h)
        size = (max(2, int(canvas_w * scale) // 2 * 2), max(2, int(canvas_h * scale) // 2 * 2))
        if size == self.preview_size:
            return
        self.preview_size = size
        if self.preview_caps is not None:
            self.preview_caps.set_property("caps", Gst.Caps.from_string(self._preview_caps_string()))

    def _build(self):
        width, height, fps = self.canvas()
        canvas_w, canvas_h = self.preview_size
        scale = min(1.0, canvas_w / width, canvas_h / height)
        self.preview_size = (max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2))
        pipeline = Gst.Pipeline.new("orbit")
        pipeline.use_clock(Gst.SystemClock.obtain())

        background = make("videotestsrc", is_live=True, pattern="black")
        background_caps = capsfilter(f"video/x-raw,width={width},height={height},framerate={fps}/1")
        size = f"width={width},height={height},framerate={fps}/1,pixel-aspect-ratio=1/1"
        if self.gpu():
            comp = make("glvideomixer", background="black", ignore_inactive_pads=True)
            background_chain = [background, background_caps, make("glupload"), make("glcolorconvert")]
            mixer_chain = [comp, capsfilter(f"video/x-raw(memory:GLMemory),{size}"), make("gldownload")]
        else:
            comp = make("compositor", background="black", ignore_inactive_pads=True)
            background_chain = [background, background_caps]
            mixer_chain = [comp, capsfilter(f"video/x-raw,{size}")]
        tee = make("tee", allow_not_linked=True)

        preview_queue = make("queue", leaky="downstream", max_size_buffers=1, max_size_bytes=0, max_size_time=0)
        preview_rate = make("videorate", drop_only=True, max_rate=min(fps, PREVIEW_FPS))
        preview_scale = make("videoscale")
        preview_convert = make("videoconvert", n_threads=0)
        preview_caps = capsfilter(self._preview_caps_string())
        set_prop(preview_caps, "caps-change-mode", "delayed")
        preview_sink = make("appsink", emit_signals=True, sync=False, max_buffers=1, drop=True)

        out_queue = make("queue", leaky="downstream", max_size_buffers=8, max_size_bytes=0, max_size_time=0)
        out_convert = make("videoconvert", n_threads=0)
        out_caps = capsfilter(f"video/x-raw,format=I420,width={width},height={height},framerate={fps}/1")
        out_sink = make("appsink", emit_signals=True, sync=False, max_buffers=8, drop=True)

        silence = make("audiotestsrc", is_live=True, wave="silence")
        silence_caps = capsfilter("audio/x-raw,rate=48000,channels=2")
        amix = make("audiomixer")
        mix_caps = capsfilter("audio/x-raw,rate=48000,channels=2")
        mix_convert = make("audioconvert")
        audio_caps = capsfilter("audio/x-raw,format=S16LE,rate=48000,channels=2,layout=interleaved")
        audio_sink = make("appsink", emit_signals=True, sync=False, max_buffers=0, drop=False)

        for element in (
            *background_chain, *mixer_chain[1:], comp, tee,
            preview_queue, preview_rate, preview_scale, preview_convert, preview_caps, preview_sink,
            out_queue, out_convert, out_caps, out_sink,
            silence, silence_caps, amix, mix_caps, mix_convert, audio_caps, audio_sink,
        ):
            pipeline.add(element)

        link_many(*background_chain)
        background_pad = request_pad(comp, "sink_%u")
        background_chain[-1].get_static_pad("src").link(background_pad)
        background_pad.set_property("zorder", 0)
        link_many(*mixer_chain, tee)
        link_many(tee, preview_queue, preview_rate, preview_scale, preview_convert, preview_caps, preview_sink)
        preview_queue.get_static_pad("src").add_probe(Gst.PadProbeType.EVENT_UPSTREAM, self._keep_mixer_caps)
        link_many(tee, out_queue, out_convert, out_caps, out_sink)
        link_many(silence, silence_caps, amix, mix_caps, mix_convert, audio_caps, audio_sink)

        preview_sink.connect("new-sample", self._on_preview)
        out_sink.connect("new-sample", self._on_video_out)
        audio_sink.connect("new-sample", self._on_audio_out)

        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._on_message)

        self.pipeline = pipeline
        self.comp = comp
        self.amix = amix
        self.preview_caps = preview_caps

    def _keep_mixer_caps(self, _pad, info):
        event = info.get_event()
        if event is not None and event.type == Gst.EventType.RECONFIGURE:
            return Gst.PadProbeReturn.DROP
        return Gst.PadProbeReturn.OK

    def _on_preview(self, sink):
        sample = sink.emit("pull-sample")
        if sample is None:
            return Gst.FlowReturn.OK
        structure = sample.get_caps().get_structure(0)
        width = structure.get_value("width")
        height = structure.get_value("height")
        buffer = sample.get_buffer()
        ok, info = buffer.map(Gst.MapFlags.READ)
        if ok:
            try:
                data = bytes(info.data)
            finally:
                buffer.unmap(info)
            image = QImage(data, width, height, width * 4, QImage.Format.Format_RGBX8888).copy()
            self.frame.emit(image)
        return Gst.FlowReturn.OK

    def _on_video_out(self, sink):
        sample = sink.emit("pull-sample")
        if sample is not None:
            self.frames += 1
            with self.lock:
                outputs = list(self.outputs)
            for output in outputs:
                output.push_video(sample)
        return Gst.FlowReturn.OK

    def _on_audio_out(self, sink):
        sample = sink.emit("pull-sample")
        if sample is not None:
            with self.lock:
                outputs = list(self.outputs)
            for output in outputs:
                output.push_audio(sample)
        return Gst.FlowReturn.OK

    def add_source(self, item):
        if self.pipeline is None:
            return
        sid = item["id"]
        if sid in self.closing:
            self.closing[sid]["waiters"].append(lambda: self._add_when_free(item))
            return
        if item["type"] in sources.CAPTURE_TYPES:
            portal = self.portals.get(sid)
            if portal is not None and portal.ready:
                self._attach_pipewire(item, portal)
                return
            if self.portal_busy is not None and self.portal_busy.sid == sid:
                return
            if any(queued["id"] == sid for queued in self.portal_queue):
                return
            self.portal_queue.append(item)
            self._next_portal()
            return
        if item["type"] == "webcam":
            holder = self._camera_holder(item)
            if holder is not None:
                self.sourceFailed.emit(sid, tr("The camera is already used by the source “{name}”.",
                                               name=holder["name"]))
                return
        try:
            if item["type"] == "browser":
                self._attach_browser(item)
            else:
                self._attach(sid, sources.build(item, self.canvas()[2]), item=item)
        except PipelineError as exc:
            self.sourceFailed.emit(sid, str(exc))

    def _camera_holder(self, item):
        device = item["settings"].get("device", "")
        path = item["settings"].get("path", "")
        for sid in self.slots:
            other = self.find_item(sid)
            if other is None or other is item or other["type"] != "webcam":
                continue
            same_device = device and other["settings"].get("device", "") == device
            same_default = not device and not other["settings"].get("device", "") and path == other["settings"].get(
                "path", "")
            if same_device or same_default:
                return other
        return None

    def _add_when_free(self, item):
        if self.find_item(item["id"]) is item and item["id"] not in self.slots:
            self.add_source(item)

    def remove_source(self, sid):
        self.sizes.pop(sid, None)
        portal = self.portals.pop(sid, None)
        if portal is not None:
            portal.close()
        self.portal_queue = [item for item in self.portal_queue if item["id"] != sid]
        if self.portal_busy is not None and self.portal_busy.sid == sid:
            self.portal_busy.close()
            self.portal_busy = None
            self._next_portal()
        self._detach(sid)

    def rebuild_source(self, item):
        self.remove_source(item["id"])
        self.add_source(item)
        self.apply_layout()

    def update_filters(self, item):
        slot = self.slots.get(item["id"])
        if slot is not None:
            for flt in filters.active(item):
                filters.apply(slot.bin, flt, slot.states)
        self.apply_layout()

    def reload_browser(self, sid):
        slot = self.slots.get(sid)
        if slot is not None and slot.feed is not None:
            slot.feed.reload()

    def _attach_browser(self, item):
        if not browser.available():
            raise PipelineError(tr("Browser sources need QtWebEngine (python3-pyside6 with WebEngine)."))
        settings = item["settings"]
        fps = max(1, min(int(settings.get("fps", 30)), self.canvas()[2]))
        bin_, appsrc = sources.appsrc_bin(item["id"], int(settings["width"]), int(settings["height"]), fps)
        feed = browser.BrowserFeed(settings, appsrc, self)
        self._attach(item["id"], bin_, feed, item)

    def _next_portal(self):
        if self.portal_busy is not None or not self.portal_queue:
            return
        item = self.portal_queue.pop(0)
        settings = item["settings"]
        request = ScreenCastRequest(
            item["id"],
            WINDOW if item["type"] == "window" else MONITOR,
            settings.get("restore_token", ""),
            settings.get("cursor", True),
            self._portal_done,
            self._portal_failed,
        )
        self.portal_busy = request
        request.start()

    def _portal_done(self, request, token):
        if self.portal_busy is request:
            self.portal_busy = None
        item = self.find_item(request.sid)
        if item is None:
            request.close()
        else:
            self.portals[request.sid] = request
            if token:
                item["settings"]["restore_token"] = token
                self.tokenChanged.emit(request.sid)
            if self.pipeline is not None:
                self._attach_pipewire(item, request)
                self.apply_layout()
        self._next_portal()

    def _portal_failed(self, request, message, _cancelled):
        if self.portal_busy is request:
            self.portal_busy = None
        self.sourceFailed.emit(request.sid, message)
        self._next_portal()

    def _attach_pipewire(self, item, portal):
        try:
            self._attach(item["id"], sources.pipewire_bin(item["id"], os.dup(portal.fd), portal.node_id), item=item)
        except PipelineError as exc:
            self.sourceFailed.emit(item["id"], str(exc))

    def _attach(self, sid, bin_, feed=None, item=None):
        if sid in self.slots:
            self._detach(sid)
        states = {}
        if item is not None:
            sources.attach_filters(bin_, item, states)
        if self.gpu():
            sources.attach_gpu(bin_)
        self.pipeline.add(bin_)
        pad = request_pad(self.comp, "sink_%u")
        pad.set_property("alpha", 0.0)
        ghost = bin_.get_static_pad("src")
        self._watch_caps(sid, ghost)
        if ghost.link(pad) != Gst.PadLinkReturn.OK:
            self.pipeline.remove(bin_)
            self.comp.release_request_pad(pad)
            if feed is not None:
                feed.stop()
            raise PipelineError(tr("The source could not be connected to the compositor"))
        self.slots[sid] = Slot(bin_, pad, feed, states)
        self.apply_layout()
        if not bin_.sync_state_with_parent():
            self._detach(sid)
            self._resume()

    def _detach(self, sid):
        slot = self.slots.pop(sid, None)
        if slot is None:
            return
        closing = self.closing.setdefault(sid, {"pending": 0, "waiters": []})
        closing["pending"] += 1
        if slot.feed is not None:
            slot.feed.stop()
        bin_, pad = slot.bin, slot.pad
        pipeline = self.pipeline
        comp = self.comp
        ghost = bin_.get_static_pad("src")
        finished = [False]

        def finish():
            if finished[0]:
                return False
            finished[0] = True
            if ghost.is_linked():
                ghost.unlink(pad)
            if comp is not None and pad.get_parent() is comp:
                comp.release_request_pad(pad)
            if pipeline is not None and bin_.get_parent() is pipeline:
                pipeline.remove(bin_)

            def shutdown(element):
                element.set_state(Gst.State.NULL)
                GLib.idle_add(self._closed, sid, closing)

            bin_.call_async(shutdown)
            return False

        def on_idle(probe_pad, _info):
            if probe_pad.is_linked():
                probe_pad.unlink(pad)
            GLib.idle_add(finish)
            return Gst.PadProbeReturn.REMOVE

        ghost.add_probe(Gst.PadProbeType.IDLE, on_idle)
        GLib.timeout_add(1000, finish)

    def _closed(self, sid, closing):
        closing["pending"] -= 1
        if closing["pending"] > 0:
            return False
        if self.closing.get(sid) is closing:
            del self.closing[sid]
        for waiter in closing["waiters"]:
            waiter()
        return False

    def _watch_caps(self, sid, pad):
        def probe(_pad, info):
            event = info.get_event()
            if event is not None and event.type == Gst.EventType.CAPS:
                structure = event.parse_caps().get_structure(0)
                has_w, width = structure.get_int("width")
                has_h, height = structure.get_int("height")
                if has_w and has_h:
                    self.sizes[sid] = (width, height)
                    self.sourceSize.emit(sid, width, height)
            return Gst.PadProbeReturn.OK

        pad.add_probe(Gst.PadProbeType.EVENT_DOWNSTREAM, probe)

    def transition_to(self, index, kind, duration):
        previous = self.cfg["current_scene"]
        self._end_transition()
        self.cfg["current_scene"] = index
        if kind == "cut" or duration <= 0 or index == previous:
            self.apply_layout()
            self.transitionFinished.emit()
            return
        self.transition = (previous, kind, max(1, duration) / 1000.0, time.monotonic())
        self.apply_layout()
        self.transition_timer.start()

    def _step_transition(self):
        if self.transition is None:
            self.transition_timer.stop()
            return
        _previous, _kind, duration, started = self.transition
        if time.monotonic() - started >= duration:
            self._end_transition()
            self.transitionFinished.emit()
        else:
            self.apply_layout()

    def _end_transition(self):
        self.transition_timer.stop()
        if self.transition is not None:
            self.transition = None
            self.apply_layout()

    def transitioning(self):
        return self.transition is not None

    def apply_layout(self):
        active = self.cfg["current_scene"]
        width = self.canvas()[0]
        old_scene, old_alpha, old_dx, new_alpha, new_dx = None, 0.0, 0, 1.0, 0
        if self.transition is not None:
            old_scene, kind, duration, started = self.transition
            progress = (time.monotonic() - started) / duration
            old_alpha, old_dx, new_alpha, new_dx = transitions.state(kind, progress, width)
        for index, scene in enumerate(self.cfg["scenes"]):
            count = len(scene["sources"])
            if index == active:
                alpha, dx, base = new_alpha, new_dx, 2000
            elif index == old_scene:
                alpha, dx, base = old_alpha, old_dx, 1000
            else:
                alpha, dx, base = 0.0, 0, 1
            for position, item in enumerate(scene["sources"]):
                slot = self.slots.get(item["id"])
                if slot is None:
                    continue
                pad = slot.pad
                shown = alpha * filters.opacity(item) if item.get("visible", True) else 0.0
                pad.set_property("xpos", int(item["x"]) + dx)
                pad.set_property("ypos", int(item["y"]))
                pad.set_property("width", max(0, int(item["w"])))
                pad.set_property("height", max(0, int(item["h"])))
                pad.set_property("zorder", base + count - position)
                pad.set_property("alpha", float(shown))

    def add_audio(self, channel):
        if self.pipeline is None:
            return
        try:
            bin_, volume = sources.audio_bin(channel)
        except PipelineError as exc:
            self.error.emit(str(exc))
            return
        if self.pipeline.get_by_name(bin_.get_name()) is not None:
            return
        self.pipeline.add(bin_)
        pad = request_pad(self.amix, "sink_%u")
        bin_.get_static_pad("src").link(pad)
        self.audio[channel["id"]] = (bin_, pad, volume)
        if not bin_.sync_state_with_parent():
            self.remove_audio(channel["id"])
            self._resume()

    def remove_audio(self, cid):
        entry = self.audio.pop(cid, None)
        if entry is None:
            return
        bin_, pad, _volume = entry
        bin_.set_state(Gst.State.NULL)
        if self.pipeline is not None and bin_.get_parent() is self.pipeline:
            self.pipeline.remove(bin_)
        if self.amix is not None and pad.get_parent() is self.amix:
            self.amix.release_request_pad(pad)

    def rebuild_audio(self, channel):
        self.remove_audio(channel["id"])
        self.add_audio(channel)

    def set_gain(self, cid, gain):
        if cid in self.audio:
            self.audio[cid][2].set_property("volume", gain_to_volume(gain))

    def set_mute(self, cid, muted):
        if cid in self.audio:
            self.audio[cid][2].set_property("mute", bool(muted))

    def _owner(self, obj):
        while obj is not None:
            name = obj.get_name() or ""
            if isinstance(obj, Gst.Bin):
                if name.startswith("src-"):
                    sid = name[4:].rsplit("-", 1)[0]
                    slot = self.slots.get(sid)
                    if slot is None or slot.bin is not obj:
                        return "stale", sid
                    return "source", sid
                if name.startswith("audio-"):
                    return "audio", name[6:]
            obj = obj.get_parent()
        return None, None

    def _first_report(self, key):
        now = time.monotonic()
        if now - self.reported.get(key, 0) < 3:
            return False
        self.reported[key] = now
        return True

    def _resume(self):
        if self.pipeline is not None:
            self.pipeline.set_state(Gst.State.PLAYING)
        return False

    def _peaks(self, structure):
        try:
            values = [float(v) for v in structure.get_value("peak")]
        except (TypeError, ValueError):
            text = structure.to_string()
            part = text.split("peak=", 1)[-1].split(">", 1)[0]
            values = [float(v) for v in _NUMBER.findall(part)]
        return [v if v == v else -100.0 for v in values] or [-100.0]

    def _on_message(self, _bus, message):
        kind = message.type
        if kind == Gst.MessageType.ERROR:
            err, _debug = message.parse_error()
            if self.gpu() and self._is_gl(message.src):
                GLib.idle_add(self._fallback_to_cpu, err.message)
                return
            kind, owner = self._owner(message.src)
            if kind == "source":
                if self._first_report(owner):
                    self.sourceFailed.emit(owner, err.message)
                GLib.idle_add(self._drop_failed, owner, self.slots[owner].bin)
            elif kind == "stale":
                return
            elif kind == "audio":
                if self._first_report(owner):
                    self.audioFailed.emit(owner, err.message)
                GLib.idle_add(self._drop_audio, owner)
            else:
                self.error.emit(err.message)
        elif kind == Gst.MessageType.ELEMENT:
            structure = message.get_structure()
            if structure is not None and structure.get_name() == "level":
                name = message.src.get_name() or ""
                if name.startswith("level-"):
                    self.level.emit(name[6:], self._peaks(structure))

    def _is_gl(self, obj):
        factory = obj.get_factory() if isinstance(obj, Gst.Element) else None
        return factory is not None and factory.get_name().startswith("gl")

    def _fallback_to_cpu(self, message):
        if not self.gpu():
            return False
        self.cfg["video"]["renderer"] = "cpu"
        self.restart()
        self.rendererFallback.emit(message)
        return False

    def _drop_failed(self, sid, bin_=None):
        slot = self.slots.get(sid)
        if bin_ is not None and (slot is None or slot.bin is not bin_):
            return False
        self._detach(sid)
        portal = self.portals.pop(sid, None)
        if portal is not None:
            portal.close()
        GLib.timeout_add(50, self._resume)
        return False

    def _drop_audio(self, cid):
        self.remove_audio(cid)
        return self._resume()
