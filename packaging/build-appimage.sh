#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON_VERSION="${PYTHON_VERSION:-3.12}"
VERSION="$(python3 -c "import re; print(re.search(r'__version__ = \"(.+)\"', open('$ROOT/src/tuxstudio/__init__.py').read()).group(1))")"
BUILD="$ROOT/build/appimage"
APPDIR="$BUILD/TuxStudio-x86_64"
OUT="$ROOT/dist/TuxStudio-$VERSION-x86_64.AppImage"
PYGOBJECT_VERSION="${PYGOBJECT_VERSION:-3.52.4}"
APPIMAGETOOL_URL="https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
PYTHON="${PYTHON:-python$PYTHON_VERSION}"

if ! "$PYTHON" -c "import python_appimage" 2>/dev/null; then
    "$PYTHON" -m pip install --user python-appimage
fi

rm -rf "$BUILD"
mkdir -p "$BUILD/recipe" "$BUILD/wheel" "$ROOT/dist"

"$PYTHON" -m pip wheel --no-deps -w "$BUILD/wheel" "$ROOT"
"$PYTHON" -m pip wheel --no-cache-dir --no-deps -w "$BUILD/wheel" pycairo
"$PYTHON" -m pip wheel --no-cache-dir --no-deps -w "$BUILD/wheel" "PyGObject==$PYGOBJECT_VERSION" \
    --config-settings=setup-args=-Dpycairo=enabled
cp "$ROOT/packaging/appimage/"* "$BUILD/recipe/"
cp "$ROOT/data/tuxstudio.png" "$BUILD/recipe/de.newtox.TuxStudio.png"
{
    ls "$BUILD"/wheel/pycairo-*.whl
    ls "$BUILD"/wheel/pygobject-*.whl
    echo "PySide6"
    ls "$BUILD"/wheel/tuxstudio-*.whl
} > "$BUILD/recipe/requirements.txt"

ARGS=(-p "$PYTHON_VERSION" --no-packaging)
if [ -n "${BASE_IMAGE:-}" ]; then
    ARGS+=(-b "$BASE_IMAGE")
fi
(cd "$BUILD" && "$PYTHON" -m python_appimage build app "${ARGS[@]}" recipe)
BUILT="$(find "$BUILD" -maxdepth 1 -type d -name "*-x86_64" | head -n1)"
if [ -z "$BUILT" ]; then
    echo "python-appimage did not create an AppDir"
    exit 1
fi
if [ "$BUILT" != "$APPDIR" ]; then
    mv "$BUILT" "$APPDIR"
fi

SITE="$(echo "$APPDIR"/opt/python*/lib/python*/site-packages)"
PYSIDE="$SITE/PySide6"
QT="$PYSIDE/Qt"

rm -rf "$SITE"/pip "$SITE"/pip-*.dist-info
rm -rf "$QT/metatypes" "$PYSIDE/include" "$PYSIDE/typesystems" "$PYSIDE/scripts" "$PYSIDE/glue" "$PYSIDE/doc"
find "$QT/translations" -maxdepth 1 -type f ! -name "qtbase_de.qm" ! -name "qtbase_en.qm" -delete 2>/dev/null || true
rm -rf "$QT/plugins/designer" "$QT/plugins/qmltooling" "$QT/plugins/sqldrivers" "$QT/plugins/sceneparsers" \
       "$QT/plugins/geometryloaders" "$QT/plugins/renderers" "$QT/plugins/assetimporters" \
       "$QT/plugins/wayland-graphics-integration-server" "$QT/plugins/egldeviceintegrations" \
       "$QT/plugins/printsupport" "$QT/plugins/multimedia" "$QT/plugins/sensors" "$QT/plugins/texttospeech" \
       "$QT/plugins/position" "$QT/plugins/canbus" "$QT/plugins/webview"
rm -f "$QT/plugins/platforms/"libqeglfs* "$QT/plugins/platforms/"libqlinuxfb* \
      "$QT/plugins/platforms/"libqvnc* "$QT/plugins/platforms/"libqvkkhrdisplay*
find "$PYSIDE" -maxdepth 1 -type f \( -name "*.pyi" -o \( -perm -u+x ! -name "*.so*" \) \) -delete
for mod in 3D Bluetooth Charts DataVisualization Designer Graphs Help Location Multimedia Nfc Pdf Quick3D \
           RemoteObjects Scxml Sensors SerialBus SerialPort Sql SpatialAudio StateMachine Test TextToSpeech \
           UiTools VirtualKeyboard WebSockets WebView WaylandCompositor HttpServer; do
    rm -f "$QT/lib/libQt6$mod"*
done
for mod in Qt3D QtBluetooth QtCharts QtDataVisualization QtDesigner QtGraphs QtHelp QtLocation QtMultimedia \
           QtNfc QtPdf QtQuick3D QtRemoteObjects QtScxml QtSensors QtSerialBus QtSerialPort QtSql QtSpatialAudio \
           QtStateMachine QtTest QtTextToSpeech QtUiTools QtWebSockets QtWebView QtHttpServer; do
    rm -f "$PYSIDE/$mod"*
done
find "$APPDIR" -name "__pycache__" -type d -prune -exec rm -rf {} +

rm -rf "$QT/qml" "$QT/plugins/geoservices"

broken() {
    LD_LIBRARY_PATH="$QT/lib" ldd "$1" 2>/dev/null | grep "not found" | grep -qi "qt6"
}

while true; do
    removed=0
    while IFS= read -r -d '' file; do
        if broken "$file"; then
            rm -f "$file"
            removed=1
        fi
    done < <(find "$QT/lib" "$QT/plugins" "$PYSIDE" -maxdepth 3 -name "*.so*" -type f -print0)
    [ "$removed" = 0 ] && break
