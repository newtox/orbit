import os
import threading
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from . import encoders
from .constants import APP_TITLE
from .gst import Gst, PipelineError, has, link_many, make, request_pad, set_prop
from .i18n import tr


class Output(QObject):
    finished = Signal()
    failed = Signal(str)

    def __init__(self, kind, cfg, engine, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.cfg = cfg
        self.engine = engine
        self.pipeline = None
        self.video_src = None
        self.audio_src = None
        self.lock = threading.Lock()
        self.base = None
        self.running = False
        self.stopping = False
        self.video_caps = False
        self.audio_caps = False
        self.path = None
        self.started_at = None
        self.fragmented = False
        self.completed = False

    def _target(self):
        """Creates the muxer and sink for recording or streaming.
        Recordings go into the folder with the date as name, streams to server/key over RTMP.

        Returns:
            The settings, the muxer, the names of its video and audio pads, the sink and whether AAC is required.

        Raises:
            PipelineError: If no stream server is set.
        """
        if self.kind == "record":
            settings = self.cfg["recording"]
            fmt = settings.get("format", "mkv")
            folder = Path(settings["path"]).expanduser()
            folder.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now().strftime("%Y-%m-%d %H-%M-%S")
            self.path = str(folder / f"{stamp}.{fmt}")
            if fmt == "mp4":
                self.fragmented = True
                # Fragmented MP4 stays playable if TuxStudio crashes mid-recording;
                # after a clean stop it is remuxed into a normal MP4 (see remux_mp4).
                mux = make("mp4mux", fragment_duration=1000)
                pads = ("video_%u", "audio_%u")
            else:
                mux = make("matroskamux", writing_app=APP_TITLE)
                pads = ("video_%u", "audio_%u")
            sink = make("filesink", location=self.path)
            return settings, mux, pads, sink, fmt == "mp4"
        settings = self.cfg["stream"]
        server = settings.get("server", "").strip().rstrip("/")
        key = settings.get("key", "").strip()
        if not server:
            raise PipelineError(tr("No stream server set"))
        url = f"{server}/{key}" if key else server
        mux = make("flvmux", streamable=True)
        # rtmp2sink is the newer element; the old librtmp-based rtmpsink needs "live=1" in the URL.
        if has("rtmp2sink"):
            sink = make("rtmp2sink", location=url, sync=False)
        else:
            sink = make("rtmpsink", location=f"{url} live=1", sync=False)
        self.path = server
        return settings, mux, ("video", "audio"), sink, True

    def start(self):
        """Builds and starts the output pipeline: the engine's video and audio come in through appsrc,
        get encoded and muxed, and go to the file or the stream.

        Raises:
            PipelineError: If an element is missing or the pipeline can't start.
        """
        width, height, fps = self.engine.canvas()
        settings, mux, pad_names, sink, need_aac = self._target()
        streaming = self.kind == "stream"
        pipeline = Gst.Pipeline.new(f"out-{self.kind}")

        video_src = make("appsrc", is_live=True, format="time", do_timestamp=False, block=False)
        set_prop(video_src, "max-bytes", 512 * 1024 * 1024)
        set_prop(video_src, "leaky-type", "downstream")
        video_queue = make("queue", max_size_buffers=0, max_size_bytes=0, max_size_time=3 * Gst.SECOND)
        video_convert = make("videoconvert", n_threads=0)
        video_encoder = encoders.video(settings.get("encoder", "auto"), settings["bitrate"], fps, streaming)
        video_parse = make("h264parse", config_interval=-1)
        video_out = make("queue", max_size_buffers=0, max_size_bytes=0, max_size_time=3 * Gst.SECOND)

        audio_src = make("appsrc", is_live=True, format="time", do_timestamp=False, block=False)
        set_prop(audio_src, "max-bytes", 16 * 1024 * 1024)
        audio_queue = make("queue", max_size_buffers=0, max_size_bytes=0, max_size_time=3 * Gst.SECOND)
        audio_convert = make("audioconvert")
        audio_resample = make("audioresample")
        audio_encoder, is_aac = encoders.audio(need_aac)
        audio_chain = [audio_src, audio_queue, audio_convert, audio_resample, audio_encoder]
        if is_aac and has("aacparse"):
            audio_chain.append(make("aacparse"))
        audio_out = make("queue", max_size_buffers=0, max_size_bytes=0, max_size_time=3 * Gst.SECOND)
        audio_chain.append(audio_out)

        video_chain = [video_src, video_queue, video_convert, video_encoder, video_parse, video_out]
        for element in video_chain + audio_chain + [mux, sink]:
            pipeline.add(element)
        link_many(*video_chain)
        link_many(*audio_chain)
        link_many(mux, sink)
        for element, template in ((video_out, pad_names[0]), (audio_out, pad_names[1])):
            pad = request_pad(mux, template)
            if pad is None or element.get_static_pad("src").link(pad) != Gst.PadLinkReturn.OK:
                raise PipelineError(tr("The muxer could not be connected"))

        bus = pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self._on_message)

        self.pipeline = pipeline
        self.video_src = video_src
        self.audio_src = audio_src
        if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            self._teardown()
            raise PipelineError(tr("The output could not be started"))
        self.running = True
        self.started_at = datetime.now()
        self.engine.add_output(self)

    def push_video(self, sample):
        """Hands a frame from the engine to the encoder, with timestamps starting at 0 when the output started."""
        with self.lock:
            if not self.running:
                return
            buffer = sample.get_buffer()
            if buffer.pts == Gst.CLOCK_TIME_NONE:
                return
            if self.base is None:
                self.base = buffer.pts
            if buffer.pts < self.base:
                return
            if not self.video_caps:
                self.video_src.set_property("caps", sample.get_caps())
                self.video_caps = True
            copy = buffer.copy()
            copy.pts = buffer.pts - self.base
            copy.dts = Gst.CLOCK_TIME_NONE
            self.video_src.emit("push-buffer", copy)

    def push_audio(self, sample):
        """Hands audio from the engine to the encoder. Audio from before the first frame is dropped,
        so both start together.
        """
        with self.lock:
            if not self.running or self.base is None:
                return
            buffer = sample.get_buffer()
            if buffer.pts == Gst.CLOCK_TIME_NONE or buffer.pts < self.base:
                return
            if not self.audio_caps:
                self.audio_src.set_property("caps", sample.get_caps())
                self.audio_caps = True
            copy = buffer.copy()
            copy.pts = buffer.pts - self.base
            copy.dts = Gst.CLOCK_TIME_NONE
            self.audio_src.emit("push-buffer", copy)

    def stop(self):
        """Ends the output cleanly by sending end-of-stream, so the file is closed properly.
        Gives up after 15 seconds.
        """
        with self.lock:
            if not self.running:
                return
            self.running = False
            self.stopping = True
            has_data = self.video_caps and self.audio_caps
        self.engine.remove_output(self)
        if not has_data:
            self._finish()
            return
        self.video_src.emit("end-of-stream")
        self.audio_src.emit("end-of-stream")
        # Safety net in case end-of-stream never arrives at the muxer.
        QTimer.singleShot(15000, self._finish)

    def stop_now(self, timeout=8):
        """Ends the output and waits for it, e.g. from the control socket when the UI hangs.
        Skips the MP4 remux. Returns whether it ended cleanly.
        """
        self.fragmented = False
        with self.lock:
            if not self.running:
                return True
            self.running = False
            self.stopping = True
            has_data = self.video_caps and self.audio_caps
        self.engine.remove_output(self)
        pipeline = self.pipeline
        clean = not has_data
        if has_data and pipeline is not None:
            self.video_src.emit("end-of-stream")
            self.audio_src.emit("end-of-stream")
            message = pipeline.get_bus().timed_pop_filtered(
                timeout * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR
            )
            clean = message is not None and message.type == Gst.MessageType.EOS
        self._finish()
        return clean

    def stop_blocking(self, timeout=8):
        """Ends the output and waits for it, e.g. when TuxStudio quits. Skips the MP4 remux."""
        self.fragmented = False
        self.stop()
        if self.pipeline is not None:
            self.pipeline.get_bus().timed_pop_filtered(
                timeout * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR
            )
        self._finish()

    def _on_message(self, _bus, message):
        """Finishes on end-of-stream. On an error the output stops and reports it, unless it was stopping anyway."""
        if message.type == Gst.MessageType.EOS:
            self.completed = True
            self._finish()
        elif message.type == Gst.MessageType.ERROR:
            err, _debug = message.parse_error()
            if not self.stopping:
                self.failed.emit(err.message)
            with self.lock:
                self.running = False
            self.engine.remove_output(self)
            self._finish()

    def _teardown(self):
        """Stops and drops the pipeline."""
        if self.pipeline is not None:
            self.pipeline.get_bus().remove_signal_watch()
            self.pipeline.set_state(Gst.State.NULL)
            self.pipeline = None

    def _finish(self):
        """Tears the pipeline down once, starts the MP4 remux if needed and reports that the output ended."""
        if self.pipeline is None:
            return
        self._teardown()
        if self.fragmented and self.completed and self.path:
            threading.Thread(target=remux_mp4, args=(self.path,), daemon=True).start()
        self.finished.emit()


