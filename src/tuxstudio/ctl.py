import argparse
import json
import sys
import textwrap

from .i18n import tr


def _parser(prog, description, epilog=None):
    """An argument parser with translated help texts and section titles."""
    parser = argparse.ArgumentParser(
        prog=prog,
        description=textwrap.fill(description, 78),
        epilog=epilog,
        add_help=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser._positionals.title = tr("arguments")
    parser._optionals.title = tr("options")
    parser.add_argument("-h", "--help", action="help", help=tr("show this help and exit"))
    return parser


def _examples(*lines):
    """The examples block for a command's help."""
    return tr("Examples:") + "\n" + "\n".join(f"  {line}" for line in lines)


def build_parser():
    """The parser for tuxstudio ctl and its commands, each with a description and examples."""
    parser = _parser(
        "tuxstudio ctl",
        tr("Control a running TuxStudio from the terminal. Works even when the TuxStudio window no longer "
           "responds: muting, volume, switching scenes and stopping stream or recording go straight "
           "to the running pipeline."),
        tr("Help for a single command: {hint}", hint=f"tuxstudio ctl {tr('COMMAND')} --help") + "\n\n" + _examples(
            "tuxstudio ctl status",
            "tuxstudio ctl mute mic",
            "tuxstudio ctl scene \"Pause\"",
            "tuxstudio ctl stop-stream",
        ),
    )
    commands = parser.add_subparsers(dest="command", metavar=tr("COMMAND"), title=tr("commands"))

    def add(name, summary, description, examples):
        return commands.add_parser(
            name, help=summary, description=textwrap.fill(description, 78), epilog=_examples(*examples),
            add_help=False, formatter_class=argparse.RawDescriptionHelpFormatter,
        )

    def finish(sub):
        sub._positionals.title = tr("arguments")
        sub._optionals.title = tr("options")
        sub.add_argument("-h", "--help", action="help", help=tr("show this help and exit"))
        return sub

    finish(add("status", tr("show scene, stream, recording and audio channels"),
               tr("Shows the active scene, whether stream and recording run and for how long, and every "
                  "audio channel of the current scene with its volume. Also tells whether the TuxStudio window "
                  "still responds."),
               ["tuxstudio ctl status"]))
    finish(add("scenes", tr("list all scenes with their numbers"),
               tr("Lists all scenes. The active one is marked with *. Use the number or the name with "
                  "\"tuxstudio ctl scene\"."),
               ["tuxstudio ctl scenes"]))
    sub = finish(add("scene", tr("switch to a scene"),
                     tr("Switches to a scene, by number from \"tuxstudio ctl scenes\" or by name. Upper and lower "
                        "case do not matter and a unique part of the name is enough. Uses the transition set "
                        "in TuxStudio; when the window does not respond, it cuts."),
                     ["tuxstudio ctl scene 2", "tuxstudio ctl scene \"Gleich geht's los\"",
                      "tuxstudio ctl scene pause --cut"]))
    sub.add_argument("scene", metavar=tr("SCENE"), help=tr("number or name of the scene"))
    sub.add_argument("--cut", action="store_true", help=tr("switch at once, without the transition"))
    sub = finish(add("source", tr("show or hide a source"),
                     tr("Shows or hides a source in the active scene, by name. Without show or hide it is "
                        "switched over."),
                     ["tuxstudio ctl source Webcam", "tuxstudio ctl source Webcam hide"]))
    sub.add_argument("source", metavar=tr("SOURCE"), help=tr("name of the source"))
    sub.add_argument("mode", nargs="?", choices=("show", "hide", "toggle"), default="toggle",
                     help=tr("show, hide or toggle"))
    finish(add("state", tr("print the state as JSON, for scripts"),
               tr("Prints scenes, sources, audio channels, stream and recording as JSON, for scripts and "
                  "other programs."),
               ["tuxstudio ctl state"]))
    finish(add("channels", tr("list the audio channels with their numbers"),
               tr("Lists the audio channels of the mixer for the current scene: number, name, internal id "
                  "and volume or mute state. Desktop audio and microphone always have the ids \"desktop\" "
                  "and \"mic\"."),
               ["tuxstudio ctl channels"]))
    for name, summary, description in (
        ("mute", tr("mute an audio channel"),
         tr("Mutes an audio channel, chosen by number from \"tuxstudio ctl channels\", by name or by id.")),
        ("unmute", tr("unmute an audio channel"),
         tr("Turns the sound of an audio channel back on, chosen by number, name or id.")),
    ):
        sub = finish(add(name, summary, description,
                         [f"tuxstudio ctl {name} mic", f"tuxstudio ctl {name} desktop", f"tuxstudio ctl {name} Spotify",
                          f"tuxstudio ctl {name} 3"]))
        sub.add_argument("channel", metavar=tr("CHANNEL"), help=tr("number, name or id of the channel"))
    sub = finish(add("volume", tr("set the volume of an audio channel"),
                     tr("Sets the fader of an audio channel in dB, from -60 (silent) to +6. 0 is the original "
                        "volume."),
                     ["tuxstudio ctl volume Spotify -12", "tuxstudio ctl volume mic 0", "tuxstudio ctl volume 2 -6.5"]))
    sub.add_argument("channel", metavar=tr("CHANNEL"), help=tr("number, name or id of the channel"))
    sub.add_argument("db", metavar="DB", help=tr("volume in dB, -60 to +6"))
    finish(add("start-stream", tr("start streaming"),
               tr("Starts the stream with the server and key from the settings. Only works while the TuxStudio "
                  "window responds."),
               ["tuxstudio ctl start-stream"]))
    finish(add("stop-stream", tr("end the stream"),
               tr("Ends the stream cleanly. Also works when the TuxStudio window no longer responds."),
               ["tuxstudio ctl stop-stream"]))
    finish(add("start-recording", tr("start recording"),
               tr("Starts a recording into the folder from the settings. Only works while the TuxStudio window "
                  "responds."),
               ["tuxstudio ctl start-recording"]))
    finish(add("stop-recording", tr("stop recording and save the file"),
               tr("Stops the recording and closes the file properly. Also works when the TuxStudio window no "
                  "longer responds."),
               ["tuxstudio ctl stop-recording"]))
    return parser


def main(argv):
    """Sends the command to the running TuxStudio and prints its answer.

    Returns:
        0 on success, 1 if TuxStudio rejected the command, 2 if it isn't running or doesn't answer.
    """
    from .control import request

    parser = build_parser()
    if not argv:
        parser.print_help()
        return 0
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    payload = {key: value for key, value in vars(args).items() if key != "command"}
    try:
        reply = request(args.command, payload)
    except (FileNotFoundError, ConnectionRefusedError):
        print(tr("TuxStudio is not running."), file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(tr("No answer from TuxStudio: {error}", error=exc), file=sys.stderr)
        return 2
    if reply.get("emergency"):
        print(tr("Note: the TuxStudio window does not respond, the command went straight to the pipeline."),
              file=sys.stderr)
    stream = sys.stdout if reply.get("ok") else sys.stderr
    data = reply.get("data")
    print(json.dumps(data, indent=2, ensure_ascii=False) if data else reply.get("message", ""), file=stream)
    return 0 if reply.get("ok") else 1
