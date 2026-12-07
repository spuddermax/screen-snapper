#!/usr/bin/env python3
"""Screen Snapper for MATE: an eighths snapping grid for window drags.

The MATE/marco edition of the Cinnamon extension in
../screen-snapper@spuddermax (README.md is the spec). A small daemon:

  * Watches mouse buttons with XInput2 raw events, which arrive even while
    marco holds the pointer for a move or resize, and tells a move from a
    resize by how the window's frame changes.
  * Move drags with Ctrl: shows the drop bands and the orange preview, and
    on release (Ctrl still down) puts the window in its grid cells.
  * Resize drags on grid windows, or on any window once Ctrl goes down:
    cancels marco's resize (a synthetic Escape, so marco puts the window
    back) and runs the drag itself under its own pointer and keyboard grab,
    moving grid lines and every window on them.
  * Super+Ctrl+G puts the grid under the pointer back to even eighths.
  * Turns marco's own edge tiling off while it runs, and back on at exit.

The grid math lives in grid.py (no X imports); this file is the thin X11
and GTK layer around it. Run with --verbose to log what it does.
"""
import fcntl
import json
import os
import signal
import struct
import sys
import time
import traceback

os.environ.setdefault('GDK_SCALE', '1')   # overlays in device pixels
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import gi  # noqa: E402

gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('Wnck', '3.0')
from gi.repository import Gdk, Gio, GLib, Gtk, Wnck  # noqa: E402

import Xlib.display  # noqa: E402
import Xlib.error  # noqa: E402
import Xlib.X as X  # noqa: E402
import Xlib.XK as XK  # noqa: E402
from Xlib.ext import xinput, xtest  # noqa: E402

import grid as g  # noqa: E402
import overlay  # noqa: E402
from grid import Rect  # noqa: E402

# How often (ms) to check the pointer and keys during a drag.
POLL_MS = 20
# Shortest gap (ms) between window updates while dragging an edge.
FRAME_MS = 16
# How long (ms) after a drop marco needs to finish the move before we place.
SNAP_DELAY_MS = 40
# How long (ms) after a snap to check the window landed exactly.
SETTLE_MS = 120
# How far (px) outside a window's frame marco's resize handles reach.
GRAB_MARGIN = 12
# Buttons that can start a drag (marco: 1 moves or resizes by the frame,
# Alt+1 moves, Alt+2 resizes).
DRAG_BUTTONS = (1, 2)

MARCO_SCHEMA = 'org.mate.Marco.general'
TILING_KEY = 'allow-tiling'

CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), 'screen-snapper')
GRIDS_FILE = os.path.join(CONFIG_DIR, 'grids.json')
TILING_MARKER = os.path.join(CONFIG_DIR, 'marco-tiling-was-on')

# XInput2 raw event types.
RAW_PRESS = 15
RAW_RELEASE = 16
GENERIC_EVENT = 35

CURSORS = {   # X font cursor glyphs for each resize direction
    ('right',): 96, ('left',): 70, ('top',): 138, ('bottom',): 16,
    ('top', 'right'): 136, ('top', 'left'): 134,
    ('bottom', 'right'): 14, ('bottom', 'left'): 12,
}

VERBOSE = False


def log(*a):
    print('screen-snapper:', *a, file=sys.stderr, flush=True)


def debug(*a):
    if VERBOSE:
        log(*a)


# ---------------------------------------------------------------------------
# Saved grids

class Grids:
    """Grid fractions per monitor and workspace, in the extension's
    grids.json format."""

    def __init__(self):
        self.fractions = {}
        try:
            with open(GRIDS_FILE) as f:
                self.fractions = json.load(f) or {}
        except (OSError, ValueError):
            pass

    def save(self):
        try:
            os.makedirs(CONFIG_DIR, exist_ok=True)
            tmp = GRIDS_FILE + '.tmp'
            with open(tmp, 'w') as f:
                json.dump(self.fractions, f, indent=1)
            os.replace(tmp, GRIDS_FILE)
        except OSError as e:
            log(f'could not write {GRIDS_FILE}: {e}')

    def get(self, key):
        return self.fractions.get(key)

    def put(self, key, fractions):
        if fractions is None:
            self.fractions.pop(key, None)
        else:
            self.fractions[key] = fractions
        self.save()


# ---------------------------------------------------------------------------
# The daemon

