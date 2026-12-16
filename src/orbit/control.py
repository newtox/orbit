import json
import math
import os
import socket
import threading
import time

from . import __version__
from .constants import APP_ID
from .i18n import tr

MAIN_TIMEOUT = 1.5
FINISH_TIMEOUT = 30.0
GAIN_MIN = -60.0
GAIN_MAX = 6.0
COMMANDS = (
    "status", "scenes", "scene", "channels", "mute", "unmute", "volume",
    "start-stream", "stop-stream", "start-recording", "stop-recording",
)


class CommandError(Exception):
    pass


def socket_path():
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, f"{APP_ID}-control.sock")
    return os.path.join("/tmp", f"{APP_ID}-control-{os.getuid()}.sock")


def request(command, args=None, path=None, timeout=45.0):
    path = path or socket_path()
    payload = json.dumps({"command": command, "args": args or {}}).encode("utf-8") + b"\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(timeout)
        client.connect(path)
        client.sendall(payload)
        data = b""
        while not data.endswith(b"\n"):
            chunk = client.recv(65536)
            if not chunk:
                break
            data += chunk
    return json.loads(data.decode("utf-8"))


def find_scene(scenes, wanted):
    text = str(wanted).strip()
    if text.isdigit():
        index = int(text) - 1
        if 0 <= index < len(scenes):
            return index
    lowered = text.casefold()
    for index, scene in enumerate(scenes):
        if scene.get("name", "").casefold() == lowered:
            return index
    matches = [index for index, scene in enumerate(scenes) if lowered and lowered in scene.get("name", "").casefold()]
    if len(matches) == 1:
        return matches[0]
    raise CommandError(tr("No scene matches \"{name}\". See: orbit ctl scenes", name=text))


def find_channel(channels, wanted, title):
    text = str(wanted).strip()
    if text.isdigit():
        index = int(text) - 1
        if 0 <= index < len(channels):
            return channels[index]
    lowered = text.casefold()
    for channel in channels:
        if channel["id"].casefold() == lowered or title(channel).casefold() == lowered:
            return channel
    matches = [channel for channel in channels if lowered and lowered in title(channel).casefold()]
    if len(matches) == 1:
        return matches[0]
    raise CommandError(tr("No audio channel matches \"{name}\". See: orbit ctl channels", name=text))


def parse_gain(value):
    try:
        gain = float(str(value).replace(",", ".").removesuffix("dB").removesuffix("db").strip())
    except ValueError as exc:
        raise CommandError(tr("\"{value}\" is not a number in dB", value=value)) from exc
    return max(GAIN_MIN, min(GAIN_MAX, gain))


class Job:
    def __init__(self, command, args):
        self.command = command
        self.args = args
        self.lock = threading.Lock()
        self.state = "pending"
        self.result = None
        self.done = threading.Event()

    def claim(self):
        with self.lock:
            if self.state != "pending":
                return False
            self.state = "running"
            return True

    def cancel(self):
        with self.lock:
            if self.state != "pending":
                return False
            self.state = "cancelled"
            return True

    def finish(self, result):
        self.result = result
        with self.lock:
            self.state = "done"
        self.done.set()


def make_bridge():
    from PySide6.QtCore import QObject, Signal

    class Bridge(QObject):
        submitted = Signal(object)

    return Bridge()


