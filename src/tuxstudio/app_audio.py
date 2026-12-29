import json
import re
import shutil
import subprocess
import threading

PREFIX = "app:"
SINK_PREFIX = "tuxstudio-app-"
STREAM_CLASS = "Stream/Output/Audio"
CHANNEL_ORDER = {"FL": 0, "FR": 1, "FC": 2, "LFE": 3, "RL": 4, "RR": 5, "SL": 6, "SR": 7, "MONO": 0}


def available():
    """Whether app audio capture works, which needs pw-dump, pw-link and pactl."""
    return all(shutil.which(tool) for tool in ("pw-dump", "pw-link", "pactl"))


def is_app_device(device):
    """Whether the audio device setting is an app instead of a real device."""
    return isinstance(device, str) and device.startswith(PREFIX)


def device_for(key):
    """The device setting for capturing an app, e.g. app:firefox."""
    return PREFIX + key


def key_of(device):
    """The app key of an app device setting, or an empty string for real devices."""
    return device[len(PREFIX):] if is_app_device(device) else ""


def sink_name(cid):
    """The name of the null sink an audio source's app is routed into."""
    return SINK_PREFIX + re.sub(r"[^A-Za-z0-9_-]", "-", str(cid))


def _run(args, timeout=5):
    """Runs a command and returns the result, or None if it couldn't be started."""
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def dump():
    """The PipeWire graph from pw-dump, or an empty list if it can't be read."""
    result = _run(["pw-dump"])
    if result is None or result.returncode != 0:
        return []
    try:
        data = json.loads(result.stdout)
    except ValueError:
        return []
    return data if isinstance(data, list) else []


def _props(obj):
    return (obj.get("info") or {}).get("props") or {}


def app_key(props):
    """A stable key for the app a stream belongs to: the program name if known."""
    return (props.get("application.process.binary") or props.get("application.name")
            or props.get("node.name") or "")


def app_label(props):
    """The name to show for the app a stream belongs to."""
    return props.get("application.name") or props.get("application.process.binary") or props.get("node.name") or ""


def _streams(objects):
    """The playback streams of other apps, as (node ID, properties). TuxStudio's own are left out."""
    for obj in objects:
        if not str(obj.get("type", "")).endswith(":Node"):
            continue
        props = _props(obj)
        if props.get("media.class") != STREAM_CLASS:
            continue
        name = props.get("node.name", "")
        if name.startswith(SINK_PREFIX) or props.get("application.name") == "TuxStudio":
            continue
        yield obj["id"], props


def list_apps(objects=None):
    """The apps playing audio right now, as (key, label) sorted by label."""
    objects = dump() if objects is None else objects
    apps = {}
    for _node, props in _streams(objects):
        key = app_key(props)
        if key and key not in apps:
            apps[key] = app_label(props) or key
    return sorted(apps.items(), key=lambda pair: pair[1].lower())


def _ports(objects):
    """The audio ports by (node ID, direction), each list sorted by channel.
    Monitor ports are left out.

    Returns:
        A dict of (node ID, "in" or "out") to a list of (channel order, channel, port ID).
    """
    ports = {}
    for obj in objects:
        if not str(obj.get("type", "")).endswith(":Port"):
            continue
        props = _props(obj)
        node = props.get("node.id")
        if node is None:
            continue
        direction = (obj.get("info") or {}).get("direction") or props.get("port.direction")
        channel = str(props.get("audio.channel", "")).upper()
        name = props.get("port.name", "")
        if direction == "output" or direction == "out":
            direction = "out"
        elif direction == "input" or direction == "in":
            direction = "in"
        else:
            continue
        if name.startswith("monitor_"):
            continue
        ports.setdefault((int(node), direction), []).append((CHANNEL_ORDER.get(channel, 99), channel, obj["id"]))
    for value in ports.values():
        value.sort()
    return ports


def _links(objects):
    """The existing links as (output port, input port) pairs."""
    links = set()
    for obj in objects:
        if str(obj.get("type", "")).endswith(":Link"):
            info = obj.get("info") or {}
            out_port, in_port = info.get("output-port-id"), info.get("input-port-id")
            if out_port is not None and in_port is not None:
                links.add((int(out_port), int(in_port)))
    return links