class Snapper:
    def __init__(self):
        self.x = Xlib.display.Display()
        self.root = self.x.screen().root
        self.atoms = {}
        self.grids = Grids()
        self.tracked = {}       # xid -> {'monitor', 'ws', 'l', 's'}
        self.watch = None       # Watch for the button held now, if any
        self.session = None     # ResizeSession while we run an edge drag
        self.pending_snap = 0
        self.screen = Wnck.Screen.get_default()
        self.screen.force_update()
        self.screen.connect('window-closed', self._on_window_closed)
        self.tiling = None
        self.turned_off_tiling = False
        scale = Gio.Settings.new('org.mate.interface').get_int('window-scaling-factor')
        g.SCALE = scale if scale > 0 else 1

        # XInput 2.2, so raw events still arrive while marco grabs the pointer.
        xinput.XIQueryVersion(display=self.x.display,
                              opcode=self.x.display.get_extension_major(xinput.extname),
                              major_version=2, minor_version=2)
        self.root.xinput_select_events([(xinput.AllMasterDevices,
                                         xinput.RawButtonPressMask | xinput.RawButtonReleaseMask)])
        self._grab_hotkey()
        self.x.sync()
        self.on_lost = lambda: None   # main() sets this to quit
        GLib.io_add_watch(self.x.fileno(), GLib.PRIORITY_HIGH,
                          GLib.IO_IN | GLib.IO_HUP | GLib.IO_ERR, self._on_x)

    # -- X helpers ---------------------------------------------------------

    def atom(self, name):
        if name not in self.atoms:
            self.atoms[name] = self.x.intern_atom(name)
        return self.atoms[name]

    def xwin(self, xid):
        return self.x.create_resource_object('window', xid)

    def prop(self, xid, name, kind=X.AnyPropertyType):
        try:
            p = self.xwin(xid).get_full_property(self.atom(name), kind)
        except Xlib.error.XError:
            return None
        return list(p.value) if p else None

    def pointer(self):
        """(x, y, mask) of the pointer now."""
        p = self.root.query_pointer()
        return p.root_x, p.root_y, p.mask

    def pump(self):
        """Handle X events already read into Xlib's queue. (A reply can
        pull events in with it, after which the socket no longer wakes us.)"""
        while self.x.pending_events():
            self._handle(self.x.next_event())

    def _on_x(self, fd, cond):
        try:
            if cond & (GLib.IO_HUP | GLib.IO_ERR):
                raise Xlib.error.ConnectionClosedError('X server')
            self.pump()
        except Xlib.error.ConnectionClosedError:
            log('lost the X connection; quitting')
            self.on_lost()
            return False
        except Exception:
            log('error handling X events:\n' + traceback.format_exc())
        return True

    def _handle(self, ev):
        if ev.type == GENERIC_EVENT and getattr(ev, 'evtype', None) in (RAW_PRESS, RAW_RELEASE):
            data = ev.data if isinstance(ev.data, bytes) else b''
            if len(data) >= 10:
                _deviceid, _time, button = struct.unpack_from('=HII', data, 0)
                if ev.evtype == RAW_PRESS:
                    self._on_press(button)
                else:
                    self._on_release(button)
            return
        if self.session:
            self.session.on_event(ev)
            return
        if ev.type == X.KeyPress and ev.detail == self.hotkey:
            self._safe(self.reset_grid)

    def _safe(self, fn, *a):
        try:
            fn(*a)
        except Exception:
            log('error:\n' + traceback.format_exc())

    # -- Monitors, workspaces, windows -------------------------------------

    def monitors(self):
        disp = Gdk.Display.get_default()
        out = []
        for i in range(disp.get_n_monitors()):
            r = disp.get_monitor(i).get_geometry()
            out.append(Rect(r.x, r.y, r.width, r.height))
        return out

    def work_area(self, monitor):
        geo = self.root.get_geometry()
        struts = []
        for xid in self.prop(self.root.id, '_NET_CLIENT_LIST') or []:
            s = self.prop(xid, '_NET_WM_STRUT_PARTIAL')
            if s and len(s) >= 12:
                struts.append(s[:12])
                continue
            s = self.prop(xid, '_NET_WM_STRUT')
            if s and len(s) >= 4:
                struts.append(g.strut_partial(s[:4], geo.width, geo.height))
        return g.work_area(self.monitors()[monitor], struts, geo.width, geo.height)

    def ws_index(self):
        ws = self.screen.get_active_workspace()
        return ws.get_number() if ws else 0

    def grid_key(self, monitor, ws):
        m = self.monitors()[monitor]
        return g.grid_key(monitor, m.width, m.height, ws)

    def grid_for(self, monitor, ws):
        return g.grid_from(self.work_area(monitor), self.grids.get(self.grid_key(monitor, ws)))

    def save_grid(self, monitor, ws, grid):
        self.grids.put(self.grid_key(monitor, ws), g.fractions_of(grid))

    def wnck(self, xid):
        return Wnck.Window.get(xid)

    def frame(self, xid):
        """A window's visible frame rect, or None if it has gone."""
        try:
            w = self.xwin(xid)
            geo = w.get_geometry()
            t = w.translate_coords(self.root, 0, 0)
        except Xlib.error.XError:
            return None
        client = Rect(-t.x, -t.y, geo.width, geo.height)
        net = self.prop(xid, '_NET_FRAME_EXTENTS') or [0, 0, 0, 0]
        gtk = self.prop(xid, '_GTK_FRAME_EXTENTS') or [0, 0, 0, 0]
        return g.frame_rect(client, net[:4], gtk[:4])

    def frame_xid(self, xid):
        """The window marco's frame wraps a client in (a child of the root)."""
        try:
            w = self.xwin(xid)
            while True:
                parent = w.query_tree().parent
                if not parent or parent.id == self.root.id:
                    return w.id
                w = parent
        except Xlib.error.XError:
            return xid

    def client_message(self, xid, name, data):
        from Xlib.protocol import event
        ev = event.ClientMessage(window=self.xwin(xid), client_type=self.atom(name),
                                 data=(32, (list(data) + [0] * 5)[:5]))
        self.root.send_event(ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)

    def set_maximized(self, xid, on):
        self.client_message(xid, '_NET_WM_STATE', [1 if on else 0,
                                                   self.atom('_NET_WM_STATE_MAXIMIZED_VERT'),
                                                   self.atom('_NET_WM_STATE_MAXIMIZED_HORZ'), 2])

    def place(self, xid, rect):
        """Move and resize a window so its visible frame is rect."""
        w = self.wnck(xid)
        if w and (w.is_maximized() or w.is_maximized_horizontally() or w.is_maximized_vertically()):
            self.set_maximized(xid, False)
        net = (self.prop(xid, '_NET_FRAME_EXTENTS') or [0, 0, 0, 0])[:4]
        gtk = (self.prop(xid, '_GTK_FRAME_EXTENTS') or [0, 0, 0, 0])[:4]
        c = g.client_rect(rect, net, gtk)
        # StaticGravity (10): x, y are the client's own position. Flags: x,
        # y, width and height given; from a pager, so marco obeys it.
        flags = 10 | (0xF << 8) | (2 << 12)
        debug('place', hex(xid), tuple(rect))
        self.client_message(xid, '_NET_MOVERESIZE_WINDOW', [flags, c.x, c.y, c.width, c.height])
        self.x.flush()

    def is_normal(self, w):
        return w.get_window_type() in (Wnck.WindowType.NORMAL, Wnck.WindowType.DIALOG)

    def can_resize(self, w):
        acts = w.get_actions()
        return bool(acts & Wnck.WindowActions.RESIZE)

    def windows_near(self, px, py):
        """Normal windows on the current workspace a press at a point may
        drag, topmost first, as {xid: frame rect}. marco's resize handles
        reach a little outside a window's frame, so the window under the
        pointer isn't always the one that moves."""
        ws = self.screen.get_active_workspace()
        m = GRAB_MARGIN
        out = {}
        for w in reversed(self.screen.get_windows_stacked()):
            if w.is_minimized() or not self.is_normal(w):
                continue
            if ws and not w.is_on_workspace(ws):
                continue
            r = self.frame(w.get_xid())
            if r and r.x - m <= px < r.right + m and r.y - m <= py < r.bottom + m:
                out[w.get_xid()] = r
        return out

    # -- Grid windows --------------------------------------------------------

    def track(self, xid, monitor, ws, spans):
        self.tracked[xid] = {'monitor': monitor, 'ws': ws, 'l': list(spans['l']), 's': list(spans['s'])}

    def untrack(self, xid):
        self.tracked.pop(xid, None)

    def _on_window_closed(self, screen, w):
        xid = w.get_xid()
        self.untrack(xid)
        if self.session:
            self.session.window_closed(xid)

    def is_on_grid(self, xid, info, grid, rect=None):
        """Is a tracked window still where its grid put it? rect: its frame,
        if known (it may be mid-drag)."""
        w = self.wnck(xid)
        if not w or w.is_maximized() or w.is_fullscreen():
            return False
        rect = rect or self.frame(xid)
        if not rect or g.monitor_of(rect, self.monitors()) != info['monitor']:
            return False
        ws = w.get_workspace()
        if not w.is_pinned() and (not ws or ws.get_number() != info['ws']):
            return False
        return g.is_on_rect(rect, g.grid_rect(grid, info))

    def adopt(self, monitor, ws_index, grid):
        """Track untracked windows that sit exactly on a grid rect, so the
        grid still knows its windows after a restart."""
        mons = self.monitors()
        for w in self.screen.get_windows():
            xid = w.get_xid()
            if xid in self.tracked or w.is_minimized() or w.get_window_type() != Wnck.WindowType.NORMAL:
                continue
            if not self.can_resize(w) or w.is_maximized() or w.is_fullscreen():
                continue
            ws = w.get_workspace()
            if not w.is_pinned() and (not ws or ws.get_number() != ws_index):
                continue
            r = self.frame(xid)
            if not r or g.monitor_of(r, mons) != monitor:
                continue
            sp = g.adopt_spans(grid, r)
            if sp:
                self.track(xid, monitor, ws_index, sp)

    def members(self, monitor, ws, grid, known=None):
        """Tracked windows on a monitor and workspace that are still on its
        grid; ones that have wandered off are dropped. known: {xid: rect}
        for windows whose frame is known better than X's (mid-drag)."""
        known = known or {}
        self.adopt(monitor, ws, grid)
        out = []
        for xid, info in list(self.tracked.items()):
            if info['monitor'] != monitor or info['ws'] != ws:
                continue
            if self.is_on_grid(xid, info, grid, known.get(xid)):
                out.append(xid)
            else:
                self.untrack(xid)
        return out

    def reset_grid(self):
        """Super+Ctrl+G: put the grid under the pointer, on the current
        workspace, back to even eighths and move its windows to match."""
        px, py, _ = self.pointer()
        monitor = g.monitor_at(px, py, self.monitors())
        ws = self.ws_index()
        members = self.members(monitor, ws, self.grid_for(monitor, ws))
        self.grids.put(self.grid_key(monitor, ws), None)
        grid = self.grid_for(monitor, ws)
        for xid in members:
            self.place(xid, g.grid_rect(grid, self.tracked[xid]))
        log(f'grid reset on monitor {monitor}, workspace {ws + 1}')

    def _grab_hotkey(self):
        self.hotkey = self.x.keysym_to_keycode(XK.string_to_keysym('g'))
        mods = X.Mod4Mask | X.ControlMask
        for extra in (0, X.LockMask, X.Mod2Mask, X.LockMask | X.Mod2Mask):
            self.root.grab_key(self.hotkey, mods | extra, True, X.GrabModeAsync, X.GrabModeAsync,
                               onerror=lambda *a: log('Super+Ctrl+G is taken by another program'))

    # -- Drags ---------------------------------------------------------------

    def _on_press(self, button):
        if button not in DRAG_BUTTONS or self.session or self.watch:
            return
        px, py, mask = self.pointer()
        near = self.windows_near(px, py)
        if near:
            self.watch = Watch(self, button, near, px, py, mask)

    def _on_release(self, button):
        if self.watch and self.watch.button == button:
            w, self.watch = self.watch, None
            self._safe(w.finish)

    def apply_target(self, xid, monitor, ws, target):
        if target['res']['rule'] == 'max':
            self.untrack(xid)
            self.set_maximized(xid, True)
            self.x.flush()
            return
        self.place(xid, target['rect'])
        self.track(xid, monitor, ws, target['res'])
        # marco can land a window it had tiled a pixel off the first time;
        # check once and place it again.
        def settle():
            r = self.frame(xid)
            if r and r != target['rect'] and xid in self.tracked:
                debug('settle', tuple(r), '->', tuple(target['rect']))
                self.place(xid, target['rect'])
            return False
        GLib.timeout_add(SETTLE_MS, settle)

    def snap_later(self, xid, monitor, ws, target):
        """Apply a grid snap once marco has finished ending the move."""
        if self.pending_snap:
            GLib.source_remove(self.pending_snap)

        def apply():
            self.pending_snap = 0
            self._safe(self.apply_target, xid, monitor, ws, target)
            return False
        self.pending_snap = GLib.timeout_add(SNAP_DELAY_MS, apply)

    # -- marco's edge tiling ---------------------------------------------------

    def turn_off_marco_tiling(self):
        """Turn off marco's own edge tiling so it doesn't fight the grid. A
        marker file remembers, across logins, that we turned it off."""
        src = Gio.SettingsSchemaSource.get_default()
        if not src or not src.lookup(MARCO_SCHEMA, True):
            return
        self.tiling = Gio.Settings.new(MARCO_SCHEMA)
        turned_off = False
        if self.tiling.get_boolean(TILING_KEY):
            self.tiling.set_boolean(TILING_KEY, False)
            Gio.Settings.sync()
            turned_off = True
            try:
                os.makedirs(CONFIG_DIR, exist_ok=True)
                with open(TILING_MARKER, 'w') as f:
                    f.write('1')
            except OSError as e:
                log(f'could not write {TILING_MARKER}: {e}')
        self.turned_off_tiling = turned_off or os.path.exists(TILING_MARKER)

    def restore_marco_tiling(self):
        if self.tiling and self.turned_off_tiling:
            self.tiling.set_boolean(TILING_KEY, True)
            Gio.Settings.sync()
            try:
                os.remove(TILING_MARKER)
            except OSError:
                pass
        self.turned_off_tiling = False

    def stop(self):
        if self.session:
            self._safe(self.session.finish, False)
        if self.watch:
            self._safe(self.watch.destroy)
        self.restore_marco_tiling()