class ControlServer:
    def __init__(self, handler, path=None, main_timeout=MAIN_TIMEOUT):
        self.handler = handler
        self.path = path or socket_path()
        self.main_timeout = main_timeout
        self.bridge = make_bridge()
        self.bridge.submitted.connect(self._run_on_main)
        self.sock = None
        self.thread = None
        self.running = False

    def start(self):
        if os.path.exists(self.path):
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                    probe.settimeout(0.5)
                    probe.connect(self.path)
                return False
            except OSError:
                try:
                    os.unlink(self.path)
                except OSError:
                    return False
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.bind(self.path)
            os.chmod(self.path, 0o600)
            sock.listen(4)
        except OSError:
            sock.close()
            return False
        sock.settimeout(0.5)
        self.sock = sock
        self.running = True
        self.thread = threading.Thread(target=self._serve, name="orbit-control", daemon=True)
        self.thread.start()
        return True

    def stop(self):
        self.running = False
        if self.thread is not None:
            self.thread.join(timeout=2)
        if self.sock is not None:
            self.sock.close()
            self.sock = None
            try:
                os.unlink(self.path)
            except OSError:
                pass

    def _serve(self):
        while self.running:
            try:
                conn, _addr = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            with conn:
                try:
                    self._handle(conn)
                except OSError:
                    pass

    def _handle(self, conn):
        conn.settimeout(5)
        data = b""
        while not data.endswith(b"\n") and len(data) < 65536:
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
        try:
            message = json.loads(data.decode("utf-8"))
            command = str(message.get("command", ""))
            args = message.get("args") or {}
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            reply = {"ok": False, "message": tr("Invalid request"), "emergency": False}
        else:
            reply = self.dispatch(command, args)
        conn.sendall(json.dumps(reply).encode("utf-8") + b"\n")

    def dispatch(self, command, args):
        if command not in COMMANDS:
            return {"ok": False, "message": tr("Unknown command: {name}", name=command), "emergency": False}
        job = Job(command, args)
        self.bridge.submitted.emit(job)
        if job.done.wait(self.main_timeout):
            return job.result
        if not job.cancel():
            job.done.wait(FINISH_TIMEOUT)
            return job.result or {"ok": False, "message": tr("Orbit did not finish the command in time"),
                                  "emergency": False}
        return self._execute(job, emergency=True)

    def _run_on_main(self, job):
        if job.claim():
            job.finish(self._execute(job, emergency=False))

    def _execute(self, job, emergency):
        try:
            message = self.handler(job.command, job.args, emergency)
            return {"ok": True, "message": message, "emergency": emergency}
        except CommandError as exc:
            return {"ok": False, "message": str(exc), "emergency": emergency}
        except Exception as exc:
            return {"ok": False, "message": f"{type(exc).__name__}: {exc}", "emergency": emergency}


