# Status

## Current state

The MATE edition in `mate/` is built and works in a nested marco (Xephyr):
Ctrl-drop snapping with the bands, current-band outline and preview; all
30 rects and the maximize rule; moving lines by Ctrl-dragging shared edges
(Ctrl+Shift even eighths, MIN_CELL, hand-offs, outer-edge takeover, dotted
lines, Escape); Ctrl after dragging past the band; off-grid windows joining
the grid; grids per monitor and workspace in `grids.json`, panels' struts
respected; re-adopting grid windows after a restart; Super+Ctrl+G; marco's
tiling off while running and back on at stop; `mate/install.sh` (install,
restart, `--uninstall`, `--purge`). The grid math matches the extension's
JS on 4000 random cases; `python3 -m pytest mate/tests` has 35 tests.

Agreed omissions (Muffin-only): Shift snapping view and keep-tiled-size.

It is pushed to GitHub, and the README and the landing page
(`docs/index.html`) cover both editions. It is installed on the real desktop
(2026-12-07): `~/.local/bin/screen-snapper` links to this checkout, it
autostarts at login, and it is running with marco's tiling turned off. Real
daily use hasn't started yet. Two monitors were checked read-only on the
real display (work areas: eDP-1 loses the 27 px panel, DVI-I-2-1 is full);
Xephyr can't show GTK two monitors.

## Next steps

1. Matthew uses it day to day on both monitors and a couple of
   workspaces. Watch `~/.local/state/screen-snapper.log`
   (`screen-snapper --verbose` in a terminal for a log of each drag).
2. Things to watch for in real use: apps with client-side decorations
   (`_GTK_FRAME_EXTENTS` is handled but untried), terminals with size
   steps, and whether Alt+middle-drag resizes are picked up.
