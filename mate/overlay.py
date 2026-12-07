"""See-through, click-through overlay windows for Screen Snapper on MATE.

Each overlay is an override-redirect RGBA GTK window with an empty input
shape, so the pointer goes straight through it to marco and the windows
below. It needs marco's compositor (org.mate.Marco.general
compositing-manager) for the see-through parts. Colors match the
extension's stylesheet.css.
"""
import gi

gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkX11', '3.0')
gi.require_foreign('cairo')
import cairo  # noqa: E402
from gi.repository import Gdk, GdkX11, Gtk  # noqa: E402,F401

import grid as g  # noqa: E402

# From ../screen-snapper@spuddermax/stylesheet.css, as (r, g, b, a) 0..1.


def rgba(r, gr, b, a):
    return (r / 255, gr / 255, b / 255, a)


PREVIEW_BORDER = rgba(232, 116, 28, 1)
PREVIEW_FILL = rgba(232, 116, 28, 0.22)
ZONE_FILL = {
    'touch': rgba(61, 123, 224, 0.30),
    'corner': rgba(138, 92, 214, 0.55),
    'edge': rgba(18, 153, 138, 0.45),
    'strip': rgba(107, 143, 26, 0.55),
    'max': rgba(208, 69, 122, 0.60),
}
GRIDLINE = rgba(255, 255, 255, 0.75)
CURRENT_ZONE = rgba(255, 255, 255, 1)
WORKAREA = rgba(120, 170, 255, 0.9)
DOT_WIDTH = 4


class Overlay:
    """One overlay window at a screen rect. draw(cr, rect) paints it in
    window coordinates."""

    def __init__(self, draw):
        self._draw = draw
        self.rect = None
        w = Gtk.Window(type=Gtk.WindowType.POPUP)
        w.set_app_paintable(True)
        w.set_accept_focus(False)
        w.set_decorated(False)
        w.set_type_hint(Gdk.WindowTypeHint.DND)   # no compositor shadow
        visual = w.get_screen().get_rgba_visual()
        if visual:
            w.set_visual(visual)
        w.connect('draw', self._on_draw)
        w.connect('realize', self._on_realize)
        self.win = w

    def _on_realize(self, w):
        # Empty input shape: clicks and drags pass straight through.
        w.get_window().input_shape_combine_region(cairo.Region(), 0, 0)

    def _on_draw(self, w, cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        if self.rect:
            self._draw(cr, self.rect)
        return True

    def show(self, rect):
        """Show at a screen rect (and repaint)."""
        rect = g.Rect(int(rect[0]), int(rect[1]), max(int(rect[2]), 1), max(int(rect[3]), 1))
        resized = not self.rect or (rect.width, rect.height) != (self.rect.width, self.rect.height)
        self.rect = rect
        self.win.move(rect.x, rect.y)
        if resized:
            self.win.resize(rect.width, rect.height)
        if not self.win.get_visible():
            self.win.show()
        self.win.queue_draw()

    def redraw(self):
        self.win.queue_draw()

    def hide(self):
        if self.win.get_visible():
            self.win.hide()

    def xid(self):
        gw = self.win.get_window()
        return gw.get_xid() if gw else None

    def destroy(self):
        self.win.destroy()


def _fill(cr, r, color, x0=0, y0=0):
    cr.set_source_rgba(*color)
    cr.rectangle(r.x - x0, r.y - y0, r.width, r.height)
    cr.fill()


def _border(cr, x, y, w, h, color, width, radius=0):
    """A border drawn inside the rect, as CSS draws it."""
    cr.set_source_rgba(*color)
    cr.set_line_width(width)
    i = width / 2
    _rounded(cr, x + i, y + i, w - width, h - width, max(radius - i, 0))
    cr.stroke()


def _rounded(cr, x, y, w, h, r):
    if r <= 0:
        cr.rectangle(x, y, w, h)
        return
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -1.5708, 0)
    cr.arc(x + w - r, y + h - r, r, 0, 1.5708)
    cr.arc(x + r, y + h - r, r, 1.5708, 3.1416)
    cr.arc(x + r, y + r, r, 3.1416, 4.7124)
    cr.close_path()


def draw_grid(cr, rect, grid):
    """A monitor's drop bands colored by rule, its grid lines and the work
    area outline. rect: the overlay's screen rect."""
    for rule, z in g.zones(grid):
        _fill(cr, z, ZONE_FILL[rule], rect.x, rect.y)
    W = grid['W']
    for axis, idx, vertical, at in g.grid_lines(grid):
        if vertical:
            line = g.Rect(at - 1, W.y, 2, W.height)
        else:
            line = g.Rect(W.x, at - 1, W.width, 2)
        _fill(cr, line, GRIDLINE, rect.x, rect.y)
    _border(cr, W.x - rect.x, W.y - rect.y, W.width, W.height, WORKAREA, 2)


def draw_preview(cr, rect):
    _border(cr, 0, 0, rect.width, rect.height, PREVIEW_BORDER, 3, 4)
    cr.set_source_rgba(*PREVIEW_FILL)
    _rounded(cr, 3, 3, rect.width - 6, rect.height - 6, 1)
    cr.fill()


def draw_current_zone(cr, rect):
    _border(cr, 0, 0, rect.width, rect.height, CURRENT_ZONE, 3)


def draw_dots(cr, rect):
    """A dashed grid line: dark under white, across the long side."""
    vertical = rect.height > rect.width
    length = rect.height if vertical else rect.width
    w = min(rect.width, rect.height)
    mid = w / 2
    for color, lw in (((0, 0, 0, 0.55), w), ((1, 1, 1, 0.95), w / 2)):
        cr.set_source_rgba(*color)
        cr.set_line_width(lw)
        cr.set_dash([8 * g.SCALE, 6 * g.SCALE], 0)
        if vertical:
            cr.move_to(mid, 0)
            cr.line_to(mid, length)
        else:
            cr.move_to(0, mid)
            cr.line_to(length, mid)
        cr.stroke()


class DottedGrid:
    """Dotted grid lines shown while Ctrl is held during an edge drag. Each
    line is its own thin window, so following the pointer only moves it."""

    def __init__(self, grid):
        self.W = grid['W']
        self.lines = []
        for axis, idx, vertical, at in g.grid_lines(grid):
            self.lines.append((axis, idx, vertical, Overlay(lambda cr, r: draw_dots(cr, r))))

    def update(self, grid, visible):
        w = g.scaled(DOT_WIDTH)
        for axis, idx, vertical, ov in self.lines:
            if not visible:
                ov.hide()
                continue
            v = grid[axis][idx]
            if vertical:
                ov.show(g.Rect(round(self.W.x + v - w / 2), self.W.y, w, self.W.height))
            else:
                ov.show(g.Rect(self.W.x, round(self.W.y + v - w / 2), self.W.width, w))

    def destroy(self):
        for *_, ov in self.lines:
            ov.destroy()
        self.lines = []
