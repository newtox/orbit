import array
import os
import re
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

from . import app_audio, browser, filters, sources, transitions
from .audio import gain_to_volume
from .constants import PREVIEW_FPS
from .gst import GLib, Gst, PipelineError, capsfilter, link_many, make, request_pad, set_prop
from .i18n import tr
from .portal import MONITOR, WINDOW, ScreenCastRequest

AUDIO_RETRY_MIN = 2.0
AUDIO_RETRY_MAX = 10.0
AUDIO_REBUILD_GAP = 10.0
AUDIO_SILENT_AFTER = 3.0
AUDIO_LATE_LIMIT = 0.5
AUDIO_LATE_FOR = 2.0
_SAMPLE_FORMATS = {"S16LE": ("h", 32768.0), "S32LE": ("i", 2147483648.0), "F32LE": ("f", 1.0), "F64LE": ("d", 1.0)}


class AudioMonitor:
    def __init__(self, engine):
        self.engine = engine
        self.created = time.monotonic()
        self.last_buffer = None
        self.peak = None
        self.peak_at = 0.0
        self.lateness = 0.0
        self.late_since = None
        self.count = 0
        self.format = None

    def on_level_buffer(self, pad, info):
        """Measures the channel's peak from every fifth buffer, in the streaming thread.
        The peak is held for a second, so short spikes stay visible in tuxstudio ctl.
        """
        self.count += 1
        if self.count % 5:
            return Gst.PadProbeReturn.OK
        if self.format is None:
            caps = pad.get_current_caps()
            name = caps.get_structure(0).get_string("format") if caps is not None else None
            self.format = _SAMPLE_FORMATS.get(name, False)
        if not self.format:
            return Gst.PadProbeReturn.OK
        buffer = info.get_buffer()
        ok, mapped = buffer.map(Gst.MapFlags.READ)
        if not ok:
            return Gst.PadProbeReturn.OK
        try:
            samples = array.array(self.format[0])
            data = bytes(mapped.data)
            samples.frombytes(data[:len(data) - len(data) % samples.itemsize])
        finally:
            buffer.unmap(mapped)
        peak = max((abs(value) for value in samples), default=0) / self.format[1]
        now = time.monotonic()
        if self.peak is None or peak >= self.peak or now - self.peak_at > 1.0:
            self.peak = peak
            self.peak_at = now
        return Gst.PadProbeReturn.OK

    def on_mixer_buffer(self, pad, info):
        """Notes when the channel's audio last reached the mixer and how late it was against the pipeline clock."""
        now = time.monotonic()
        self.last_buffer = now
        pipeline = self.engine.pipeline
        clock = pipeline.get_clock() if pipeline is not None else None
        buffer = info.get_buffer()
        if clock is None or buffer.pts == Gst.CLOCK_TIME_NONE:
            return Gst.PadProbeReturn.OK
        event = pad.get_sticky_event(Gst.EventType.SEGMENT, 0)
        if event is None:
            return Gst.PadProbeReturn.OK
        running = event.parse_segment().to_running_time(Gst.Format.TIME, buffer.pts)
        if running == Gst.CLOCK_TIME_NONE or running < 0:
            return Gst.PadProbeReturn.OK
        current = clock.get_time() - pipeline.get_base_time()
        self.lateness = (current - running) / Gst.SECOND
        if self.lateness > AUDIO_LATE_LIMIT:
            if self.late_since is None:
                self.late_since = now
        else:
            self.late_since = None
        return Gst.PadProbeReturn.OK

    def problem(self, now):
        """What's wrong with the channel, as a message, or None if it's fine.
        Reports when no audio arrives any more or it has been too late for a while.
        """
        if now - self.created < AUDIO_SILENT_AFTER:
            return None
        if self.last_buffer is None or now - self.last_buffer > AUDIO_SILENT_AFTER:
            return tr("no audio data arrives any more, reconnecting")
        if self.late_since is not None and now - self.late_since > AUDIO_LATE_FOR:
            return tr("audio arrives {ms} ms late, resynchronising", ms=int(self.lateness * 1000))
        return None

    def status(self):
        """The channel's state for tuxstudio ctl: when audio last arrived, its peak and how late it is."""
        now = time.monotonic()
        age = None if self.last_buffer is None else now - self.last_buffer
        peak = self.peak if self.peak is not None and now - self.peak_at < 3 else None
        return {"connected": True, "age": age, "peak": peak, "late": self.lateness}


_NUMBER = re.compile(r"-?\d+(?:\.\d+)?(?:e[-+]?\d+)?")


class Branch:
    def __init__(self, queue, flip, flippable, tee_pad, ghost, pad):
        self.queue = queue
        self.flip = flip
        self.flippable = flippable
        self.tee_pad = tee_pad
        self.ghost = ghost
        self.pad = pad
        self.direction = "identity"