# ---------------------------------------------------------------------------
# One press of a drag button on a window: becomes a move or a resize.

class Watch:
    def __init__(self, app, button, near, px, py, mask):
        self.app = app
        self.button = button
        self.near = near        # {xid: frame} of windows it may drag
        self.alt = bool(mask & X.Mod1Mask)
        self.maximized = {xid for xid in near
                          if (w := app.wnck(xid)) and (w.is_maximized() or w.is_maximized_horizontally()
                                                       or w.is_maximized_vertically())}
        self.xid = None         # the one that moves, once one does
        self.start = None
        self.sx, self.sy = px, py
        self.kind = None        # 'move' or 'resize' once we can tell
        self.moved = False
        self.target = None      # grid target under the pointer (moves)
        self.monitor = None
        self.ws = app.ws_index()
        self.base = {}          # monitor -> grid overlay
        self.preview = None
        self.zone = None
        self.zones_on = False
        self.timer = GLib.timeout_add(POLL_MS, self._tick_safe)

    def _tick_safe(self):
        if not self.timer:
            return False
        try:
            self.tick()
        except Exception:  # never leave overlays up
            log('error during a drag:\n' + traceback.format_exc())
            self.destroy()
            if self.app.watch is self:
                self.app.watch = None
            return False
        self.app.pump()
        return bool(self.timer)

    def tick(self):
        app = self.app
        px, py, mask = app.pointer()
        if not mask & (X.Button1Mask << (self.button - 1)):
            if app.watch is self:
                app.watch = None
            self.finish()
            return
        ctrl = bool(mask & X.ControlMask)
        shift = bool(mask & X.ShiftMask)
        if self.kind is None:
            for xid, start in self.near.items():
                r = app.frame(xid)
                if not r or r == start:
                    continue
                if g.is_resize(start, r) and self._resize_grip(xid, start):
                    self.xid, self.start = xid, start
                    self.kind = 'resize'
                    self._begin_resize(r, ctrl)
                    return
                if (r.x, r.y) == (start.x, start.y):
                    continue   # the app resized itself
                self.xid, self.start = xid, start
                self.kind = 'move'
                w = app.wnck(xid)
                self.can_snap = bool(w and app.can_resize(w))
                debug('move drag', hex(xid))
                break
            else:
                return
        if self.kind == 'resize':
            # An off-grid resize marco is running: take it over when Ctrl
            # goes down, so the edge can snap to the grid lines.
            if ctrl:
                self._take_over(None)
            return
        self._tick_move(px, py, ctrl, shift)

    # -- Moves ---------------------------------------------------------------

    def _tick_move(self, px, py, ctrl, shift):
        app = self.app
        if not self.moved and ((px - self.sx) ** 2 + (py - self.sy) ** 2) ** 0.5 >= g.scaled(g.DRAG_THRESHOLD):
            self.moved = True
        zones_on = ctrl and not shift
        if zones_on != self.zones_on:
            self.zones_on = zones_on
            self._show_zones(zones_on)
        target = None
        monitor = None
        if self.moved and zones_on and self.can_snap:
            monitor = g.monitor_at(px, py, app.monitors())
            target = g.grid_target(app.grid_for(monitor, self.ws), px, py)
        old = self.target
        if (old and target and old['rect'] == target['rect'] and old['zone'] == target['zone']) \
                or (not old and not target):
            return
        self.target, self.monitor = target, monitor
        self._show_target()

    def _show_zones(self, on):
        app = self.app
        if not on:
            for ov in self.base.values():
                ov.hide()
            if self.zone:
                self.zone.hide()
            return
        frame = app.frame_xid(self.xid)
        for i, m in enumerate(app.monitors()):
            grid = app.grid_for(i, self.ws)
            ov = self.base.get(i)
            if not ov:
                ov = self.base[i] = overlay.Overlay(None)
            ov._draw = lambda cr, r, gr=grid: overlay.draw_grid(cr, r, gr)
            ov.show(m)
            self._below(ov, frame)
        if self.preview and self.preview.win.get_visible():
            self._below(self.preview, frame)

    def _below(self, ov, frame):
        """Stack an overlay just under the dragged window, so the window
        itself isn't tinted."""
        Gdk.Display.get_default().flush()
        xid = ov.xid()
        if not xid:
            return
        try:
            self.app.xwin(xid).configure(sibling=frame, stack_mode=X.Below)
            self.app.x.flush()
        except Xlib.error.XError:
            pass

    def _show_target(self):
        t = self.target
        if not t:
            if self.preview:
                self.preview.hide()
            if self.zone:
                self.zone.hide()
            return
        if not self.preview:
            self.preview = overlay.Overlay(overlay.draw_preview)
        self.preview.show(t['rect'])
        self._below(self.preview, self.app.frame_xid(self.xid))
        if not self.zone:
            self.zone = overlay.Overlay(overlay.draw_current_zone)
        self.zone.show(t['zone'])

    # -- Resizes ---------------------------------------------------------------

    def _resize_grip(self, xid, start):
        """Could marco be resizing this window? Only if it wasn't maximized
        and the press was on its frame (outside the client area), or
        anywhere with Alt held (Alt+middle-drag)."""
        w = self.app.wnck(xid)
        if not w or w.is_maximized() or xid in self.maximized:
            return False
        if self.alt:
            return True
        net = (self.app.prop(xid, '_NET_FRAME_EXTENTS') or [0, 0, 0, 0])[:4]
        return not g.inside(g.client_rect(start, net), self.sx, self.sy)

    def _begin_resize(self, now, ctrl):
        app = self.app
        self.sides = g.drag_sides(self.start, now, self.sx, self.sy)
        debug('resize drag, sides', self.sides)
        mons = app.monitors()
        monitor = g.monitor_of(self.start, mons)
        info = app.tracked.get(self.xid)
        if not info:
            grid = app.grid_for(monitor, self.ws)
            app.adopt(monitor, self.ws, grid)   # uses its rect now: re-check below
            sp = g.adopt_spans(grid, self.start)
            if sp:
                app.track(self.xid, monitor, self.ws, sp)
            info = app.tracked.get(self.xid)
        if info and app.is_on_grid(self.xid, info, app.grid_for(info['monitor'], info['ws']), self.start):
            self._take_over(info)
            return
        if info:
            app.untrack(self.xid)   # resized some other way: off the grid
        if ctrl:
            self._take_over(None)

    def _take_over(self, info):
        app = self.app
        self.destroy()
        if app.watch is self:
            app.watch = None
        s = ResizeSession(app, self.xid, self.sides, self.start, self.sx, self.sy, self.button, info)
        if s.ok:
            app.session = s

    # -- End -------------------------------------------------------------------

    def finish(self):
        """The button went up: snap if the pointer was in a band. A grid
        window moved by hand leaves the grid."""
        app = self.app
        if self.kind == 'move' and self.timer:
            px, py, mask = app.pointer()
            self._tick_move(px, py, bool(mask & X.ControlMask), bool(mask & X.ShiftMask))
        target, monitor, moved = self.target, self.monitor, self.moved
        kind = self.kind
        self.destroy()
        if kind != 'move':
            return
        if target:
            debug('snap', target['res'], target['rect'])
            app.snap_later(self.xid, monitor, self.ws, target)
        elif moved:
            app.untrack(self.xid)

    def destroy(self):
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = 0
        for ov in self.base.values():
            ov.destroy()
        self.base = {}
        for ov in (self.preview, self.zone):
            if ov:
                ov.destroy()
        self.preview = self.zone = None