def plan(objects, key, sink):
    """The links still missing to route every stream of the app into the sink.
    Channels are matched by name, a mono stream goes to all channels.

    Args:
        objects: The graph from dump().
        key: The app key.
        sink: The sink's node name.

    Returns:
        (output port, input port) pairs to link.
    """
    sink_node = None
    for obj in objects:
        if str(obj.get("type", "")).endswith(":Node") and _props(obj).get("node.name") == sink:
            sink_node = obj["id"]
    if sink_node is None:
        return []
    ports = _ports(objects)
    inputs = ports.get((int(sink_node), "in"), [])
    if not inputs:
        return []
    existing = _links(objects)
    pairs = []
    for node, props in _streams(objects):
        if app_key(props) != key:
            continue
        outputs = ports.get((int(node), "out"), [])
        if len(outputs) == 1:
            wanted = [(outputs[0][2], target[2]) for target in inputs]
        else:
            wanted = []
            for index, (_order, channel, port) in enumerate(outputs):
                match = next((target for target in inputs if target[1] == channel), inputs[index % len(inputs)])
                wanted.append((port, match[2]))
        pairs.extend(pair for pair in wanted if pair not in existing)
    return pairs


def create_sink(cid, label):
    """Creates the null sink the app's audio is captured from. Returns the module index.

    Raises:
        OSError: If pactl fails.
    """
    description = re.sub(r"[^\w.-]+", "-", f"TuxStudio-{label}").strip("-") or "TuxStudio"
    result = _run(["pactl", "load-module", "module-null-sink", f"sink_name={sink_name(cid)}",
                   f"sink_properties='device.description={description} priority.session=1 priority.driver=1'"])
    if result is None or result.returncode != 0:
        raise OSError((result.stderr.strip() if result is not None else "") or "pactl load-module failed")
    return result.stdout.strip()


def destroy_sink(module):
    """Removes a null sink by its module index."""
    if module:
        _run(["pactl", "unload-module", str(module)])


def cleanup_stale():
    """Removes our null sinks left over from a crash or a previous run."""
    result = _run(["pactl", "list", "short", "modules"])
    if result is None:
        return
    for line in result.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 3 and parts[1] == "module-null-sink" and f"sink_name={SINK_PREFIX}" in parts[2]:
            destroy_sink(parts[0])


class AppAudio:
    def __init__(self):
        self.captures = {}
        self.lock = threading.Lock()
        self.busy = False

    def ensure(self, cid, key, label):
        """Makes sure the audio source has a sink for the app and the app is linked to it.
        Switching to another app replaces the sink. Returns the sink name to record from.
        """
        with self.lock:
            entry = self.captures.get(cid)
            if entry is not None and entry["key"] == key:
                return sink_name(cid)
        if entry is not None:
            self.release(cid)
        module = create_sink(cid, label or key)
        with self.lock:
            self.captures[cid] = {"key": key, "module": module}
        self.relink_async()
        return sink_name(cid)

    def release(self, cid):
        """Removes the audio source's sink. The app keeps playing on its normal output."""
        with self.lock:
            entry = self.captures.pop(cid, None)
        if entry is not None:
            destroy_sink(entry["module"])

    def release_all(self):
        """Removes all sinks, e.g. when TuxStudio quits."""
        for cid in list(self.captures):
            self.release(cid)

    def relink(self):
        """Links all streams of the captured apps to their sinks, e.g. after an app started a new stream.
        Returns how many links were made.
        """
        with self.lock:
            captures = {cid: entry["key"] for cid, entry in self.captures.items()}
        if not captures:
            return 0
        objects = dump()
        count = 0
        for cid, key in captures.items():
            for out_port, in_port in plan(objects, key, sink_name(cid)):
                result = _run(["pw-link", str(out_port), str(in_port)], timeout=3)
                if result is not None and result.returncode == 0:
                    count += 1
        return count

    def relink_async(self):
        """Runs relink() in a background thread, unless one is already running."""
        with self.lock:
            if self.busy or not self.captures:
                return
            self.busy = True

        def work():
            try:
                self.relink()
            finally:
                with self.lock:
                    self.busy = False

        threading.Thread(target=work, daemon=True).start()