done

needed=(QtCore QtGui QtWidgets QtSvg QtNetwork QtWebChannel QtWebEngineCore QtWebEngineWidgets)
for mod in "${needed[@]}"; do
    if ! ls "$PYSIDE/$mod".*.so >/dev/null 2>&1; then
        echo "Needed module $mod was removed"
        exit 1
    fi
done
if [ ! -x "$QT/libexec/QtWebEngineProcess" ] || broken "$QT/libexec/QtWebEngineProcess"; then
    echo "QtWebEngineProcess is missing or broken"
    exit 1
fi

fetch_debs() {
    local release="$1" dest="$2"
    shift 2
    local apt="$BUILD/apt-$release"
    mkdir -p "$apt/lists/partial" "$apt/cache/archives/partial" "$apt/etc/apt.conf.d" "$apt/etc/preferences.d" "$dest"
    cat > "$apt/etc/sources.list" <<EOS
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu $release main universe multiverse
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://archive.ubuntu.com/ubuntu $release-updates main universe multiverse
deb [signed-by=/usr/share/keyrings/ubuntu-archive-keyring.gpg] http://security.ubuntu.com/ubuntu $release-security main universe multiverse
EOS
    local opts=(-o "Dir::Etc=$apt/etc" -o "Dir::Etc::sourcelist=$apt/etc/sources.list" -o "Dir::Etc::sourceparts=-"
                -o "Dir::State::Lists=$apt/lists" -o "Dir::Cache=$apt/cache" -o "Dir::State::status=/dev/null"
                -o "APT::Architecture=amd64" -o "Debug::NoLocking=1")
    apt-get "${opts[@]}" update -qq
    (cd "$dest" && apt-get "${opts[@]}" download "$@")
}

bundle_set() {
    local release="$1" target="$2" plugins="$3" libs="$4"
    shift 4
    local work="$BUILD/gst-fallback/$release"
    rm -rf "$work"
    mkdir -p "$work/root" "$target/lib"
    fetch_debs "$release" "$work/debs" "$@"
    for deb in "$work"/debs/*.deb; do
        dpkg-deb -x "$deb" "$work/root"
    done
    local libdir="$work/root/usr/lib/x86_64-linux-gnu"
    for plugin in $plugins; do
        install -m644 "$libdir/gstreamer-1.0/libgst$plugin.so" "$target/"
        patchelf --set-rpath '$ORIGIN/lib' "$target/libgst$plugin.so"
    done
    for lib in $libs; do
        install -m644 "$(readlink -f "$libdir/$lib")" "$target/lib/$lib"
        patchelf --set-rpath '$ORIGIN' "$target/lib/$lib"
    done
    for lib in $libs; do
        case "$lib" in
            libgst*) ;;
            *) continue ;;
        esac
        local private="libtuxstudio-${lib#lib}"
        mv "$target/lib/$lib" "$target/lib/$private"
        patchelf --set-soname "$private" "$target/lib/$private"
        for file in "$target"/*.so "$target"/lib/*; do
            patchelf --replace-needed "$lib" "$private" "$file"
        done
    done
}

bundle_gst_fallback() {
    local target="$APPDIR/opt/gst-fallback"
    if ! command -v apt-get >/dev/null || ! command -v dpkg-deb >/dev/null || ! command -v patchelf >/dev/null; then
        echo "Skipping GStreamer fallback plugins (needs apt-get, dpkg-deb and patchelf)"
        return
    fi
    rm -rf "$target"
    bundle_set noble "$target/1.24" \
        "openh264 va voaacenc videoparsersbad rtmp2 flv isomp4 matroska audioparsers" \
        "libgstcodecparsers-1.0.so.0 libgstcodecs-1.0.so.0 libgstva-1.0.so.0 libopenh264.so.7 libvo-aacenc.so.0 libgudev-1.0.so.0" \
        gstreamer1.0-plugins-bad gstreamer1.0-plugins-good libgstreamer-plugins-bad1.0-0 libopenh264-7 \
        libvo-aacenc0 libgudev-1.0-0
    bundle_set jammy "$target/1.20" \
        "openh264 vaapi voaacenc videoparsersbad rtmp2 flv isomp4 matroska audioparsers" \
        "libgstcodecparsers-1.0.so.0 libopenh264.so.6 libvo-aacenc.so.0" \
        gstreamer1.0-plugins-bad gstreamer1.0-plugins-good gstreamer1.0-vaapi libgstreamer-plugins-bad1.0-0 \
        libopenh264-6 libvo-aacenc0
}

bundle_gst_fallback

ln -sfn de.newtox.TuxStudio.png "$APPDIR/.DirIcon"
for wrapper in "$APPDIR"/usr/bin/python*; do
    if [ -f "$wrapper" ] && head -c 2 "$wrapper" | grep -q '#!'; then
        sed -i 's|^"\$APPDIR/opt/python|exec "$APPDIR/opt/python|' "$wrapper"
    fi
done

if [ -n "${NO_PACKAGING:-}" ]; then
    echo "AppDir left in $APPDIR"
    exit 0
fi

TOOL="${APPIMAGETOOL:-$BUILD/appimagetool}"
if [ ! -x "$TOOL" ]; then
    curl -fsSL -o "$TOOL" "$APPIMAGETOOL_URL"
    chmod +x "$TOOL"
fi

ARCH=x86_64 APPIMAGE_EXTRACT_AND_RUN=1 "$TOOL" --no-appstream "$APPDIR" "$OUT"
chmod +x "$OUT"
echo "Built $OUT"