# ---------------------------------------------------------------------------
# An edge drag we run ourselves.

class ResizeSession:
    """One edge (or corner) drag, taken over from marco so every grid window
    can be placed exactly. The math is grid.EdgeDrag; this holds the grabs,
    places the windows and draws the dotted lines."""

    def __init__(self, app, xid, sides, start, sx, sy, button, info):
        self.app = app
        self.xid = xid
        self.button = button
        self.ok = False
        self.done = False
        self.pending = 0
        self.timer = 0
        self.dots = None
        self.cursor = None
        mons = app.monitors()
        self.monitor = info['monitor'] if info else g.monitor_of(start, mons)
        self.ws = info['ws'] if info else app.ws_index()
        grid0 = app.grid_for(self.monitor, self.ws)
        known = {xid: start} if info else {}
        members = app.members(self.monitor, self.ws, grid0, known)
        spans0 = {w: g.copy_spans(app.tracked[w]) for w in members}
        if not info:
            spans0.pop(xid, None)
        self.drag = g.EdgeDrag(grid0, spans0, xid, sides, start, sx, sy)
        self.applied = {w: g.grid_rect(grid0, sp) for w, sp in spans0.items()}
        self.applied[xid] = None   # marco may have moved it: always place

        if not self._grab():
            log('could not take over the resize')
            return
        self.ok = True
        debug('took over resize', sides, 'grid window' if info else 'off-grid window')
        self.dots = overlay.DottedGrid(grid0)
        self.timer = GLib.timeout_add(POLL_MS * 2, self._watchdog)
        self._safe_update()

    def _grab(self):
        """End marco's resize and grab the pointer and keyboard ourselves.
        marco puts the window back to where the drag started when it is
        cancelled with Escape, which is where our drag starts too."""
        app = self.app
        root = app.root
        glyph = CURSORS.get(tuple(self.drag.sides), 52)
        try:
            font = app.x.open_font('cursor')
            self.cursor = font.create_glyph_cursor(font, glyph, glyph + 1, (0, 0, 0), (0xffff,) * 3)
        except Xlib.error.XError:
            self.cursor = X.NONE
        mask = X.ButtonReleaseMask | X.PointerMotionMask | X.ButtonPressMask
        sent_escape = False
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            r = root.grab_pointer(False, mask, X.GrabModeAsync, X.GrabModeAsync, X.NONE,
                                  self.cursor, X.CurrentTime)
            if r == X.GrabSuccess:
                break
            if r == X.AlreadyGrabbed and not sent_escape:
                # marco holds the pointer for its resize: cancel it.
                esc = app.x.keysym_to_keycode(XK.XK_Escape)
                xtest.fake_input(app.x, X.KeyPress, esc)
                xtest.fake_input(app.x, X.KeyRelease, esc)
                app.x.sync()
                sent_escape = True
            time.sleep(0.005)
        else:
            return False
        while time.monotonic() < deadline:
            if root.grab_keyboard(False, X.GrabModeAsync, X.GrabModeAsync, X.CurrentTime) == X.GrabSuccess:
                return True
            time.sleep(0.005)
        app.x.ungrab_pointer(X.CurrentTime)
        app.x.flush()
        return False

    def _safe_update(self, pointer=None):
        """An error mid-drag must never leave the grabs (and so all input)
        stuck: cancel the drag instead."""
        try:
            self._update(pointer)
            return True
        except Exception:
            log('error during an edge drag:\n' + traceback.format_exc())
            self.finish(False)
            return False

    def _update(self, pointer=None):
        if self.done:
            return
        px, py, mask = pointer or self.app.pointer()
        res = self.drag.update(px, py, bool(mask & X.ControlMask), bool(mask & X.ShiftMask))
        for w, r in res['rects'].items():
            self._place(w, r)
        self.dots.update(res['grid'], res['dots'])

    def _place(self, xid, r):
        if self.applied.get(xid) == r:
            return
        self.app.place(xid, r)
        self.applied[xid] = r

    def _schedule(self):
        """Pointer events can come far faster than windows redraw; update at
        most once a frame."""
        if self.pending or self.done:
            return

        def run():
            self.pending = 0
            self._safe_update()
            return False
        self.pending = GLib.timeout_add(FRAME_MS, run, priority=GLib.PRIORITY_HIGH)

    def _watchdog(self):
        """Safety net: finish if the button went up without an event."""
        if self.done:
            return False
        try:
            _, _, mask = self.app.pointer()
        except Exception:
            mask = 0
        if not mask & (X.Button1Mask << (self.button - 1)):
            self.timer = 0
            self.finish(True)
            return False
        return True

    def on_event(self, ev):
        if self.done:
            return
        if ev.type == X.MotionNotify:
            self._schedule()
        elif ev.type == X.ButtonRelease and ev.detail == self.button:
            # Use the pointer and keys as they were at the release: Ctrl may
            # already be up by now.
            self.finish(True, (ev.root_x, ev.root_y, ev.state))
        elif ev.type == X.KeyPress:
            if self.app.x.keycode_to_keysym(ev.detail, 0) == XK.XK_Escape:
                self.finish(False)
            else:
                self._schedule()
        elif ev.type == X.KeyRelease:
            self._schedule()

    def window_closed(self, xid):
        """A window closing mid-drag leaves the drag; closing the one being
        dragged cancels it."""
        if xid == self.xid:
            self.finish(False)
            return
        self.drag.drop(xid)
        self.applied.pop(xid, None)

    def finish(self, commit, pointer=None):
        """commit: False (Escape) puts everything back as it was. pointer:
        where the pointer and keys were when the button went up."""
        if self.done:
            return
        if self.pending:
            GLib.source_remove(self.pending)
        self.pending = 0
        if commit and pointer:
            try:
                self._update(pointer)
            except Exception:
                log('error ending an edge drag:\n' + traceback.format_exc())
                commit = False
        self.done = True
        self._teardown()
        app = self.app
        if app.session is self:
            app.session = None
        drag = self.drag
        res = drag.result
        if not commit or not res:
            for w, r in drag.cancel_rects().items():
                self._place(w, r)
            return
        mode = res['mode']
        if mode == 'free':
            # An off-grid window joins the grid once all four of its edges
            # sit on grid lines or screen edges.
            sp = g.spans_of(drag.grid0, res['rects'][self.xid])
            if sp:
                self._place(self.xid, g.grid_rect(drag.grid0, sp))
                app.track(self.xid, self.monitor, self.ws, sp)
        elif mode == 'line':
            for w, sp in res['spans'].items():
                self._place(w, g.grid_rect(res['grid'], sp))
            app.save_grid(self.monitor, self.ws, res['grid'])
            for w, sp in res['spans'].items():
                app.track(w, self.monitor, self.ws, sp)
        elif mode == 'snap':
            app.track(self.xid, self.monitor, self.ws, res['spans'][self.xid])
        else:
            app.untrack(self.xid)   # resized by hand: off the grid now
        debug('edge drag done:', mode)

    def _teardown(self):
        """Let go of the grabs and everything else the drag holds. Each step
        is separate so one failing can't keep the grab."""
        app = self.app
        steps = [
            lambda: self.timer and GLib.source_remove(self.timer),
            lambda: app.x.ungrab_pointer(X.CurrentTime),
            lambda: app.x.ungrab_keyboard(X.CurrentTime),
            lambda: app.x.flush(),
            lambda: self.dots and self.dots.destroy(),
            lambda: self.cursor and self.cursor.free(),
        ]
        self.timer = 0
        for step in steps:
            try:
                step()
            except Exception as e:
                log(f'ending edge drag: {e}')
        self.dots = None
        self.cursor = None


