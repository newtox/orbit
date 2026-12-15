import json
import re
import shutil
import subprocess
import threading

PREFIX = "app:"
SINK_PREFIX = "orbit-app-"
STREAM_CLASS = "Stream/Output/Audio"
CHANNEL_ORDER = {"FL": 0, "FR": 1, "FC": 2, "LFE": 3, "RL": 4, "RR": 5, "SL": 6, "SR": 7, "MONO": 0}


def available():
    return all(shutil.which(tool) for tool in ("pw-dump", "pw-link", "pactl"))


def is_app_device(device):
    return isinstance(device, str) and device.startswith(PREFIX)


def device_for(key):
    return PREFIX + key


def key_of(device):
    return device[len(PREFIX):] if is_app_device(device) else ""


def sink_name(cid):
    return SINK_PREFIX + re.sub(r"[^A-Za-z0-9_-]", "-", str(cid))


def _run(args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None


def dump():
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
    return (props.get("application.process.binary") or props.get("application.name")
            or props.get("node.name") or "")


def app_label(props):
    return props.get("application.name") or props.get("application.process.binary") or props.get("node.name") or ""


def _streams(objects):
    for obj in objects:
        if not str(obj.get("type", "")).endswith(":Node"):
            continue
        props = _props(obj)
        if props.get("media.class") != STREAM_CLASS:
            continue
        name = props.get("node.name", "")
        if name.startswith(SINK_PREFIX) or props.get("application.name") == "Orbit":
            continue
        yield obj["id"], props


def list_apps(objects=None):
    objects = dump() if objects is None else objects
    apps = {}
    for _node, props in _streams(objects):
        key = app_key(props)
        if key and key not in apps:
            apps[key] = app_label(props) or key
    return sorted(apps.items(), key=lambda pair: pair[1].lower())


def _ports(objects):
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
    links = set()
    for obj in objects:
        if str(obj.get("type", "")).endswith(":Link"):
            info = obj.get("info") or {}
            out_port, in_port = info.get("output-port-id"), info.get("input-port-id")
            if out_port is not None and in_port is not None:
                links.add((int(out_port), int(in_port)))
    return links


def plan(objects, key, sink):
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
    description = re.sub(r"[^\w.-]+", "-", f"Orbit-{label}").strip("-") or "Orbit"
    result = _run(["pactl", "load-module", "module-null-sink", f"sink_name={sink_name(cid)}",
                   f"sink_properties='device.description={description} priority.session=1 priority.driver=1'"])
    if result is None or result.returncode != 0:
        raise OSError((result.stderr.strip() if result is not None else "") or "pactl load-module failed")
    return result.stdout.strip()


def destroy_sink(module):
    if module:
        _run(["pactl", "unload-module", str(module)])


def cleanup_stale():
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
        with self.lock:
            entry = self.captures.pop(cid, None)
        if entry is not None:
            destroy_sink(entry["module"])

    def release_all(self):
        for cid in list(self.captures):
            self.release(cid)

    def relink(self):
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