class SourceRuntime:
    def __init__(self, bin_, tee, feed=None, states=None):
        self.bin = bin_
        self.tee = tee
        self.feed = feed
        self.states = states or {}
        self.branches = {}


class Engine(QObject):
    frame = Signal(QImage)
    level = Signal(str, list)
    sourceSize = Signal(str, int, int)
    sourceFailed = Signal(str, str)
    audioFailed = Signal(str, str)
    audioRecovered = Signal(str)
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
        self.preview_valve = None
        self.out_valve = None
        self.preview_enabled = True
        self.preview_size = (960, 540)
        self.runtimes = {}
        self.closing = {}
        self.force_cpu = False
        self.audio = {}
        self.app_audio = app_audio.AppAudio()
        self.app_timer = QTimer(self)
        self.app_timer.setInterval(2000)
        self.app_timer.timeout.connect(self.app_audio.relink_async)
        if app_audio.available():
            app_audio.cleanup_stale()
            self.app_timer.start()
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
        self.audio_wanted = {}
        self.audio_monitors = {}
        self.audio_retry = {}
        self.audio_timer = QTimer(self)
        self.audio_timer.setInterval(1000)
        self.audio_timer.timeout.connect(self._supervise_audio)

    def gpu(self):
        """Whether the canvas is mixed on the GPU. Falls back to the CPU if OpenGL failed."""
        return self.cfg["video"].get("renderer", "cpu") == "gpu" and not self.force_cpu

    def canvas(self):
        """The canvas width, height and frame rate."""
        video = self.cfg["video"]
        return int(video["width"]), int(video["height"]), int(video["fps"])

    def start(self):
        """Builds and starts the pipeline, then adds the audio channels and sources.
        If the GPU renderer can't start, it retries on the CPU.

        Raises:
            PipelineError: If the pipeline can't be started at all.
        """
        self._build()
        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            if self.gpu():
                self.stop()
                self.force_cpu = True
                self.rendererFallback.emit(tr("OpenGL is not available"))
                self._build()
                if self.pipeline.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE:
                    return self._populate()
            raise PipelineError(tr("The pipeline could not be started"))
        self._populate()

    def _populate(self):
        """Adds the audio channels and every source used in a scene, and applies the layout."""
        self.audio_timer.start()
        for channel in self.cfg["audio"]:
            self.add_audio(channel)
        for source in self.cfg["sources"]:
            if self.items_of(source["id"]):
                self.add_source(source)
        self.apply_layout()

    def stop(self, close_portals=False):
        """Stops the pipeline and drops all sources and channels.
        With close_portals, the screen sharing sessions and app sinks are ended too,
        otherwise they're kept for a quick restart.
        """
        self._end_transition()
        self.audio_timer.stop()
        self.audio_wanted.clear()
        self.audio_monitors.clear()
        self.audio_retry.clear()
        for runtime in self.runtimes.values():
            if runtime.feed is not None:
                runtime.feed.stop()
        if self.pipeline is not None:
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline.set_state(Gst.State.NULL)
        self.pipeline = None
        self.comp = None
        self.amix = None
        self.preview_caps = None
        self.preview_valve = None
        self.out_valve = None
        self.runtimes.clear()
        self.audio.clear()
        self.portal_queue.clear()
        if close_portals:
            self.app_timer.stop()
            self.app_audio.release_all()
            for portal in self.portals.values():
                portal.close()
            self.portals.clear()
            if self.portal_busy:
                self.portal_busy.close()
                self.portal_busy = None

    def restart(self):
        """Rebuilds the pipeline, e.g. after the canvas size changed."""
        self.stop()
        self.start()

    def find_source(self, source_id):
        """The source with this ID, or None."""
        for source in self.cfg["sources"]:
            if source["id"] == source_id:
                return source
        return None

    def find_item(self, item_id):
        """The scene item with this ID in any scene, or None."""
        for scene in self.cfg["scenes"]:
            for item in scene["items"]:
                if item["id"] == item_id:
                    return item
        return None

    def items_of(self, source_id):
        """All scene items that show this source, in any scene."""
        return [item for scene in self.cfg["scenes"] for item in scene["items"] if item["source"] == source_id]

    def add_output(self, output):
        """Starts feeding frames and audio to a stream or recording."""
        with self.lock:
            self.outputs.append(output)
        self._update_out_valve()

    def remove_output(self, output):
        """Stops feeding the output. Without outputs, no frames are encoded."""
        with self.lock:
            if output in self.outputs:
                self.outputs.remove(output)
        self._update_out_valve()

    def _preview_caps_string(self):
        width, height = self.preview_size
        return f"video/x-raw,format=RGBx,width={width},height={height},pixel-aspect-ratio=1/1"

    def set_preview_size(self, width, height):
        """Scales the preview to fit the widget, at most the canvas size, with even sizes."""
        canvas_w, canvas_h, _ = self.canvas()
        scale = min(1.0, width / canvas_w, height / canvas_h)
        size = (max(2, int(canvas_w * scale) // 2 * 2), max(2, int(canvas_h * scale) // 2 * 2))
        if size == self.preview_size:
            return
        self.preview_size = size
        if self.preview_caps is not None:
            self.preview_caps.set_property("caps", Gst.Caps.from_string(self._preview_caps_string()))

    def _build(self):
        """Builds the main pipeline: a black background and the compositor (GPU or CPU),
        split into a scaled preview and the full-size output for streaming and recording,
        plus an audio mixer that always has silence in it, so audio flows without channels too.
        """
        width, height, fps = self.canvas()
        canvas_w, canvas_h = self.preview_size
        scale = min(1.0, canvas_w / width, canvas_h / height)
        self.preview_size = (max(2, int(width * scale) // 2 * 2), max(2, int(height * scale) // 2 * 2))
        pipeline = Gst.Pipeline.new("tuxstudio")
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
        preview_valve = make("valve", drop=not self.preview_enabled, drop_mode="forward-sticky-events")
        preview_rate = make("videorate", drop_only=True, max_rate=min(fps, PREVIEW_FPS))
        preview_scale = make("videoscale")
        preview_convert = make("videoconvert", n_threads=0)
        preview_caps = capsfilter(self._preview_caps_string())
        set_prop(preview_caps, "caps-change-mode", "delayed")
        preview_sink = make("appsink", emit_signals=True, sync=False, max_buffers=1, drop=True, **{"async": False})

        out_queue = make("queue", leaky="downstream", max_size_buffers=8, max_size_bytes=0, max_size_time=0)
        with self.lock:
            idle = not self.outputs
        out_valve = make("valve", drop=idle, drop_mode="forward-sticky-events")
        out_convert = make("videoconvert", n_threads=0)
        out_caps = capsfilter(f"video/x-raw,format=I420,width={width},height={height},framerate={fps}/1")
        out_sink = make("appsink", emit_signals=True, sync=False, max_buffers=8, drop=True, **{"async": False})

        silence = make("audiotestsrc", is_live=True, wave="silence")
        silence_caps = capsfilter("audio/x-raw,rate=48000,channels=2")
        amix = make("audiomixer")
        mix_caps = capsfilter("audio/x-raw,rate=48000,channels=2")
        mix_convert = make("audioconvert")
        audio_caps = capsfilter("audio/x-raw,format=S16LE,rate=48000,channels=2,layout=interleaved")
        audio_sink = make("appsink", emit_signals=True, sync=False, max_buffers=0, drop=False)

        for element in (
            *background_chain, *mixer_chain[1:], comp, tee,
            preview_queue, preview_valve, preview_rate, preview_scale, preview_convert, preview_caps, preview_sink,
            out_queue, out_valve, out_convert, out_caps, out_sink,
            silence, silence_caps, amix, mix_caps, mix_convert, audio_caps, audio_sink,
        ):
            pipeline.add(element)

        link_many(*background_chain)
        background_pad = request_pad(comp, "sink_%u")
        background_chain[-1].get_static_pad("src").link(background_pad)
        background_pad.set_property("zorder", 0)
        link_many(*mixer_chain, tee)
        tee.get_static_pad("sink").add_probe(Gst.PadProbeType.BUFFER, self._count_frame)
        link_many(tee, preview_queue, preview_valve, preview_rate, preview_scale, preview_convert, preview_caps,
                  preview_sink)
        preview_queue.get_static_pad("src").add_probe(Gst.PadProbeType.EVENT_UPSTREAM, self._keep_mixer_caps)
        link_many(tee, out_queue, out_valve, out_convert, out_caps, out_sink)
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
        self.preview_valve = preview_valve
        self.out_valve = out_valve

    def _count_frame(self, _pad, _info):
        """Counts mixed frames, for the FPS display."""
        self.frames += 1
        return Gst.PadProbeReturn.OK

    def set_preview_enabled(self, enabled):
        """Turns the preview on or off. Off saves the CPU time for scaling and drawing it."""
        self.preview_enabled = bool(enabled)
        if self.preview_valve is not None:
            self.preview_valve.set_property("drop", not self.preview_enabled)

    def _update_out_valve(self):
        """Only lets frames through to the encoders while there is an output."""
        with self.lock:
            idle = not self.outputs
        if self.out_valve is not None:
            self.out_valve.set_property("drop", idle)

    # Resizing the preview changes only the preview caps. Its RECONFIGURE event must not reach
    # the mixer, otherwise the whole canvas renegotiates and the stream/recording is disturbed.
    def _keep_mixer_caps(self, _pad, info):
        event = info.get_event()
        if event is not None and event.type == Gst.EventType.RECONFIGURE:
            return Gst.PadProbeReturn.DROP
        return Gst.PadProbeReturn.OK

    def _on_preview(self, sink):
        """Turns a preview frame into a QImage for the preview widget. Runs in the streaming thread."""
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
        """Hands a mixed frame to every running output."""
        sample = sink.emit("pull-sample")
        if sample is not None:
            with self.lock:
                outputs = list(self.outputs)
            for output in outputs:
                output.push_video(sample)
        return Gst.FlowReturn.OK

    def _on_audio_out(self, sink):
        """Hands mixed audio to every running output."""
        sample = sink.emit("pull-sample")
        if sample is not None:
            with self.lock:
                outputs = list(self.outputs)
            for output in outputs:
                output.push_audio(sample)
        return Gst.FlowReturn.OK

    def sync_source(self, source_id):
        """Brings the pipeline in line with the source after its scene items changed:
        adds it, removes it if no scene uses it, or updates its branches.
        """
        source = self.find_source(source_id)
        if source is None or not self.items_of(source_id):
            self.remove_source(source_id)
        elif sources.is_audio(source):
            self.add_source(source)
        elif source_id in self.runtimes:
            self._sync_branches(source_id)
        else:
            self.add_source(source)
        self.apply_layout()

    def add_source(self, source):
        """Adds a source to the pipeline. Screen and window captures wait for the portal one at a time.
        A source that's still shutting down is added once it's gone. A camera can only be used by one source.
        """
        if self.pipeline is None:
            return
        sid = source["id"]
        if sources.is_audio(source):
            if sid not in self.audio:
                self.add_audio(source)
            self.apply_layout()
            return
        if sid in self.runtimes:
            self._sync_branches(sid)
            return
        if sid in self.closing:
            self.closing[sid]["waiters"].append(lambda: self._add_when_free(source))
            return
        if source["type"] in sources.CAPTURE_TYPES:
            portal = self.portals.get(sid)
            if portal is not None and portal.ready:
                self._attach_pipewire(source, portal)
                return
            if self.portal_busy is not None and self.portal_busy.sid == sid:
                return
            if any(queued["id"] == sid for queued in self.portal_queue):
                return
            self.portal_queue.append(source)
            self._next_portal()
            return
        if source["type"] == "webcam":
            holder = self._camera_holder(source)
            if holder is not None:
                self.sourceFailed.emit(sid, tr("The camera is already used by the source “{name}”.",
                                               name=holder["name"]))
                return
        try:
            if source["type"] == "browser":
                self._attach_browser(source)
            else:
                self._attach(sid, sources.build(source, self.canvas()[2]), source=source)
        except PipelineError as exc:
            self.sourceFailed.emit(sid, str(exc))

    def _camera_holder(self, source):
        """The other source that already uses this camera, or None."""
        device = source["settings"].get("device", "")
        path = source["settings"].get("path", "")
        for sid in self.runtimes:
            other = self.find_source(sid)
            if other is None or other is source or other["type"] != "webcam":
                continue
            other_device = other["settings"].get("device", "")
            if (device and other_device == device) or (
                    not device and not other_device and path == other["settings"].get("path", "")):
                return other
        return None

    def _add_when_free(self, source):
        """Adds the source after its old bin has shut down, if it's still wanted."""
        sid = source["id"]
        if self.find_source(sid) is source and sid not in self.runtimes and self.items_of(sid):
            self.add_source(source)
            self.apply_layout()

    def remove_source(self, sid):
        """Removes the source from the pipeline and ends its screen sharing session and audio."""
        if (sid in self.audio or sid in self.audio_wanted) and sid not in {c["id"] for c in self.cfg["audio"]}:
            self.forget_audio(sid)
        self.sizes.pop(sid, None)
        portal = self.portals.pop(sid, None)
        if portal is not None:
            portal.close()
        self.portal_queue = [source for source in self.portal_queue if source["id"] != sid]
        if self.portal_busy is not None and self.portal_busy.sid == sid:
            self.portal_busy.close()
            self.portal_busy = None
            self._next_portal()
        self._detach(sid)

    def rebuild_source(self, source):
        """Rebuilds the source from scratch, e.g. after its settings changed."""
        self.remove_source(source["id"])
        if self.items_of(source["id"]):
            self.add_source(source)
        self.apply_layout()

    def update_filters(self, source):
        """Applies changed filter parameters to the running source."""
        runtime = self.runtimes.get(source["id"])
        if runtime is not None:
            for flt in filters.active(source):
                filters.apply(runtime.bin, flt, runtime.states)
        self.apply_layout()

    def reload_browser(self, sid):
        """Reloads the browser source's page."""
        runtime = self.runtimes.get(sid)
        if runtime is not None and runtime.feed is not None:
            runtime.feed.reload()

    def _attach_browser(self, source):
        """Adds a browser source: its page is grabbed into an appsrc at up to the canvas frame rate.

        Raises:
            PipelineError: If QtWebEngine is missing.
        """
        if not browser.available():
            raise PipelineError(tr("Browser sources need QtWebEngine (python3-pyside6 with WebEngine)."))
        settings = source["settings"]
        fps = max(1, min(int(settings.get("fps", 30)), self.canvas()[2]))
        bin_, appsrc = sources.appsrc_bin(source["id"], int(settings["width"]), int(settings["height"]), fps)
        feed = browser.BrowserFeed(settings, appsrc, self)
        self._attach(source["id"], bin_, feed, source)

    def _next_portal(self):
        """Starts the next screen sharing request. The portal shows one picker at a time."""
        if self.portal_busy is not None or not self.portal_queue:
            return
        source = self.portal_queue.pop(0)
        settings = source["settings"]
        request = ScreenCastRequest(
            source["id"],
            WINDOW if source["type"] == "window" else MONITOR,
            settings.get("restore_token", ""),
            settings.get("cursor", True),
            self._portal_done,
            self._portal_failed,
        )
        self.portal_busy = request
        request.start()

    def _portal_done(self, request, token):
        """Adds the shared screen or window and saves the restore token, so the picker can be skipped next time."""
        if self.portal_busy is request:
            self.portal_busy = None
        source = self.find_source(request.sid)
        if source is None:
            request.close()
        else:
            self.portals[request.sid] = request
            if token:
                source["settings"]["restore_token"] = token
                self.tokenChanged.emit(request.sid)
            if self.pipeline is not None and self.items_of(request.sid):
                self._attach_pipewire(source, request)
                self.apply_layout()
        self._next_portal()

    def _portal_failed(self, request, message, _cancelled):
        """Reports a failed or cancelled screen sharing request and goes on with the next one."""
        if self.portal_busy is request:
            self.portal_busy = None
        self.sourceFailed.emit(request.sid, message)
        self._next_portal()

    def _attach_pipewire(self, source, portal):
        """Adds the shared stream to the pipeline, with its own copy of the PipeWire fd."""
        try:
            self._attach(source["id"], sources.pipewire_bin(source["id"], os.dup(portal.fd), portal.node_id),
                         source=source)
        except PipelineError as exc:
            self.sourceFailed.emit(source["id"], str(exc))

    def _attach(self, sid, bin_, feed=None, source=None):
        """Adds a source bin with its filters, ends it in a tee and gives each scene item its own branch.

        Raises:
            PipelineError: If the bin can't start.
        """
        if sid in self.runtimes:
            self._detach(sid)
        states = {}
        if source is not None:
            sources.attach_filters(bin_, source, states)
        if self.gpu():
            sources.attach_gpu(bin_)
        tee = sources.finish_with_tee(bin_)
        self._watch_caps(sid, tee.get_static_pad("sink"))
        self.pipeline.add(bin_)
        self.runtimes[sid] = SourceRuntime(bin_, tee, feed, states)
        if not bin_.sync_state_with_parent():
            self._detach(sid)
            self._resume()
            raise PipelineError(tr("The source could not be connected to the compositor"))
        self._sync_branches(sid)

    def _sync_branches(self, sid):
        """Adds a compositor branch for each scene item showing the source and removes the ones no longer needed."""
        runtime = self.runtimes.get(sid)
        if runtime is None:
            return
        items = self.items_of(sid)
        wanted = {item["id"] for item in items}
        for item_id in [item_id for item_id in runtime.branches if item_id not in wanted]:
            self._remove_branch(runtime, item_id)
        for item in items:
            if item["id"] not in runtime.branches:
                try:
                    self._add_branch(runtime, item)
                except PipelineError as exc:
                    self.sourceFailed.emit(sid, str(exc))
                    return
        self.apply_layout()

    def _add_branch(self, runtime, item):
        """Adds a branch from the source's tee to a new compositor pad, with its own flip element
        so each item can be rotated separately. The pad starts invisible until the layout is applied.

        Raises:
            PipelineError: If the compositor pad can't be linked.
        """
        bin_ = runtime.bin
        queue = make("queue", leaky="downstream", max_size_buffers=2, max_size_bytes=0, max_size_time=0)
        flip, flippable = sources.flip_element(self.gpu())
        bin_.add(queue)
        bin_.add(flip)
        link_many(queue, flip)
        ghost = Gst.GhostPad.new(f"out-{item['id']}", flip.get_static_pad("src"))
        ghost.set_active(True)
        bin_.add_pad(ghost)
        pad = request_pad(self.comp, "sink_%u")
        pad.set_property("alpha", 0.0)
        if ghost.link(pad) != Gst.PadLinkReturn.OK:
            self.comp.release_request_pad(pad)
            bin_.remove_pad(ghost)
            bin_.remove(flip)
            bin_.remove(queue)
            raise PipelineError(tr("The source could not be connected to the compositor"))
        flip.sync_state_with_parent()
        queue.sync_state_with_parent()
        tee_pad = request_pad(runtime.tee, "src_%u")
        tee_pad.link(queue.get_static_pad("sink"))
        runtime.branches[item["id"]] = Branch(queue, flip, flippable, tee_pad, ghost, pad)

    def _remove_branch(self, runtime, item_id):
        """Unlinks an item's branch from the tee and the compositor and removes its elements."""
        branch = runtime.branches.pop(item_id, None)
        if branch is None:
            return
        if branch.ghost.is_linked():
            branch.ghost.unlink(branch.pad)
        if self.comp is not None and branch.pad.get_parent() is self.comp:
            self.comp.release_request_pad(branch.pad)
        sink = branch.queue.get_static_pad("sink")
        if branch.tee_pad.is_linked():
            branch.tee_pad.unlink(sink)
        runtime.tee.release_request_pad(branch.tee_pad)
        for element in (branch.queue, branch.flip):
            element.set_state(Gst.State.NULL)
            runtime.bin.remove(element)
        runtime.bin.remove_pad(branch.ghost)

    def _detach(self, sid):
        """Removes the source's bin from the pipeline and shuts it down in the background,
        so a hanging device can't block the UI. Waiters run once it's gone.
        """
        runtime = self.runtimes.pop(sid, None)
        if runtime is None:
            return
        closing = self.closing.setdefault(sid, {"pending": 0, "waiters": []})
        closing["pending"] += 1
        if runtime.feed is not None:
            runtime.feed.stop()
        for branch in runtime.branches.values():
            if branch.ghost.is_linked():
                branch.ghost.unlink(branch.pad)
            if self.comp is not None and branch.pad.get_parent() is self.comp:
                self.comp.release_request_pad(branch.pad)
        runtime.branches.clear()
        bin_ = runtime.bin
        if self.pipeline is not None and bin_.get_parent() is self.pipeline:
            self.pipeline.remove(bin_)

        def shutdown(element):
            element.set_state(Gst.State.NULL)
            GLib.idle_add(self._closed, sid, closing)

        bin_.call_async(shutdown)

    def _closed(self, sid, closing):
        """Runs the waiters once all shutdowns of the source have finished, e.g. to add it again."""
        closing["pending"] -= 1
        if closing["pending"] > 0:
            return False
        if self.closing.get(sid) is closing:
            del self.closing[sid]
        for waiter in closing["waiters"]:
            waiter()
        return False

    def _watch_caps(self, sid, pad):
        """Reports the source's video size whenever it changes, e.g. for fitting it to the canvas."""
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
        """Switches to the scene with a transition. A cut, a duration of 0 or the same scene switch at once.

        Args:
            index: The scene.
            kind: The transition, see transitions.KINDS.
            duration: The duration in ms.
        """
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

    def cut_to(self, index):
        """Switches to the scene at once, also in the middle of a transition."""
        self.transition = None
        self.cfg["current_scene"] = index
        self.apply_layout()

    def _step_transition(self):
        """Advances the transition, about 60 times a second, and ends it when its time is up."""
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
        """Ends a running transition and shows the new scene fully."""
        self.transition_timer.stop()
        if self.transition is not None:
            self.transition = None
            self.apply_layout()

    def transitioning(self):
        return self.transition is not None

    def apply_layout(self):
        """Positions, sizes, stacks and fades every item's compositor pad for the current scene,
        and for the old scene during a transition. Items of other scenes are hidden.
        Audio sources are only heard as far as their scene is visible.
        """
        active = self.cfg["current_scene"]
        width = self.canvas()[0]
        old_scene, old_alpha, old_dx, new_alpha, new_dx = None, 0.0, 0, 1.0, 0
        if self.transition is not None:
            old_scene, kind, duration, started = self.transition
            progress = (time.monotonic() - started) / duration
            old_alpha, old_dx, new_alpha, new_dx = transitions.state(kind, progress, width)
        heard = {}
        for index, scene in enumerate(self.cfg["scenes"]):
            count = len(scene["items"])
            if index == active:
                alpha, dx, base = new_alpha, new_dx, 2000
            elif index == old_scene:
                alpha, dx, base = old_alpha, old_dx, 1000
            else:
                alpha, dx, base = 0.0, 0, 1
            for position, item in enumerate(scene["items"]):
                if item["source"] in self.audio and item.get("visible", True):
                    heard[item["source"]] = max(heard.get(item["source"], 0.0), alpha)
                runtime = self.runtimes.get(item["source"])
                branch = runtime.branches.get(item["id"]) if runtime is not None else None
                if branch is None:
                    continue
                source = self.find_source(item["source"])
                pad = branch.pad
                if branch.flippable:
                    wanted = sources.direction(item)
                    if wanted != branch.direction:
                        set_prop(branch.flip, "video-direction", wanted)
                        branch.direction = wanted
                visible = item.get("visible", True) and source is not None
                shown = alpha * filters.opacity(source) if visible else 0.0
                pad.set_property("xpos", int(item["x"]) + dx)
                pad.set_property("ypos", int(item["y"]))
                pad.set_property("width", max(0, int(item["w"])))
                pad.set_property("height", max(0, int(item["h"])))
                pad.set_property("zorder", base + count - position)
                pad.set_property("alpha", float(shown))
        self._apply_audio_gates(heard)

    def _apply_audio_gates(self, heard):
        """Fades audio sources with their scene. Global channels are always on.

        Args:
            heard: How much each audio source is visible, from 0 to 1.
        """
        global_ids = {channel["id"] for channel in self.cfg["audio"]}
        for cid, entry in self.audio.items():
            level = 1.0 if cid in global_ids else heard.get(cid, 0.0)
            gate = entry[3]
            if abs(gate.get_property("volume") - level) > 1e-4:
                gate.set_property("volume", float(level))

    def add_audio(self, channel):
        """Adds an audio channel or source to the mixer. App audio first gets its own sink.
        Audio sources start silent until the layout says their scene is visible.
        If it fails, the supervisor retries later.
        """
        if self.pipeline is None:
            return
        self.audio_wanted[channel["id"]] = channel
        device = channel.get("device", "")
        sink = None
        try:
            if app_audio.is_app_device(device):
                if not app_audio.available():
                    raise PipelineError(tr("Application audio needs pw-dump, pw-link and pactl."))
                try:
                    sink = self.app_audio.ensure(channel["id"], app_audio.key_of(device),
                                                 channel.get("device_label", ""))
                except OSError as exc:
                    raise PipelineError(str(exc)) from exc
            else:
                self.app_audio.release(channel["id"])
            bin_, volume, gate = sources.audio_bin(channel, sink)
        except PipelineError as exc:
            self.audioFailed.emit(channel["id"], str(exc))
            return
        if self.pipeline.get_by_name(bin_.get_name()) is not None:
            return
        self.pipeline.add(bin_)
        pad = request_pad(self.amix, "sink_%u")
        bin_.get_static_pad("src").link(pad)
        self.audio[channel["id"]] = (bin_, pad, volume, gate)
        self._monitor_audio(channel["id"], bin_, volume)
        if channel["id"] not in {global_channel["id"] for global_channel in self.cfg["audio"]}:
            gate.set_property("volume", 0.0)
        if not bin_.sync_state_with_parent():
            self.remove_audio(channel["id"], keep=True)
            self._resume()

    def _monitor_audio(self, cid, bin_, volume):
        """Starts watching the channel's level and data flow, see AudioMonitor."""
        monitor = AudioMonitor(self)
        self.audio_monitors[cid] = monitor
        volume.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, monitor.on_level_buffer)
        queue = bin_.get_by_name(f"aq-{cid}")
        if queue is not None:
            queue.get_static_pad("src").add_probe(Gst.PadProbeType.BUFFER, monitor.on_mixer_buffer)

    def audio_status(self, cid):
        """The channel's state for tuxstudio ctl, see AudioMonitor.status()."""
        monitor = self.audio_monitors.get(cid)
        if cid not in self.audio or monitor is None:
            return {"connected": False}
        return monitor.status()

    def _supervise_audio(self):
        """Retries channels that couldn't be added, with growing delays, and rebuilds channels whose
        audio stopped arriving or lags behind. Runs every second.
        """
        if self.pipeline is None:
            return
        now = time.monotonic()
        for cid, channel in list(self.audio_wanted.items()):
            if cid not in self.audio:
                retry = self.audio_retry.get(cid)
                if retry is None:
                    self.audio_retry[cid] = (now + AUDIO_RETRY_MIN, AUDIO_RETRY_MIN)
                    continue
                due, delay = retry
                if now < due:
                    continue
                self.add_audio(channel)
                if cid in self.audio:
                    self.audio_retry.pop(cid, None)
                    self.apply_layout()
                    self.audioRecovered.emit(cid)
                else:
                    delay = min(AUDIO_RETRY_MAX, delay * 2)
                    self.audio_retry[cid] = (now + delay, delay)
                continue
            monitor = self.audio_monitors.get(cid)
            if monitor is None:
                continue
            problem = monitor.problem(now)
            if problem is None:
                continue
            if now - monitor.created < AUDIO_REBUILD_GAP:
                continue
            self.audioFailed.emit(cid, problem)
            self.remove_audio(cid, keep=True)
            self.add_audio(channel)
            if cid in self.audio:
                self.apply_layout()
                self.audioRecovered.emit(cid)
            else:
                self.audio_retry[cid] = (now + AUDIO_RETRY_MIN, AUDIO_RETRY_MIN)

    def remove_audio(self, cid, keep=False):
        """Removes the channel from the mixer. With keep, it stays wanted, so the supervisor brings it back."""
        if not keep:
            self.audio_wanted.pop(cid, None)
            self.audio_retry.pop(cid, None)
        self.audio_monitors.pop(cid, None)
        entry = self.audio.pop(cid, None)
        if entry is None:
            return
        bin_, pad = entry[0], entry[1]
        bin_.set_state(Gst.State.NULL)
        if self.pipeline is not None and bin_.get_parent() is self.pipeline:
            self.pipeline.remove(bin_)
        if self.amix is not None and pad.get_parent() is self.amix:
            self.amix.release_request_pad(pad)

    def rebuild_audio(self, channel):
        """Rebuilds the channel, e.g. after its device changed."""
        self.remove_audio(channel["id"], keep=True)
        self.add_audio(channel)

    def forget_audio(self, cid):
        """Removes the channel for good, including its app sink."""
        self.remove_audio(cid)
        self.app_audio.release(cid)

    def set_gain(self, cid, gain):
        """Sets the channel's fader in dB."""
        if cid in self.audio:
            self.audio[cid][2].set_property("volume", gain_to_volume(gain))

    def set_mute(self, cid, muted):
        if cid in self.audio:
            self.audio[cid][2].set_property("mute", bool(muted))

    def _owner(self, obj):
        """Finds the source or audio channel an element belongs to, from its bin's name.

        Returns:
            ("source", ID), ("stale", ID) for a source bin that was already replaced,
            ("audio", ID), or (None, None).
        """
        while obj is not None:
            name = obj.get_name() or ""
            if isinstance(obj, Gst.Bin):
                if name.startswith("src-"):
                    sid = name[4:].rsplit("-", 1)[0]
                    runtime = self.runtimes.get(sid)
                    if runtime is None or runtime.bin is not obj:
                        return "stale", sid
                    return "source", sid
                if name.startswith("audio-"):
                    return "audio", name[6:]
            obj = obj.get_parent()
        return None, None

    def _first_report(self, key):
        """Whether to report an error for this key. Repeats within 3 seconds are swallowed."""
        now = time.monotonic()
        if now - self.reported.get(key, 0) < 3:
            return False
        self.reported[key] = now
        return True

    def _resume(self):
        """Sets the pipeline back to playing, e.g. after a failed source was removed."""
        if self.pipeline is not None:
            self.pipeline.set_state(Gst.State.PLAYING)
        return False

    def _peaks(self, structure):
        """The peak values from a level message, in dB. Older bindings need the string fallback."""
        try:
            values = [float(v) for v in structure.get_value("peak")]
        except (TypeError, ValueError):
            text = structure.to_string()
            part = text.split("peak=", 1)[-1].split(">", 1)[0]
            values = [float(v) for v in _NUMBER.findall(part)]
        return [v if v == v else -100.0 for v in values] or [-100.0]

    def _on_message(self, _bus, message):
        """Handles the pipeline's messages: errors are pinned to the source or audio channel that caused them
        and only that one is removed. A GL error switches to the CPU renderer. Level messages update the meters.
        """
        kind = message.type
        if kind == Gst.MessageType.ERROR:
            err, _debug = message.parse_error()
            kind, owner = self._owner(message.src)
            if kind not in ("source", "stale", "audio") and self.gpu() and self._is_gl(message.src):
                GLib.idle_add(self._fallback_to_cpu, err.message)
                return
            if kind == "source":
                if self._first_report(owner):
                    self.sourceFailed.emit(owner, err.message)
                GLib.idle_add(self._drop_failed, owner, self.runtimes[owner].bin)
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
        """Whether the element is an OpenGL element."""
        factory = obj.get_factory() if isinstance(obj, Gst.Element) else None
        return factory is not None and factory.get_name().startswith("gl")

    def _fallback_to_cpu(self, message):
        """Restarts the pipeline with the CPU renderer after an OpenGL error."""
        if not self.gpu():
            return False
        self.force_cpu = True
        self.restart()
        self.rendererFallback.emit(message)
        return False

    def _drop_failed(self, sid, bin_=None):
        """Removes a failed source and lets the pipeline continue without it."""
        runtime = self.runtimes.get(sid)
        if bin_ is not None and (runtime is None or runtime.bin is not bin_):
            return False
        self._detach(sid)
        portal = self.portals.pop(sid, None)
        if portal is not None:
            portal.close()
        GLib.timeout_add(50, self._resume)
        return False

    def _drop_audio(self, cid):
        """Removes a failed audio channel and lets the pipeline continue. The supervisor retries it."""
        self.remove_audio(cid, keep=True)
        return self._resume()
