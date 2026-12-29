from tuxstudio import app_audio


def node(node_id, **props):
    return {"id": node_id, "type": "PipeWire:Interface:Node", "info": {"props": props}}


def port(port_id, node_id, direction, channel, name):
    props = {"node.id": node_id, "audio.channel": channel, "port.name": name}
    return {"id": port_id, "type": "PipeWire:Interface:Port", "info": {"direction": direction, "props": props}}


def link(out_port, in_port):
    return {"id": 900 + out_port, "type": "PipeWire:Interface:Link",
            "info": {"output-port-id": out_port, "input-port-id": in_port}}


def graph():
    return [
        node(10, **{"node.name": "spotify", "media.class": "Stream/Output/Audio",
                    "application.name": "Spotify", "application.process.binary": "spotify"}),
        port(11, 10, "output", "FL", "output_FL"), port(12, 10, "output", "FR", "output_FR"),
        node(20, **{"node.name": "Firefox", "media.class": "Stream/Output/Audio", "application.name": "Firefox"}),
        port(21, 20, "output", "MONO", "output_MONO"),
        node(30, **{"node.name": "tuxstudio-app-music", "media.class": "Audio/Sink"}),
        port(31, 30, "input", "FL", "playback_FL"), port(32, 30, "input", "FR", "playback_FR"),
        port(33, 30, "output", "FL", "monitor_FL"),
        node(40, **{"node.name": "tuxstudio-app-other", "media.class": "Stream/Output/Audio"}),
    ]


def test_list_apps_skips_tuxstudio():
    assert app_audio.list_apps(graph()) == [("Firefox", "Firefox"), ("spotify", "Spotify")]


def test_plan_links_channels():
    assert sorted(app_audio.plan(graph(), "spotify", "tuxstudio-app-music")) == [(11, 31), (12, 32)]


def test_plan_mono_goes_to_both_sides():
    assert sorted(app_audio.plan(graph(), "Firefox", "tuxstudio-app-music")) == [(21, 31), (21, 32)]


def test_plan_skips_existing_links():
    objects = graph() + [link(11, 31)]
    assert app_audio.plan(objects, "spotify", "tuxstudio-app-music") == [(12, 32)]


def test_plan_without_sink_or_app():
    assert app_audio.plan(graph(), "spotify", "tuxstudio-app-missing") == []
    assert app_audio.plan(graph(), "discord", "tuxstudio-app-music") == []


def test_device_helpers():
    device = app_audio.device_for("spotify")
    assert app_audio.is_app_device(device) and app_audio.key_of(device) == "spotify"
    assert not app_audio.is_app_device("alsa_output.usb")
    assert app_audio.sink_name("a b/c") == "tuxstudio-app-a-b-c"