# ---------------------------------------------------------------------------

def lock_path():
    run = os.environ.get('XDG_RUNTIME_DIR') or GLib.get_user_cache_dir()
    disp = os.environ.get('DISPLAY', ':0').replace('/', '_')
    return os.path.join(run, f'screen-snapper{disp}.lock')


def single_instance():
    """Hold a lock (with our pid in it) so a second copy exits instead of
    fighting the first."""
    f = open(lock_path(), 'a+')
    try:
        fcntl.lockf(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    f.seek(0)
    f.truncate()
    f.write(f'{os.getpid()}\n')
    f.flush()
    return f


def stop_running():
    """--stop: ask a running copy on this display to quit (it turns marco's
    tiling back on as it goes) and wait for it."""
    path = lock_path()
    try:
        with open(path) as f:
            pid = int(f.read().split()[0])
    except (OSError, ValueError, IndexError):
        return 0
    lock = single_instance()
    if lock:            # nothing holds the lock: not running
        lock.close()
        return 0
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return 0
    for _ in range(60):
        time.sleep(0.05)
        lock = single_instance()
        if lock:
            lock.close()
            log('stopped the running copy')
            return 0
    log(f'process {pid} did not stop')
    return 1


def main(argv):
    global VERBOSE
    if '-h' in argv or '--help' in argv:
        print(__doc__.strip())
        print('\nUsage: screen-snapper [--verbose | --stop]')
        return 0
    if '--stop' in argv:
        return stop_running()
    VERBOSE = '--verbose' in argv or '-v' in argv
    lock = single_instance()
    if not lock:
        log('already running')
        return 0
    Gtk.init([])
    app = Snapper()
    app.turn_off_marco_tiling()
    loop = GLib.MainLoop()

    def quit_(*_):
        loop.quit()
        return False
    app.on_lost = quit_
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, quit_)
    log('running' + (' (verbose)' if VERBOSE else ''))
    try:
        loop.run()
    finally:
        app.stop()
        log('stopped')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
