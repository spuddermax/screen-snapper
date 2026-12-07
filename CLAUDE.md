# Screen Snapper

An eighths snapping grid for window drags. There are two editions:

- `screen-snapper@spuddermax/`: the original Cinnamon extension (GJS,
  `extension.js`). `docs/index.html` is a browser demo of the grid, and the
  README describes the behavior in full.
- `mate/`: the MATE/marco port, a Python daemon (in progress; see
  STATUS.md).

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
  pytest 7.4, xdotool, wmctrl and xinput. pytest-timeout is **not**
  installed yet (`sudo apt install python3-pytest-timeout`); tests get a 2 s
  budget each.

## Rules for the port

- Keep behavior identical to the extension (README is the spec), apart from
  the agreed omissions in STATUS.md.
- Keep the grid math (regions, classify, resolve, gridRect, spansOf,
  moveLine, handoff and so on) in a pure module with no X imports, so it can
  be tested quickly. X11/GTK code stays thin around it.
- `grids.json` (`~/.config/screen-snapper/grids.json`) keeps the extension's
  format and keys (`<monitor>:<W>x<H>/<workspace>` → fractions).
- Update the README when the MATE edition works: add how to install, run and
  uninstall it, and say which features differ.
