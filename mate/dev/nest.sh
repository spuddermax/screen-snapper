#!/bin/bash
# Try the daemon in a nested X server (Xephyr) with its own marco, without
# touching the real desktop's pointer or settings.
#
#   mate/dev/nest.sh [WxH]     start Xephyr :5 + marco, two test windows and a
#                              27 px dock, then the daemon (--verbose)
#   mate/dev/nest.sh daemon    restart just the daemon (after editing it)
#   mate/dev/nest.sh stop      stop it all
#
# Then drive it with mate/dev/drive.py, e.g.
#   mate/dev/drive.py move Editor 15 400 ctrl
# Settings (a keyfile, so marco and the daemon share them), grids and logs
# live in $NEST (default /tmp/screen-snapper-nest).
set -u
HERE=$(cd "$(dirname "$0")" && pwd -P)
NEST=${NEST:-/tmp/screen-snapper-nest}
mkdir -p "$NEST/home"
HOST_DISPLAY=${DISPLAY:-:0}
export DISPLAY=:5 XDG_CONFIG_HOME=$NEST/home GSETTINGS_BACKEND=keyfile XDG_RUNTIME_DIR=$NEST

kill_pid() { [ -f "$NEST/$1.pid" ] && kill "$(cat "$NEST/$1.pid")" 2>/dev/null; rm -f "$NEST/$1.pid"; }
start() { setsid "$@" >>"$NEST/$NAME.log" 2>&1 & echo $! > "$NEST/$NAME.pid"; }

daemon() {
    kill_pid daemon; sleep 0.3
    : > "$NEST/daemon.log"
    NAME=daemon start python3 "$HERE/../screen_snapper.py" --verbose
    sleep 1; cat "$NEST/daemon.log"
}

case ${1:-} in
    daemon) daemon; exit ;;
    stop) for p in daemon editor browser dock marco xephyr; do kill_pid $p; done; exit ;;
esac

for p in daemon editor browser dock marco xephyr; do kill_pid $p; done; sleep 0.5
SIZE=${1:-1600x900}; W=${SIZE%x*}; H=${SIZE#*x}
NAME=xephyr DISPLAY=$HOST_DISPLAY start Xephyr :5 -ac -screen "$SIZE" -title nested-snapper; sleep 1
NAME=marco start marco --composite --replace; sleep 1
wmctrl -n 2
NAME=dock start python3 "$HERE/testwin.py" --dock 0 "$W" "$H" 27
NAME=editor start python3 "$HERE/testwin.py" Editor 100 100 500 300
NAME=browser start python3 "$HERE/testwin.py" Browser 900 100 500 300
sleep 1.5
daemon
