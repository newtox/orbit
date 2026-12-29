if [ -z "${TUXSTUDIO_KEEP_QT_THEME:-}" ]; then
    export QT_QPA_PLATFORMTHEME=xdgdesktopportal
fi
export QTWEBENGINE_DISABLE_SANDBOX="${QTWEBENGINE_DISABLE_SANDBOX:-1}"
exec {{ python-executable }} -s -m tuxstudio "$@"
