# Orbit

A recording and streaming studio for Linux in the style of OBS. Scenes, screen capture, browser overlays (StreamElements, Streamlabs, SoundAlerts …), webcam, text and images are mixed live and recorded or streamed to Twitch, YouTube or any RTMP server. Built on PipeWire, GStreamer and Qt.

> **Linux only.** Screen capture uses the xdg-desktop-portal and PipeWire.
>
> Unofficial project, not affiliated with OBS Studio.
>
> Orbit was called TuxStudio in versions 0.7 and 0.8. See [Coming from TuxStudio](#coming-from-tuxstudio).

![Screenshot](docs/screenshot.png)

## Features

- **Scenes and sources** like in OBS: screen capture, window capture, browser, video capture device, image, color source, text
- **Browser sources** with transparent background for alert boxes and overlays, custom CSS, FPS and size, reload button, autoplay for alert sounds
- **No permission prompt on every start under KDE**: screen and window capture remember your choice (see [below](#screen-capture-without-prompts))
- **Live preview** that renders at the actual size of the preview area (sharp on HiDPI). Drag sources with the mouse, resize at the corners (Shift = free aspect ratio), snap to edges and center (Ctrl = off), arrow keys for fine tuning, right-click menu for fit/stretch/center/order
- **Show/hide and lock** every source straight from the source list
- **Shared sources** like in OBS: *Add existing* puts the same source into several scenes, each with its own position, size and rotation. A camera or screen capture is opened only once, no matter how many scenes use it
- **Audio sources per scene**: *Audio output capture* (a whole output or a single application) and *Audio input capture* are added under Sources and are only heard in the scenes that contain them. Desktop audio and microphone for every scene are set under *Settings → Audio*. The audio mixer shows the global audio and the audio sources of the current scene
- **Copy and paste** sources between scenes (`Ctrl+C`, `Ctrl+V` as reference, `Ctrl+Shift+V` as independent copy), **duplicate scenes**, reorder scenes and sources by drag and drop
- **Browser docks** for your stream chat, mod view or any other page (*View → Docks → Browser docks …*). Twitch chat and mod view only need the channel name. The YouTube chat follows your channel: Orbit finds the current or scheduled live stream by itself and checks again every minute while you are offline. Log in from the dock's right-click menu to write and moderate; logins are kept
- **Edit transform** (`Ctrl+E`): exact position and size, rotation in 90° steps and mirroring per scene
- **Camera settings** for video capture devices: zoom, pan, tilt, focus, exposure, white balance and everything else the camera offers, applied live and restored on every start
- **Filters** per source with live preview: chroma key, crop, color correction (brightness, contrast, saturation, hue, gamma, opacity), mask (rounded corners, circle or PNG image) and mirror/rotate
- **GPU renderer**: all sources are mixed on the graphics card with OpenGL. Orbit falls back to the CPU automatically if OpenGL is not available
- **Global shortcuts** that work on Wayland, set right in the settings on KDE Plasma: start/stop streaming and recording, mute any audio channel, switch to scene 1–9
- **Scene transitions**: cut, fade, fade to black and slide with adjustable duration
- **Audio mixer** with level meters, faders in dB (double-click resets to 0 dB) and mute. Capture any **output device** (desktop audio, headset, virtual sinks such as Equinox or Meteor) or any **input device** (microphones), as many as you like, for a whole output, an input or a single application (Spotify, Discord, a game …), which keeps playing on its own output as usual. Click an empty spot to add a device, click a name to rename it, give every channel its own color and switch between vertical and horizontal layout (*View → Horizontal audio mixer*)
- **Recording** as MKV (crash-safe) or MP4 (written in fragments while recording, turned into a regular MP4 that seeks well everywhere once the recording ends)
- **Streaming** via RTMP with presets for Twitch and YouTube
- **Hardware encoding** picked automatically: NVENC, VA-API (AMD/Intel), otherwise x264/OpenH264
- Status bar with live/recording timer, CPU usage and frame rate
- Movable docks with layout reset, dark, light and system theme with five accent colors
- **Updates itself**: the AppImage finds new releases and installs them with one click
- English and German interface

![Filters](docs/filters.png)

## Related programs

Orbit works on its own, but it is part of a set of programs for streaming on Linux:

- [Meteor](https://github.com/newtox/meteor): a soundboard that plays into your microphone
- [Equinox](https://github.com/newtox/equinox): an audio mixer with virtual inputs and outputs, like Voicemeeter
- [Rover](https://github.com/newtox/rover): your phone as a stream deck that controls the other three

## Requirements

- Linux with PipeWire (including `pipewire-pulse`) and xdg-desktop-portal
- Python ≥ 3.10 with PySide6 (incl. QtWebEngine for browser sources), PyGObject and pycairo (for the mask filter)
- GStreamer 1.20+ with the base, good and bad plugins, `pipewire-gstreamer`, x264 and libav

On Fedora/Nobara (x264 and libav come from RPM Fusion, which is already enabled on Nobara):

```bash
sudo dnf install python3-pyside6 python3-gobject python3-cairo python3-gstreamer1 \
    gstreamer1-plugins-base gstreamer1-plugins-good gstreamer1-plugins-bad-free \
    gstreamer1-plugins-ugly gstreamer1-libav pipewire-gstreamer
```

## Installation

### AppImage (recommended)

1. Install GStreamer and its plugins from your distribution (Python, Qt, WebEngine, PyGObject and pycairo are bundled):

   ```bash
   sudo dnf install gstreamer1-plugins-base gstreamer1-plugins-good gstreamer1-plugins-bad-free \
       gstreamer1-plugins-ugly gstreamer1-libav pipewire-gstreamer
   ```

2. Download `Orbit-<version>-x86_64.AppImage` from the [latest release](https://github.com/newtox/orbit/releases/latest)
3. Make it executable and start it:

```bash
chmod +x Orbit-*-x86_64.AppImage
./Orbit-*-x86_64.AppImage
```

The AppImage needs GLib 2.80 or newer (Fedora/Nobara 40+, Ubuntu 24.04+). Run it with `--check` to see which features are available on your system.

### Install script (Fedora/Nobara)

```bash
git clone https://github.com/newtox/orbit.git
cd orbit
./install.sh
```

The script installs missing packages with `dnf`, copies Orbit to `~/.local/share/orbit`, creates the `orbit` command in `~/.local/bin` and adds Orbit to your application menu. Start it from the menu or with `orbit`.

Uninstall with `./install.sh --uninstall` (your settings in `~/.config/orbit` are kept).

Without installing, from the repository:

```bash
PYTHONPATH=src python3 -m orbit
```

### Coming from TuxStudio

Orbit copies your scenes, settings, backups and browser logins from TuxStudio on its first start. The old folders `~/.config/tuxstudio` and `~/.local/share/tuxstudio` stay as a backup. Quit TuxStudio before you start Orbit for the first time.

- With `install.sh`, the old program and its menu entry are replaced. The command `tuxstudio` keeps working, also as `tuxstudio ctl`
- The AppImage replaces the old menu entry. After an update from TuxStudio, the file keeps its old name; you can rename it
- On KDE Plasma, your keyboard shortcuts are taken over. On other desktops, set them again
- Your desktop asks once more what to share for every screen and window capture, because it stores that per program
- If you still use Orbit 0.6 or older, just update. If there are settings from both, the ones from TuxStudio are used and the older ones are kept in `~/.config/orbit-0.6`

## Screen capture without prompts

On Wayland, screen capture goes through the ScreenCast portal. Orbit asks the portal for a **permanent** permission (`persist_mode = 2`) and stores the **restore token** it gets back for every capture source. On the next start Orbit sends the token along and KDE restores the permission without a dialog.

1. The **first time** the KDE dialog appears. Keep the option to allow restoring enabled
2. Every token works only once. Orbit stores the new token automatically after each start
3. Portal sessions stay open while Orbit runs, so changing the resolution or FPS does not show the dialog again either
4. Orbit registers with the portal as `de.newtox.Orbit`, which is why the install script adds the desktop entry
5. Requires Plasma 5.27 or newer (ScreenCast portal version 4+). Plasma 6 works reliably

To pick a different screen or window: *Properties → Choose a different source*.

## Global shortcuts

Enable them under *Settings → Shortcuts → Enable global shortcuts*.

- **KDE Plasma**: click a key in the same tab and press the new combination. If the key is taken, Orbit tells you by what. The ✕ removes a shortcut. The keys also appear in the system settings under *Keyboard → Shortcuts → Orbit*
- **Other desktops**: the desktop asks once to confirm the shortcuts and stores the keys. Change them with *Change shortcuts …*. This needs the GlobalShortcuts portal, which only accepts programs with an app menu entry. The AppImage therefore creates one that stays hidden from the menu unless you add Orbit to it

| Action | Default |
|---|---|
| Start/stop streaming | `Ctrl+Shift+F9` |
| Start/stop recording | `Ctrl+Shift+F10` |
| Mute/unmute microphone | `Ctrl+Shift+M` |
| Mute/unmute desktop audio | `Ctrl+Shift+D` |
| Mute/unmute every other audio channel or audio source | not set |
| Switch to scene 1–9 | `Ctrl+Alt+1` … `Ctrl+Alt+9` |

Every audio channel in the mixer has its own shortcut, including audio sources from other scenes. After adding or renaming one, open the settings once so that Orbit registers it with the desktop.

## When Orbit stops responding

If the window freezes for more than ten seconds, Orbit writes what every thread is doing to `~/.local/state/orbit/hangs/`. Please attach that file when you report the problem.

### Control from the terminal (`orbit ctl`)

`orbit ctl` controls a running Orbit from a terminal. It is meant as an emergency remote: when the window freezes, the stream keeps running, and `orbit ctl` still reaches it, because the commands then go straight to the running pipeline instead of through the window.

#### Calling it

| Installed with | Command |
| --- | --- |
| `install.sh` | `orbit ctl …` works right away |
| AppImage | `~/Orbit-x86_64.AppImage ctl …` (the path and name of your AppImage) |

For the AppImage, an alias saves typing. Add one line to the config of your shell and open a new terminal:

```
# bash: ~/.bashrc      zsh: ~/.zshrc
alias orbit='~/Orbit-x86_64.AppImage'

# fish: ~/.config/fish/config.fish
alias orbit '~/Orbit-x86_64.AppImage'
```

The updater replaces the AppImage under the same name, so the alias keeps working after updates. After that, `orbit` starts Orbit and `orbit ctl …` controls it, exactly as with `install.sh`.

#### Commands

| Command | What it does | Works while the window is frozen |
| --- | --- | --- |
| `orbit ctl status` | Active scene, stream and recording with their running time, every audio channel with volume and signal | yes |
| `orbit ctl scenes` | Lists the scenes with numbers, `*` marks the active one | yes |
| `orbit ctl scene SCENE` | Switches scene with the transition set in Orbit, `--cut` switches at once | yes, as a cut |
| `orbit ctl source SOURCE [show\|hide]` | Shows or hides a source in the active scene, without `show` or `hide` it is switched over | yes |
| `orbit ctl state` | Everything as JSON, for scripts and programs like [Rover](https://github.com/newtox/rover) | yes |
| `orbit ctl channels` | Lists the audio channels with numbers, ids, volume and signal | yes |
| `orbit ctl mute CHANNEL` | Mutes an audio channel | yes |
| `orbit ctl unmute CHANNEL` | Unmutes an audio channel | yes |
| `orbit ctl volume CHANNEL DB` | Sets the fader in dB, from -60 (silent) to +6, 0 is unchanged | yes |
| `orbit ctl start-stream` | Starts the stream with the server and key from the settings | no |
| `orbit ctl stop-stream` | Ends the stream cleanly | yes |
| `orbit ctl start-recording` | Starts a recording into the folder from the settings | no |
| `orbit ctl stop-recording` | Stops the recording and closes the file properly | yes |

`SCENE` and `CHANNEL` can be the number from `orbit ctl scenes` or `orbit ctl channels`, the name, a unique part of the name or the id. Upper and lower case do not matter, and names with spaces go in quotes. Desktop audio and the microphone from *Settings → Audio* always have the ids `desktop` and `mic`.

```
orbit ctl status
orbit ctl mute mic
orbit ctl unmute 2
orbit ctl volume Spotify -12
orbit ctl scene "Gleich geht's los"
orbit ctl scene pause --cut
orbit ctl stop-recording
```

#### Help

Every command has its own help with a description and examples, called with `--help` or `-h`:

```
orbit ctl --help            # overview of all commands
orbit ctl volume --help     # details and examples for one command
orbit ctl scene -h
```

#### Signal in status

`orbit ctl status` and `orbit ctl channels` show for every audio channel whether sound reaches Orbit:

| Shown | Meaning |
| --- | --- |
| `signal: -23 dB` | Sound arrives, this is the current peak level after the fader |
| `signal: silence` | Data arrives, but it is silent (nobody talks, or the source itself is muted) |
| `signal: no data for 5 s` | The device stopped delivering, Orbit reconnects it on its own |
| `signal: not connected, retrying` | The device is missing, Orbit keeps trying to connect it |
| `… 600 ms late` | The audio arrives late, Orbit resynchronises it when this lasts |

When a command reached the frozen Orbit directly, `orbit ctl` says so in an extra line. The exit code is 0 on success, 1 when Orbit refused the command and 2 when Orbit is not running.

## Steam Deck and other minimal systems

The AppImage uses the GStreamer of your system. Where encoders or muxers are missing, as on SteamOS, it falls back to plugins it brings along: OpenH264 and VA-API (H.264 on AMD/Intel graphics, like the Steam Deck) for video, VisualOn AAC for audio, plus the FLV, MP4 and Matroska muxers and RTMP for streaming. They come in two builds, for GStreamer 1.24 and newer and for 1.20 to 1.23, and Orbit picks the one matching your system. They are only loaded for what your system lacks. `--check` shows which ones are in use.

## Updates

The AppImage checks GitHub for a new release a few seconds after it starts. If there is one, it asks whether to install it: Orbit downloads the new AppImage, checks it against the release checksum, replaces the old file under the same name and restarts. While you are streaming or recording it only shows a note in the status bar.

- *Help → Check for updates …* checks right away
- *Help → Check for updates at start* turns the automatic check off
- *Skip this version* hides an update until the next one comes out
- Installed with the install script, Orbit only tells you about the new version; update it with `git pull` and `./install.sh`

## Usage tips

- **Overlays**: add a *Browser* source and paste the overlay URL from StreamElements, Streamlabs or SoundAlerts. The default size is your canvas size, the background is transparent
- **Alert sounds**: browser audio plays on your default output and is captured by *Desktop Audio*. If you route Orbit to its own virtual output (e.g. with Equinox), add an *Audio output capture* for that output to get a separate fader
- **Microphone**: *Mic/Aux* uses the default microphone. Pick a specific device with the gear icon on the channel
- **Stream key**: *Settings → Stream*. The configuration file is only readable by you (`600`)

### Backups

- *File → Export scenes …* saves all scenes and sources to a JSON file, without stream keys or other settings
- *File → Import scenes …* either replaces your scenes or adds the imported ones next to them
- Orbit backs up its configuration on every start and before every import (the last 20 are kept). *File → Restore backup* lists them with date and time

Images and other files are referenced by their path, so they have to exist on the computer you import on.

### Keyboard shortcuts

In the source list and the preview: `F2` rename, `Del` remove from the scene, `Ctrl+C` copy, `Ctrl+V` paste as reference, `Ctrl+Shift+V` paste as copy, `Ctrl+E` edit transform, arrow keys move (with `Shift` in steps of 10). In the scene list: `F2` rename, `Del` remove.

Renaming a source, its properties and its filters apply in every scene that uses it. Position, size, rotation, visibility and lock belong to the scene.

## Configuration

Everything is stored in `~/.config/orbit/config.json`: scenes, positions, audio channels, transitions, restore tokens, window layout and theme. Browser data (cookies, cache) lives in `~/.local/share/orbit/browser`.

## How it works

```
src/orbit/
├── engine.py       main pipeline: compositor, audio mixer, preview, transitions
├── portal.py       ScreenCast portal over D-Bus incl. restore tokens
├── sources.py      GStreamer bins for every source type
├── browser.py      offscreen QtWebEngine pages fed into the pipeline
├── filters.py      source filters (chroma key, crop, color, mask, flip)
├── audio.py        output/input device discovery
├── outputs.py      recording and streaming pipelines
├── encoders.py     encoder detection and settings
├── transitions.py  transition curves
├── legacy.py       taking over from Orbit
├── updater.py      update check and AppImage self-update
└── ui/             main window, preview, mixer, dialogs, theme, icons
```

The main pipeline always runs. Sources are mixed with `glvideomixer` on the GPU (or `compositor` on the CPU). Recording and streaming are separate pipelines that receive the mixed frames and audio through `appsink` → `appsrc`, so they start and stop cleanly without touching the preview.

## Not included (yet)

- Studio mode (preview/program) and a virtual camera
- Browser audio is not a separate mixer channel; it plays through your default output

## Development

```bash
pip install pytest ruff
ruff check .
pytest
```

Build the AppImage locally with `./packaging/build-appimage.sh` (needs `libgirepository-2.0-dev`, `libcairo2-dev` and `pkg-config`). Pushing a `v*` tag builds it on GitHub Actions and publishes a release.

## Contributing

Bug reports and ideas are welcome as issues. If you want to change something yourself:

1. Fork the repository
2. Create a branch: `git checkout -b feature/your-feature`
3. Commit your changes: `git commit -m 'Add your feature'`
4. Push the branch: `git push origin feature/your-feature`
5. Open a pull request

How to run it locally is described under [Development](#development). For bigger changes, please open an issue first so we can talk about it.

## License

This project is licensed under the **Creative Commons Attribution-NonCommercial-ShareAlike (CC BY-NC-SA)** License.

- **License**: [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)

By contributing, you agree that your contributions will be licensed under the same license.

## Contact

Have questions or found a bug?
- Open an issue on GitHub
- Or reach out to me at [justin.lys26@gmail.com](mailto:justin.lys26@gmail.com)
