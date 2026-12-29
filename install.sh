#!/usr/bin/env bash
set -e

SRC="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="$HOME/.local/share/tuxstudio/app"
BIN="$HOME/.local/bin/tuxstudio"
DESKTOP="$HOME/.local/share/applications/de.newtox.TuxStudio.desktop"
ICON="$HOME/.local/share/icons/hicolor/256x256/apps/de.newtox.TuxStudio.png"
OLD_BIN="$HOME/.local/bin/orbit"

if [ "$1" = "--uninstall" ]; then
    pkill -f "python3 -m tuxstudio" 2>/dev/null || true
    rm -rf "$APP_DIR" "$BIN" "$DESKTOP" "$ICON"
    [ -L "$OLD_BIN" ] && rm -f "$OLD_BIN"
    echo "TuxStudio removed. Your settings are kept in ~/.config/tuxstudio"
    exit 0
fi

if pgrep -u "$(id -u)" -f "python3 -m orbit" >/dev/null; then
    echo "Orbit is still running. Please quit it and run this script again."
    exit 1
fi

pkgs=()
python3 -c "import gi; gi.require_version('Gst', '1.0')" 2>/dev/null || pkgs+=(python3-gobject python3-gstreamer1)
python3 -c "import PySide6" 2>/dev/null || pkgs+=(python3-pyside6)
python3 -c "import cairo, gi; gi.require_foreign('cairo')" 2>/dev/null || pkgs+=(python3-cairo)
gst-inspect-1.0 compositor >/dev/null 2>&1 || pkgs+=(gstreamer1-plugins-base gstreamer1-plugins-good gstreamer1-plugins-bad-free)
gst-inspect-1.0 pipewiresrc >/dev/null 2>&1 || pkgs+=(pipewire-gstreamer)
gst-inspect-1.0 x264enc >/dev/null 2>&1 || pkgs+=(gstreamer1-plugins-ugly)
gst-inspect-1.0 avenc_aac >/dev/null 2>&1 || gst-inspect-1.0 fdkaacenc >/dev/null 2>&1 || pkgs+=(gstreamer1-libav)
command -v gst-inspect-1.0 >/dev/null || pkgs+=(gstreamer1)

if [ ${#pkgs[@]} -gt 0 ]; then
    echo "Missing packages: ${pkgs[*]}"
    if command -v dnf >/dev/null; then
        sudo dnf install -y "${pkgs[@]}" || echo "Some packages could not be installed (x264 and libav come from RPM Fusion)."
    else
        echo "Please install these packages with your package manager and run this script again."
        exit 1
    fi
fi
if ! python3 -c "from PySide6 import QtWebEngineWidgets" 2>/dev/null; then
    sudo dnf install -y python3-pyside6-webengine 2>/dev/null \
        || python3 -m pip install --user PySide6 \
        || echo "QtWebEngine not installed – browser sources stay unavailable."
fi

rm -rf "$APP_DIR"
mkdir -p "$APP_DIR" "$(dirname "$BIN")" "$(dirname "$DESKTOP")"
cp -r "$SRC/src/tuxstudio" "$APP_DIR/"
find "$APP_DIR" -name "__pycache__" -type d -prune -exec rm -rf {} +

cat > "$BIN" <<EOS
#!/bin/sh
PYTHONPATH="$APP_DIR\${PYTHONPATH:+:\$PYTHONPATH}" exec python3 -m tuxstudio "\$@"
EOS
chmod 755 "$BIN"

install -Dm644 "$SRC/data/tuxstudio.png" "$ICON"
sed "s|^Exec=.*|Exec=$BIN|" "$SRC/data/de.newtox.TuxStudio.desktop" > "$DESKTOP"

# TuxStudio was called Orbit before. The old command stays as a link, so hotkeys that use it keep working.
if [ -d "$HOME/.local/share/orbit/app" ]; then
    rm -rf "$HOME/.local/share/orbit/app" "$HOME/.local/share/applications/de.newtox.Orbit.desktop" \
        "$HOME/.local/share/icons/hicolor/256x256/apps/de.newtox.Orbit.png" "$OLD_BIN"
    ln -s "$BIN" "$OLD_BIN"
    echo "Replaced Orbit. TuxStudio takes over your scenes and settings on its first start."
fi
update-desktop-database "$(dirname "$DESKTOP")" 2>/dev/null || true
gtk-update-icon-cache -q "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

echo
echo "Done! Start TuxStudio from your application menu or with: tuxstudio"
case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo "Note: ~/.local/bin is not in your PATH – use the full path $BIN." ;;
esac