def remux_mp4(path, timeout=600):
    """Rewrites a fragmented MP4 as a normal one with the index at the start, which more players and
    editors support. The original stays if it fails. Returns whether it worked.
    """
    folder, name = os.path.split(path)
    temp = os.path.join(folder, f".{name}.remux")
    pipeline = Gst.Pipeline.new("remux")
    try:
        source = make("filesrc", location=path)
        demux = make("qtdemux")
        mux = make("mp4mux", faststart=True)
        sink = make("filesink", location=temp)
    except PipelineError:
        return False
    for element in (source, demux, mux, sink):
        pipeline.add(element)
    if not source.link(demux) or not mux.link(sink):
        return False

    def on_pad(_demux, pad):
        name = pad.get_name()
        template = "video_%u" if name.startswith("video") else "audio_%u" if name.startswith("audio") else None
        if template is None:
            return
        queue = make("queue", max_size_buffers=0, max_size_bytes=0, max_size_time=0)
        pipeline.add(queue)
        queue.sync_state_with_parent()
        target = request_pad(mux, template)
        if target is not None and pad.link(queue.get_static_pad("sink")) == Gst.PadLinkReturn.OK:
            queue.get_static_pad("src").link(target)

    demux.connect("pad-added", on_pad)
    ok = False
    try:
        if pipeline.set_state(Gst.State.PLAYING) != Gst.StateChangeReturn.FAILURE:
            message = pipeline.get_bus().timed_pop_filtered(
                timeout * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR
            )
            ok = message is not None and message.type == Gst.MessageType.EOS
    finally:
        pipeline.set_state(Gst.State.NULL)
    try:
        if ok and os.path.getsize(temp) > 0:
            os.replace(temp, path)
            return True
    except OSError:
        pass
    try:
        os.remove(temp)
    except OSError:
        pass
    return False
