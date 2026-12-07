# Status

## Current state

Nothing for MATE has been written yet. The Cinnamon extension is unchanged.

## Decided (with Matthew, 2026-12-07)

Port the extension to MATE as a **Python daemon** in `mate/`, with **full grid
parity**:

- Ctrl-drag snapping: drop bands, the outline of the band under the pointer,
  the orange preview, and all 30 rectangles (`resolve()` rules).
- Moving grid lines by Ctrl-dragging shared edges, with Ctrl+Shift jumping to
  even eighths, the MIN_CELL limit, hand-off to hidden lines, taking over a
  line from an outer edge, the dotted grid lines, and Escape to cancel.
- Off-grid windows: Ctrl snaps the dragged edge to lines, and the window joins
  the grid once all four edges are on it. Pressing Ctrl after dragging past
  the band snaps the edge to the next line.
- One grid per monitor and per workspace, saved in the same `grids.json`.
  Windows sitting exactly on grid cells are adopted again after a restart.
- Super+Ctrl+G resets the grid under the pointer.
- It starts at login through XDG autostart, and `install.sh`-style setup and
  uninstall work as in Matthew's `~/projects/window-layout`.

**Left out:** Shift edge snapping (the Ctrl+Shift view while moving) and
keep-tiled-size. Both depend on Muffin hooks that marco doesn't have.

## Plan

1. `mate/grid.py`: pure port of the grid logic from `extension.js`, from
   `regions` to `moveLine`/`outerLine`, plus the ResizeSession update math
   (`_plainRect`, `_sideAt`, `_ctrlMode`, the snap/line/off-grid branches) as
   plain functions. Add pytest tests under `mate/tests/` that check outcomes,
   such as drop spot → rect, line moves and hand-offs, and limits.
2. `mate/screen_snapper.py`: the daemon.
   - **Watching drags:** marco sends no grab signals, so use XInput2 raw
     events on the root (ButtonPress/Release, Motion, and key state from
     `query_pointer` masks). Raw events still arrive while marco holds the
     pointer grab. Use Wnck (or `_NET_FRAME_EXTENTS` plus geometry) to tell a
     move (the position changes, the size doesn't) from a resize, and which
     sides are moving.
   - **Move drags:** while Ctrl is held, show the bands, the current-band
     outline and the preview. On release with Ctrl still down, place the
     window (`_NET_MOVERESIZE_WINDOW`, or Wnck `set_geometry`, which handles
     frame extents). The "max" rule maximizes the window.
   - **Resize drags on grid windows** (and off-grid ones once Ctrl goes
     down): take the drag over, as the extension does with
     `end_grab_op` + `pushModal`. End marco's resize, for example with an
     XTest button release, then `XGrabPointer`/`XGrabKeyboard` on our own
     window and run the session ourselves at about 16 ms per frame. Always
     ungrab on errors. Escape cancels. Check this approach early, because it
     is the riskiest part.
   - **Overlays:** override-redirect, RGBA GTK windows with an empty input
     shape (click-through) that cover each monitor. Draw them with cairo in
     the colors from `stylesheet.css`.
   - **Hotkey:** `XGrabKey` Super+Ctrl+G on the root window (also grab it
     with the NumLock and CapsLock variants).
   - **marco tiling:** turn off `allow-tiling`, keep a marker file, and
     restore it on exit (SIGTERM/SIGINT), as the extension does.
3. `mate/install.sh` (link the command into `~/.local/bin`, add the autostart
   `.desktop` file, `--uninstall`), the README section, and an end-to-end try
   on this desktop: drag real windows on both monitors and two workspaces.

## Next step

Start at plan step 1. Install pytest-timeout first, or add a `conftest.py`
fallback timeout if Matthew prefers not to install it.