class Controller:
    def __init__(self, window):
        self.window = window

    @property
    def cfg(self):
        return self.window.cfg

    @property
    def engine(self):
        return self.window.engine

    def __call__(self, command, args, emergency):
        method = getattr(self, "cmd_" + command.replace("-", "_"))
        return method(args, emergency)

    def _title(self, channel):
        from .ui.mixer import channel_title
        return channel_title(channel)

    def _channel(self, args):
        return find_channel(self.window.mixer_channels(), args.get("channel", ""), self._title)

    def _output(self, kind):
        output = self.window.outputs.get(kind)
        if output is None or output.pipeline is None:
            return None
        return output

    def _elapsed(self, output):
        started = getattr(output, "started_monotonic", None)
        if started is None:
            return ""
        seconds = int(time.monotonic() - started)
        return f"{seconds // 3600:02d}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"

    def _channel_line(self, number, channel, signal=False):
        state = tr("muted") if channel.get("muted") else f"{float(channel.get('gain', 0.0)):+.1f} dB"
        line = f"{number:>2}. {self._title(channel)}  [{channel['id']}]  {state}"
        if signal:
            line += "  " + self._signal(channel["id"])
        return line

    def _signal(self, cid):
        status = self.engine.audio_status(cid)
        if not status.get("connected"):
            return tr("signal: not connected, retrying")
        age = status.get("age")
        if age is None or age > 1.0:
            return tr("signal: no data for {seconds} s", seconds=f"{age or 0:.0f}")
        parts = []
        peak = status.get("peak")
        if peak is None or peak <= 0.000001:
            parts.append(tr("signal: silence"))
        else:
            parts.append(tr("signal: {db} dB", db=f"{20 * math.log10(peak):.0f}"))
        late = status.get("late") or 0.0
        if late > 0.2:
            parts.append(tr("{ms} ms late", ms=int(late * 1000)))
        return ", ".join(parts)

    def cmd_status(self, _args, emergency):
        scene = self.cfg["scenes"][self.cfg["current_scene"]]
        lines = [f"Orbit {__version__}"]
        lines.append(tr("Window: not responding, emergency control") if emergency else tr("Window: responding"))
        lines.append(tr("Scene: {name}", name=scene.get("name", "")))
        stream = self._output("stream")
        lines.append(tr("Stream: live for {time}", time=self._elapsed(stream)) if stream else tr("Stream: off"))
        record = self._output("record")
        lines.append(tr("Recording: running for {time} → {path}", time=self._elapsed(record), path=record.path)
                     if record else tr("Recording: off"))
        lines.append(tr("Audio:"))
        for number, channel in enumerate(self.window.mixer_channels(), 1):
            lines.append("  " + self._channel_line(number, channel, signal=True))
        return "\n".join(lines)

    def cmd_scenes(self, _args, _emergency):
        current = self.cfg["current_scene"]
        return "\n".join(f"{'*' if index == current else ' '} {index + 1:>2}. {scene.get('name', '')}"
                         for index, scene in enumerate(self.cfg["scenes"]))

    def cmd_scene(self, args, emergency):
        index = find_scene(self.cfg["scenes"], args.get("scene", ""))
        name = self.cfg["scenes"][index].get("name", "")
        if index == self.cfg["current_scene"]:
            return tr("Scene \"{name}\" is already active", name=name)
        if emergency:
            self.engine.cut_to(index)
        else:
            self.window.switch_scene_to(index, cut=bool(args.get("cut")))
        return tr("Switched to scene \"{name}\"", name=name)

    def cmd_channels(self, _args, _emergency):
        channels = self.window.mixer_channels()
        if not channels:
            return tr("No audio channels in this scene")
        return "\n".join(self._channel_line(number, channel, signal=True)
                         for number, channel in enumerate(channels, 1))

    def _set_mute(self, args, emergency, muted):
        channel = self._channel(args)
        if emergency:
            channel["muted"] = muted
            self.engine.set_mute(channel["id"], muted)
        else:
            self.window.set_channel_mute(channel["id"], muted)
        title = self._title(channel)
        return tr("\"{name}\" muted", name=title) if muted else tr("\"{name}\" unmuted", name=title)

    def cmd_mute(self, args, emergency):
        return self._set_mute(args, emergency, True)

    def cmd_unmute(self, args, emergency):
        return self._set_mute(args, emergency, False)

    def cmd_volume(self, args, emergency):
        channel = self._channel(args)
        gain = parse_gain(args.get("db", ""))
        if emergency:
            channel["gain"] = gain
            self.engine.set_gain(channel["id"], gain)
        else:
            self.window.set_channel_gain(channel["id"], gain)
        return tr("\"{name}\" set to {gain} dB", name=self._title(channel), gain=f"{gain:+.1f}")

    def _start(self, kind, emergency):
        if self._output(kind) is not None:
            return tr("The stream is already running") if kind == "stream" else tr("The recording is already running")
        if emergency:
            raise CommandError(tr("Orbit is not responding. Starting only works while the window responds; "
                                  "stopping, muting and switching scenes work anyway."))
        error = self.window.start_output(kind)
        if error:
            raise CommandError(error)
        if kind == "stream":
            return tr("Stream started")
        return tr("Recording started: {path}", path=self.window.outputs[kind].path)

    def _stop(self, kind, emergency):
        output = self._output(kind)
        if output is None:
            return tr("The stream is not running") if kind == "stream" else tr("The recording is not running")
        if emergency:
            clean = output.stop_now()
            if kind == "stream":
                return tr("Stream ended")
            if clean:
                return tr("Recording saved: {path}", path=output.path)
            return tr("Recording stopped, but the file may be incomplete: {path}", path=output.path)
        self.window.stop_output(kind)
        return tr("Stream is ending") if kind == "stream" else tr("Recording is being saved: {path}", path=output.path)

    def cmd_start_stream(self, _args, emergency):
        return self._start("stream", emergency)

    def cmd_stop_stream(self, _args, emergency):
        return self._stop("stream", emergency)

    def cmd_start_recording(self, _args, emergency):
        return self._start("record", emergency)

    def cmd_stop_recording(self, _args, emergency):
        return self._stop("record", emergency)
