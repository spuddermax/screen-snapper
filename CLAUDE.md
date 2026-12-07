# Screen Snapper

An eighths snapping grid for window drags. There are two editions:

- `screen-snapper@spuddermax/`: the original Cinnamon extension (GJS,
  `extension.js`). `docs/index.html` is a browser demo of the grid, and the
  README describes the behavior in full.
- `mate/`: the MATE/marco port, a Python daemon. `grid.py` is the pure
  grid math (tested in `mate/tests/`), `screen_snapper.py` the X11 daemon,
  `overlay.py` the GTK overlays, `install.sh` the installer, and `dev/` a
  nested Xephyr desktop for trying changes.

Read STATUS.md first: it holds the current state, the decisions already
made, and the next steps.

## This machine

- Linux Mint 22.3 with the MATE desktop and the marco window manager, on X11.
  Cinnamon is not installed, so the extension can't be run here, only the
  port.
- marco's compositor is on (`org.mate.Marco.general compositing-manager`),
  so see-through overlay windows work. Its window-drag modifier is Alt.
- marco's own edge tiling is `org.mate.Marco.general allow-tiling` (plus
  `allow-top-tiling`). The daemon turns it off while it runs, the same way the
  extension turns off Muffin's `edge-tiling`.
- Two 1920×1080 monitors: DVI-I-2-1 at (0,0) and eDP-1 at (1920,0).
- Available: python3 with python-xlib 0.33, PyGObject (Gtk 3, Wnck 3),
  pytest 7.4, xdotool, wmctrl, xinput and Xephyr. pytest-timeout is not
  installed (sudo needs a password); `mate/tests/conftest.py` gives each test
  a 2 s budget with SIGALRM instead, or uses pytest-timeout if it appears.

## Rules for the port

- Keep behavior identical to the extension (README is the spec), apart from
  the agreed omissions in STATUS.md.
- Keep the grid math (regions, classify, resolve, gridRect, spansOf,
  moveLine, handoff and so on) in a pure module with no X imports, so it can
  be tested quickly. X11/GTK code stays thin around it.
- `grids.json` (`~/.config/screen-snapper/grids.json`) keeps the extension's
  format and keys (`<monitor>:<W>x<H>/<workspace>` → fractions).
- Keep the README's MATE section true: how to install, run and uninstall it,
  and which features differ.
- Try daemon changes in the nested desktop (`mate/dev/nest.sh`, then
  `mate/dev/drive.py`), not on the real one: real drags take over
  Matthew's pointer, and the daemon changes marco's settings.
- Things learned about marco: it ignores moves while its own move grab is
  active (snap after the release); its resize handles reach ~12 px outside
  a window's frame; Escape cancels its resize and puts the window back;
  it unmaximizes a dragged maximized window (all four sides change, which
  is a move, not a resize); `_NET_WORKAREA` is one rect for all monitors, so
  work areas come from the panels' struts. python-xlib only announces XI
  2.0, so the daemon sends XIQueryVersion 2.2 itself (raw events during
  grabs need 2.1+) and decodes raw events from bytes.
