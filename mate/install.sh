#!/bin/sh
# Install Screen Snapper for MATE for the user running this: the
# `screen-snapper` command, and an autostart entry so it starts at login.
# It also (re)starts it now. Run it again after pulling or editing, or after
# moving the checkout; it's safe to repeat.
#
#   ./install.sh                 install (or update) and start it
#   ./install.sh --uninstall     stop it and remove it; saved grids are kept
#   ./install.sh --uninstall --purge   ...and delete the saved grids too
#
# Where things go follows the XDG variables, with the usual defaults:
#   command      $BINDIR (default ~/.local/bin), symlinked to this checkout
#   autostart    $XDG_CONFIG_HOME/autostart/screen-snapper.desktop
#   grids        $XDG_CONFIG_HOME/screen-snapper/grids.json
#   log          $XDG_STATE_HOME/screen-snapper.log

set -eu

HERE=$(cd "$(dirname "$0")" && pwd -P)
BIN=${BINDIR:-$HOME/.local/bin}
CONFIG=${XDG_CONFIG_HOME:-$HOME/.config}
STATE=${XDG_STATE_HOME:-$HOME/.local/state}
AUTOSTART=$CONFIG/autostart/screen-snapper.desktop
LOG=$STATE/screen-snapper.log

have() { command -v "$1" >/dev/null 2>&1; }
say() { echo "screen-snapper: $*"; }

uninstall=0 purge=0
for arg in "$@"; do
    case $arg in
        --uninstall) uninstall=1 ;;
        --purge) purge=1 ;;
        -h|--help) sed -n '2,16s/^# \{0,1\}//p' "$0"; exit 0 ;;
        *) echo "install.sh: unknown option $arg (try --help)" >&2; exit 2 ;;
    esac
done

# A running copy turns marco's edge tiling back on as it stops.
stop() {
    python3 "$HERE/screen_snapper.py" --stop || true
}

if [ $uninstall = 1 ]; then
    stop
    rm -f "$AUTOSTART"
    #  Only our own link: a `screen-snapper` that isn't one stays.
    if [ -L "$BIN/screen-snapper" ]; then rm -f "$BIN/screen-snapper"; fi
    if [ $purge = 1 ]; then
        rm -rf "$CONFIG/screen-snapper"
        say "removed, and the saved grids with it"
    else
        say "removed; saved grids are kept in $CONFIG/screen-snapper (--purge deletes them)"
    fi
    exit 0
fi

# -- What it needs ----------------------------------------------------------

if ! python3 -c 'import Xlib.ext.xinput' 2>/dev/null; then
    echo "install.sh: needs python-xlib: sudo apt install python3-xlib" >&2
    exit 1
fi
if ! python3 -c 'import gi; gi.require_version("Wnck", "3.0"); gi.require_version("Gtk", "3.0")
from gi.repository import Wnck, Gtk' 2>/dev/null; then
    echo "install.sh: needs PyGObject with GTK 3 and Wnck 3:" >&2
    echo "  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-wnck-3.0" >&2
    exit 1
fi
if have gsettings && [ "$(gsettings get org.mate.Marco.general compositing-manager 2>/dev/null)" = false ]; then
    say "note: marco's compositor is off, so the overlays can't be see-through."
    say "      Turn it on with: gsettings set org.mate.Marco.general compositing-manager true"
fi

# -- Install ------------------------------------------------------------------

mkdir -p "$BIN" "$(dirname "$AUTOSTART")" "$STATE"
chmod +x "$HERE/screen_snapper.py"
ln -sfn "$HERE/screen_snapper.py" "$BIN/screen-snapper"

cat > "$AUTOSTART" <<EOF
[Desktop Entry]
Type=Application
Name=Screen Snapper
Comment=Eighths snapping grid for window drags (Ctrl+drag)
Exec=sh -c 'exec "$BIN/screen-snapper" >>"$LOG" 2>&1'
X-MATE-Autostart-enabled=true
X-GNOME-Autostart-enabled=true
NoDisplay=true
EOF

stop
if [ -n "${DISPLAY:-}" ]; then
    setsid -f "$BIN/screen-snapper" >>"$LOG" 2>&1 </dev/null
    say "installed and started (log: $LOG)"
else
    say "installed; it starts at your next login"
fi
