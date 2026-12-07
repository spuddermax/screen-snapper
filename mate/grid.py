"""Screen Snapper grid logic, with no X or GTK imports.

A straight port of the grid code in ../screen-snapper@spuddermax/extension.js
(regions, classify, resolve, gridRect, spansOf, moveLine, outerLine, ...)
plus the edge-drag math of its ResizeSession, as the pure EdgeDrag class.
The daemon (screen_snapper.py) is a thin X11/GTK layer around this.

Terms:
  W      a monitor's work area (inside the panels), a Rect.
  axis   'long' (4 cells) or 'short' (2 cells): in landscape long is x.
  grid   {'W': Rect, 'long': [3 offsets], 'short': [1 offset]}: interior
         line positions as offsets from the work area's start.
  spans  {'l': [first, last], 's': [first, last]}: the cells a window
         covers on each axis, numbered from 1. Cell c lies between lines
         c-1 and c; line 0 and line n are the screen edges.
"""
import math
from collections import namedtuple

# Depth (px) of each drop band on either side of a grid line, and inward
# from each screen edge.
BAND = 50
# Grid cells never get narrower than this (px) when moving lines.
MIN_CELL = 200
# How far (px) the pointer must move before a press counts as a drag.
DRAG_THRESHOLD = 8
# How far a grid window may be from its grid rect and still count as on the
# grid. Some apps (terminals) size in whole character cells.
POS_TOLERANCE = 6
SIZE_TOLERANCE = 40

DEFAULT_FRACTIONS = {'long': [0.25, 0.5, 0.75], 'short': [0.5]}

# UI scale for HiDPI; the daemon sets it from MATE's window-scaling-factor.
SCALE = 1


class Rect(namedtuple('Rect', 'x y width height')):
    __slots__ = ()

    @property
    def right(self):
        return self.x + self.width

    @property
    def bottom(self):
        return self.y + self.height


def jround(v):
    """JavaScript's Math.round (halves go up), so results match the extension."""
    return math.floor(v + 0.5)


def scaled(v):
    return jround(v * SCALE)


# ---------------------------------------------------------------------------
# Grids

def lens(W):
    """Lengths of a work area along the long and short axes."""
    return (W.width, W.height) if W.width >= W.height else (W.height, W.width)


def is_landscape(W):
    return W.width >= W.height


def grid_key(monitor, mon_width, mon_height, ws_index):
    """Key of a saved grid in grids.json (same as the extension's)."""
    return f'{monitor}:{mon_width}x{mon_height}/{ws_index}'


def grid_from(W, fractions=None):
    """A grid on work area W from saved fractions (or the even eighths)."""
    W = Rect(*W)
    L, S = lens(W)
    f = fractions or DEFAULT_FRACTIONS
    return {
        'W': W,
        'long': [jround(x * L) for x in f['long']],
        'short': [jround(x * S) for x in f['short']],
    }


def copy_grid(grid):
    return {'W': grid['W'], 'long': list(grid['long']), 'short': list(grid['short'])}


def copy_spans(sp):
    return {'l': list(sp['l']), 's': list(sp['s'])}


def even_lines(W, axis):
    L, S = lens(W)
    length = L if axis == 'long' else S
    return [jround(x * length) for x in DEFAULT_FRACTIONS[axis]]


def fractions_of(grid):
    """What to save for a grid: its fractions, or None if it is even."""
    W = grid['W']
    L, S = lens(W)
    even = all(abs(v - e) <= 1
               for axis in ('long', 'short')
               for v, e in zip(grid[axis], even_lines(W, axis)))
    if even:
        return None
    return {'long': [v / L for v in grid['long']], 'short': [v / S for v in grid['short']]}


def positions(grid, axis):
    """Line positions along an axis, including both screen edges."""
    L, S = lens(grid['W'])
    if axis == 'long':
        return [0, *grid['long'], L]
    return [0, *grid['short'], S]


# ---------------------------------------------------------------------------
# Snapping into the grid

def regions(p):
    """Bands and cells along one axis, given its line positions p."""
    band = scaled(BAND)
    n = len(p) - 1
    out = [{'kind': 'edge', 'i': 0, 'a': 0, 'b': band}]
    for k in range(1, n + 1):
        out.append({'kind': 'cell', 'i': k, 'a': p[k - 1] + band, 'b': p[k] - band})
        if k < n:
            out.append({'kind': 'line', 'i': k, 'a': p[k] - band, 'b': p[k] + band})
    out.append({'kind': 'edge', 'i': n, 'a': p[n] - band, 'b': p[n]})
    return out


def classify(pos, p):
    regs = regions(p)
    pos = min(max(pos, 0), p[-1] - 1)
    for r in regs:
        if r['a'] <= pos < r['b']:
            return r
    return regs[-1]


def core_span(c, n):
    """Cells touching a position: a cell itself, the two cells either side
    of a line, or the cell next to an edge."""
    if c['kind'] == 'cell':
        return [c['i'], c['i']]
    if c['kind'] == 'line':
        return [c['i'], c['i'] + 1]
    return [1, 1] if c['i'] == 0 else [n, n]


def resolve(L, S):
    """L: region on the long axis, S: on the short axis. The spans the
    window covers plus the rule that picked them, or None for no snap."""
    Le = L['kind'] == 'edge'
    Se = S['kind'] == 'edge'
    if L['kind'] == 'cell' and S['kind'] == 'cell':
        return None   # open middle of a cell
    if Le and Se:     # corner: quarter of the screen
        return {'l': [1, 2] if L['i'] == 0 else [3, 4],
                's': [1, 1] if S['i'] == 0 else [2, 2], 'rule': 'corner'}
    if Le:            # long-side edge: 3/4 against that edge
        return {'l': [1, 3] if L['i'] == 0 else [2, 4], 's': core_span(S, 2), 'rule': 'edge'}
    if Se and L['kind'] == 'line':
        if L['i'] == 2:   # short-side edge, center line: maximize
            return {'l': [1, 4], 's': [1, 2], 'rule': 'max'}
        # short-side edge, quarter line: full-length strip along that edge
        return {'l': [1, 4], 's': [1, 1] if S['i'] == 0 else [2, 2], 'rule': 'strip'}
    return {'l': core_span(L, 4), 's': core_span(S, 2), 'rule': 'touch'}


def axis_rect(W, la, lb, sa, sb):
    """Screen rect from offsets along the long and short axes."""
    if is_landscape(W):
        return Rect(W.x + la, W.y + sa, lb - la, sb - sa)
    return Rect(W.x + sa, W.y + la, sb - sa, lb - la)


def grid_rect(grid, spans):
    """Window frame rect for spans on a grid."""
    pl = positions(grid, 'long')
    ps = positions(grid, 'short')
    return axis_rect(grid['W'], pl[spans['l'][0] - 1], pl[spans['l'][1]],
                     ps[spans['s'][0] - 1], ps[spans['s'][1]])


def grid_target(grid, px, py):
    """What dropping with the pointer at (px, py) on this grid would do:
    {'res', 'rect', 'zone'}, or None."""
    W = grid['W']
    if is_landscape(W):
        lpos, spos = px - W.x, py - W.y
    else:
        lpos, spos = py - W.y, px - W.x
    L = classify(lpos, positions(grid, 'long'))
    S = classify(spos, positions(grid, 'short'))
    res = resolve(L, S)
    if not res:
        return None
    return {'res': res, 'rect': grid_rect(grid, res),
            'zone': axis_rect(W, L['a'], L['b'], S['a'], S['b'])}


def zones(grid):
    """Every drop band of a grid: [(rule, rect)]."""
    W = grid['W']
    out = []
    for L in regions(positions(grid, 'long')):
        for S in regions(positions(grid, 'short')):
            res = resolve(L, S)
            if res:
                out.append((res['rule'], axis_rect(W, L['a'], L['b'], S['a'], S['b'])))
    return out


def grid_lines(grid):
    """Interior grid lines: [(axis, idx, vertical, position on screen)]."""
    W = grid['W']
    land = is_landscape(W)
    out = []
    for axis in ('long', 'short'):
        for idx, v in enumerate(grid[axis]):
            vertical = (axis == 'long') == land
            out.append((axis, idx, vertical, (W.x if vertical else W.y) + v))
    return out


# ---------------------------------------------------------------------------
# Grid windows

def is_on_rect(r, want):
    """Is frame rect r close enough to want to count as on the grid?"""
    return (abs(r.x - want.x) <= scaled(POS_TOLERANCE) and
            abs(r.y - want.y) <= scaled(POS_TOLERANCE) and
            abs(r.width - want.width) <= scaled(SIZE_TOLERANCE) and
            abs(r.height - want.height) <= scaled(SIZE_TOLERANCE))


def all_spans():
    """Every span pair a window can cover (maximized left out)."""
    out = []
    for a in range(1, 5):
        for b in range(a, 5):
            for s in ([1, 1], [2, 2], [1, 2]):
                if not (a == 1 and b == 4 and s == [1, 2]):
                    out.append({'l': [a, b], 's': list(s)})
    return out


def adopt_spans(grid, rect):
    """The spans a rect sits exactly on (within tolerance), or None. Used to
    recognize grid windows again after a restart."""
    rect = Rect(*rect)
    for sp in all_spans():
        if is_on_rect(rect, grid_rect(grid, sp)):
            return sp
    return None


def spans_of(grid, rect):
    """The cells a rect covers, if every edge of it is on a grid line or
    screen edge: {'l', 's'}, or None. A rect covering the whole work area is
    left out, as that is a maximized window rather than a grid one."""
    W = grid['W']
    x0 = rect.x - W.x
    x1 = x0 + rect.width
    y0 = rect.y - W.y
    y1 = y0 + rect.height
    l0, l1, s0, s1 = (x0, x1, y0, y1) if is_landscape(W) else (y0, y1, x0, x1)
    # Window sizes can be rounded to the app's size steps (a terminal's
    # character cells), so either edge may be a little off the line.
    tol = scaled(SIZE_TOLERANCE) / 2

    def at(p, v):
        for i, x in enumerate(p):
            if abs(x - v) <= tol:
                return i
        return -1

    pl, ps = positions(grid, 'long'), positions(grid, 'short')
    a, b, c, d = at(pl, l0), at(pl, l1), at(ps, s0), at(ps, s1)
    if a < 0 or b <= a or c < 0 or d <= c:
        return None
    if a == 0 and b == 4 and c == 0 and d == 2:
        return None
    return {'l': [a + 1, b], 's': [c + 1, d]}


# ---------------------------------------------------------------------------
# Moving grid lines

def side_line(W, spans, side):
    """Which line a window side sits on: {'axis', 'idx'} (idx into
    grid[axis]), or 'outer' for a side on the screen edge."""
    if is_landscape(W):
        m = {'left': ('long', 0), 'right': ('long', 1), 'top': ('short', 0), 'bottom': ('short', 1)}
    else:
        m = {'top': ('long', 0), 'bottom': ('long', 1), 'left': ('short', 0), 'right': ('short', 1)}
    axis, end = m[side]
    span = spans['l'] if axis == 'long' else spans['s']
    n = 4 if axis == 'long' else 2
    if end == 0:
        return {'axis': axis, 'idx': span[0] - 2} if span[0] > 1 else 'outer'
    return {'axis': axis, 'idx': span[1] - 1} if span[1] < n else 'outer'


def set_line(grid, axis, idx, t, shift):
    """Put line idx at t, within MIN_CELL of its neighbours. With Ctrl+Shift
    it snaps to the nearest even position in reach."""
    p = positions(grid, axis)
    lo = p[idx] + scaled(MIN_CELL)
    hi = p[idx + 2] - scaled(MIN_CELL)
    if shift:
        even = [x for x in even_lines(grid['W'], axis) if lo <= x <= hi]
        if even:
            best = even[0]
            for b in even[1:]:
                if abs(b - t) < abs(best - t):
                    best = b
            t = best
    grid[axis][idx] = jround(min(max(t, lo), hi))


def can_handoff(spans_list, key, a, j):
    """Would handing a drag from line a to line j keep every window? (A
    window covering only the cell between them would vanish.)"""
    for sp in spans_list:
        c0, c1 = sp[key]
        if j < a:
            if c0 == a and c1 == a:
                return False
        elif c0 == a + 1 and c1 == a + 1:
            return False
    return True


def handoff(spans_list, key, a, j):
    for sp in spans_list:
        span = sp[key]
        if span[1] == a:
            span[1] = j          # right or bottom edge on line a
        if span[0] == a + 1:
            span[0] = j + 1      # left or top edge on line a


def move_line(grid, spans_list, axis, idx, t, shift):
    """Move line idx on an axis to t. Where it would hit its MIN_CELL limit
    next to another line, the drag hands off to that line instead of
    stopping: every window edge on the line being dragged moves onto the
    next line, which takes over at exactly t, and the dragged line goes back
    to its starting place (inside a window now), pushed ahead of t if it is
    in the way. The edge you see never jumps. It doesn't hand off if that
    would squeeze a window to nothing; then the limit holds. Changes grid
    and spans_list in place and returns the line that ended up moving."""
    key = 'l' if axis == 'long' else 's'
    n = 4 if axis == 'long' else 2
    min_cell = scaled(MIN_CELL)

    def pos(i):
        return positions(grid, axis)[i]

    a = idx + 1   # line number; 0 and n are the screen edges
    # The direction is fixed for the whole update: handing off always moves
    # away from the starting line, so this can't bounce back and forth.
    d = t - pos(a)
    direction = (d > 0) - (d < 0)
    step = 0
    while direction and step < n:
        step += 1
        j = a + direction
        if j < 1 or j > n - 1:
            break
        reached = t <= pos(j) + min_cell if direction < 0 else t >= pos(j) - min_cell
        if not reached or not can_handoff(spans_list, key, a, j):
            break
        handoff(spans_list, key, a, j)
        # No window edge is on line a any more. Keep it at least a cell away
        # from t so line j can follow the pointer, within its own limit on
        # the far side.
        far = pos(a - direction)
        if direction < 0:
            grid[axis][a - 1] = min(max(pos(a), t + min_cell), far - min_cell)
        else:
            grid[axis][a - 1] = max(min(pos(a), t - min_cell), far + min_cell)
        a = j
    set_line(grid, axis, a - 1, t, shift)
    return {'axis': axis, 'idx': a - 1}


def outer_line(W, mine, side):
    """Ctrl+drag on a window side that lies on the screen edge: the next grid
    line in from that edge, if it lies inside the window, as {'axis', 'key',
    'start', 'j'} (j is the line number, 1..n-1). None if there is no such
    line (then the drag is blocked)."""
    if is_landscape(W):
        m = {'left': ('long', True), 'right': ('long', False),
             'top': ('short', True), 'bottom': ('short', False)}
    else:
        m = {'top': ('long', True), 'bottom': ('long', False),
             'left': ('short', True), 'right': ('short', False)}
    axis, start = m[side]
    key = 'l' if axis == 'long' else 's'
    n = 4 if axis == 'long' else 2
    span = mine[key]
    if span[0] == span[1]:
        return None   # one cell wide: no line inside the window
    return {'axis': axis, 'key': key, 'start': start, 'j': 1 if start else n - 1}


# ---------------------------------------------------------------------------
# One edge (or corner) drag

# Window sides moved by each resize direction.
SIDES = {
    'e': ['right'], 'w': ['left'], 'n': ['top'], 's': ['bottom'],
    'ne': ['top', 'right'], 'nw': ['top', 'left'],
    'se': ['bottom', 'right'], 'sw': ['bottom', 'left'],
}


class EdgeDrag:
    """The math of one edge drag, as the extension's ResizeSession does it.

    Each update starts again from the layout at the start of the drag and
    applies the keys held right now; it returns where every window should
    be. The caller places the windows and draws the dotted grid.

      grid0    the grid at the start of the drag
      spans0   {key: spans} for every grid window on that monitor and
               workspace (the dragged one included if it is on the grid)
      win      the dragged window's key
      sides    the sides being dragged, e.g. ['right'] or ['top', 'left']
      start    the dragged window's frame Rect at the start
      sx, sy   the pointer at the start
    """

    def __init__(self, grid0, spans0, win, sides, start, sx, sy):
        self.grid0 = copy_grid(grid0)
        self.spans0 = {k: copy_spans(v) for k, v in spans0.items()}
        self.win = win
        self.sides = list(sides)
        self.start = Rect(*start)
        self.sx, self.sy = sx, sy
        self.off_grid = win not in self.spans0
        self.ctrl_mode = None   # what Ctrl does this drag: 'line' or 'snap'
        self.result = None

    def drop(self, key):
        """A window closed mid-drag: leave it out from now on."""
        self.spans0.pop(key, None)

    # The window's rect if each dragged side just followed the pointer.
    def plain_rect(self, px, py):
        s = self.start
        x, y, w, h = s
        for side in self.sides:
            delta = px - self.sx if side in ('left', 'right') else py - self.sy
            if side == 'left':
                right = x + w
                x = min(s.x + delta, right - 1)
                w = right - x
            elif side == 'right':
                w = max(s.width + delta, 1)
            elif side == 'top':
                bottom = y + h
                y = min(s.y + delta, bottom - 1)
                h = bottom - y
            else:
                h = max(s.height + delta, 1)
        return Rect(x, y, w, h)

    # Where a side sits along its axis, as an offset into the work area.
    def side_at(self, r, side):
        W = self.grid0['W']
        horiz = side in ('left', 'right')
        axis = 'long' if horiz == is_landscape(W) else 'short'
        start = side in ('left', 'top')
        edge = {'left': r.x, 'right': r.right, 'top': r.y, 'bottom': r.bottom}[side]
        return {'axis': axis, 'key': 'l' if axis == 'long' else 's', 'start': start,
                'at': edge - (W.x if horiz else W.y)}

    def _ctrl_mode(self, px, py):
        """When Ctrl goes down mid-drag: if every dragged side is still
        within BAND of the line (or screen edge) it started on, Ctrl moves
        lines; otherwise it snaps the sides to whatever line or edge they
        reach."""
        r = self.plain_rect(px, py)
        near = all(abs(self.side_at(r, s)['at'] - self.side_at(self.start, s)['at']) <= scaled(BAND)
                   for s in self.sides)
        return 'line' if near else 'snap'

    def update(self, px, py, ctrl, shift):
        """Returns {'mode', 'rects': {key: Rect}, 'grid', 'spans', 'dots'}.
        mode is 'free' (off-grid window), 'plain' (resized by hand),
        'snap' (back on the grid with new cells) or 'line' (lines moved).
        dots is True when the dotted grid lines should show."""
        if not ctrl:
            self.ctrl_mode = None
        elif not self.ctrl_mode:
            self.ctrl_mode = self._ctrl_mode(px, py)
        grid = copy_grid(self.grid0)
        spans = {k: copy_spans(v) for k, v in self.spans0.items()}
        if self.off_grid:
            self.result = self._update_off_grid(px, py, ctrl, grid)
            return self.result
        mine = spans[self.win]
        rects = {}

        if not ctrl or self.ctrl_mode == 'snap':
            # Others stay where they were; only this window changes.
            for k, sp in self.spans0.items():
                if k != self.win:
                    rects[k] = grid_rect(self.grid0, sp)
            plain = self.plain_rect(px, py)
            on_grid = False
            if ctrl:
                # Snap each side to the line or screen edge whose band it is
                # in. The window is back on the grid once every side has one.
                on_grid = True
                for side in self.sides:
                    s = self.side_at(plain, side)
                    p = positions(grid, s['axis'])
                    k = next((i for i, v in enumerate(p) if abs(v - s['at']) <= scaled(BAND)), -1)
                    span = mine[s['key']]
                    if k < 0 or (k + 1 > span[1] if s['start'] else k < span[0]):
                        on_grid = False   # no line here, or inside out
                        break
                    span[0 if s['start'] else 1] = k + 1 if s['start'] else k
            rects[self.win] = grid_rect(grid, mine) if on_grid else plain
            self.result = {'mode': 'snap' if on_grid else 'plain', 'rects': rects,
                           'grid': grid, 'spans': spans, 'dots': ctrl}
            return self.result

        # Ctrl moves lines. A side that came off the screen edge but isn't
        # yet far enough in to take over a grid line: (side, offset).
        loose = []
        for side in self.sides:
            delta = px - self.sx if side in ('left', 'right') else py - self.sy
            line = side_line(grid['W'], mine, side)
            if line == 'outer':
                # The side is on the screen edge. It can only move inward
                # onto a grid line inside the window; otherwise Ctrl+drag on
                # an outer edge does nothing.
                o = outer_line(grid['W'], mine, side)
                if not o:
                    continue
                length = positions(grid, o['axis'])[-1]
                at = (0 if o['start'] else length) + delta
                inward = at if o['start'] else length - at
                if inward < scaled(MIN_CELL):
                    # Too close to the screen edge for a grid line: the side
                    # follows the pointer, and goes back if released here.
                    loose.append((side, min(max(at, 0), length)))
                    continue
                mine[o['key']][0 if o['start'] else 1] = o['j'] + 1 if o['start'] else o['j']
                move_line(grid, list(spans.values()), o['axis'], o['j'] - 1, at, shift)
                continue
            t = grid[line['axis']][line['idx']] + delta
            move_line(grid, list(spans.values()), line['axis'], line['idx'], t, shift)
        for k, sp in spans.items():
            r = grid_rect(grid, sp)
            if k == self.win:
                for side, at in loose:
                    r = loose_side(r, grid['W'], side, at)
            rects[k] = r
        self.result = {'mode': 'line', 'rects': rects, 'grid': grid, 'spans': spans, 'dots': True}
        return self.result

    def _update_off_grid(self, px, py, ctrl, grid):
        """An off-grid window: each dragged side follows the pointer, and
        while Ctrl is held snaps to the grid line or screen edge whose band
        it is in."""
        x, y, w, h = self.plain_rect(px, py)
        W = grid['W']
        if ctrl:
            for side in self.sides:
                s = self.side_at(Rect(x, y, w, h), side)
                p = positions(grid, s['axis'])
                k = next((i for i, v in enumerate(p) if abs(v - s['at']) <= scaled(BAND)), -1)
                if k < 0:
                    continue
                v = p[k] + (W.x if side in ('left', 'right') else W.y)
                if side == 'left' and v < x + w:
                    w += x - v
                    x = v
                elif side == 'right' and v > x:
                    w = v - x
                elif side == 'top' and v < y + h:
                    h += y - v
                    y = v
                elif side == 'bottom' and v > y:
                    h = v - y
        return {'mode': 'free', 'rects': {self.win: Rect(x, y, w, h)},
                'grid': grid, 'spans': {}, 'dots': ctrl}

    def cancel_rects(self):
        """Where everything goes back to when the drag is cancelled."""
        rects = {k: grid_rect(self.grid0, sp) for k, sp in self.spans0.items()}
        rects[self.win] = self.start
        return rects


def loose_side(r, W, side, at):
    """Move one side of rect r to `at` (an offset into work area W), keeping
    the window at least MIN_CELL across."""
    min_size = scaled(MIN_CELL)
    x, y, w, h = r
    if side == 'left':
        right = x + w
        x = min(W.x + at, right - min_size)
        w = right - x
    elif side == 'right':
        w = max(W.x + at - x, min_size)
    elif side == 'top':
        bottom = y + h
        y = min(W.y + at, bottom - min_size)
        h = bottom - y
    else:
        h = max(W.y + at - y, min_size)
    return Rect(x, y, w, h)


# ---------------------------------------------------------------------------
# Monitors and frames (pure helpers for the X11 layer)

def work_area(mon, struts, root_w, root_h):
    """A monitor's work area: its rect minus the panels' struts.

    marco only publishes one _NET_WORKAREA for the whole screen, which is
    wrong for a monitor without the panel, so this works it out per monitor
    the way Muffin does. struts: _NET_WM_STRUT_PARTIAL values (12 each:
    left, right, top, bottom, then start/end ranges for each)."""
    x1, y1, x2, y2 = mon.x, mon.y, mon.right, mon.bottom
    for s in struts:
        left, right, top, bottom = s[0:4]
        ly0, ly1, ry0, ry1, tx0, tx1, bx0, bx1 = s[4:12]
        if left and _overlaps(mon, Rect(0, ly0, left, ly1 - ly0 + 1)):
            x1 = max(x1, left)
        if right and _overlaps(mon, Rect(root_w - right, ry0, right, ry1 - ry0 + 1)):
            x2 = min(x2, root_w - right)
        if top and _overlaps(mon, Rect(tx0, 0, tx1 - tx0 + 1, top)):
            y1 = max(y1, top)
        if bottom and _overlaps(mon, Rect(bx0, root_h - bottom, bx1 - bx0 + 1, bottom)):
            y2 = min(y2, root_h - bottom)
    return Rect(x1, y1, max(x2 - x1, 1), max(y2 - y1, 1))


def strut_partial(strut, root_w, root_h):
    """A plain _NET_WM_STRUT (4 values) as a full-length partial strut."""
    l, r, t, b = strut
    return [l, r, t, b, 0, root_h - 1, 0, root_h - 1, 0, root_w - 1, 0, root_w - 1]


def _overlap(a, b):
    w = min(a.right, b.right) - max(a.x, b.x)
    h = min(a.bottom, b.bottom) - max(a.y, b.y)
    return max(w, 0) * max(h, 0)


def _overlaps(a, b):
    return _overlap(a, b) > 0


def monitor_at(px, py, monitors):
    """Index of the monitor containing a point (the first one if none)."""
    for i, m in enumerate(monitors):
        if m.x <= px < m.right and m.y <= py < m.bottom:
            return i
    return 0


def monitor_of(rect, monitors):
    """Index of the monitor a window is on: the one it overlaps most."""
    best, area = 0, -1
    for i, m in enumerate(monitors):
        a = _overlap(rect, m)
        if a > area:
            best, area = i, a
    return best


def frame_rect(client, net=(0, 0, 0, 0), gtk=(0, 0, 0, 0)):
    """The visible frame of a window from its client rect, marco's frame
    extents (_NET_FRAME_EXTENTS) and the client's own invisible shadow
    (_GTK_FRAME_EXTENTS, for client-side decorations). Extents are
    (left, right, top, bottom)."""
    l = net[0] - gtk[0]
    r = net[1] - gtk[1]
    t = net[2] - gtk[2]
    b = net[3] - gtk[3]
    return Rect(client.x - l, client.y - t, client.width + l + r, client.height + t + b)


def client_rect(frame, net=(0, 0, 0, 0), gtk=(0, 0, 0, 0)):
    """The client rect that gives a window this visible frame."""
    l = net[0] - gtk[0]
    r = net[1] - gtk[1]
    t = net[2] - gtk[2]
    b = net[3] - gtk[3]
    return Rect(frame.x + l, frame.y + t, max(frame.width - l - r, 1), max(frame.height - t - b, 1))


def sides_at(rect, px, py, corner=16):
    """Which sides a press at (px, py) grabs: those it lies within `corner`
    px of (the nearer one on each axis), as marco's frame edges and corners
    do."""
    sides = []
    dl, dr = px - rect.x, rect.right - 1 - px
    dt, db = py - rect.y, rect.bottom - 1 - py
    if min(dt, db) <= corner:
        sides.append('top' if dt < db else 'bottom')
    if min(dl, dr) <= corner:
        sides.append('left' if dl < dr else 'right')
    return sides


def moved_sides(a, b):
    """The sides of rect a that are in a different place in rect b."""
    out = []
    if a.y != b.y:
        out.append('top')
    if a.bottom != b.bottom:
        out.append('bottom')
    if a.x != b.x:
        out.append('left')
    if a.right != b.right:
        out.append('right')
    return out


def drag_sides(start, now, px, py):
    """The sides a resize drag is moving, in SIDES order (vertical side
    first): those that have moved, plus a corner's other side if the press
    was on that corner."""
    moved = moved_sides(start, now)
    near = sides_at(start, px, py)
    sides = list(moved)
    for s in near:
        if s not in sides and ({s, *moved} & {'top', 'bottom'}) != {'top', 'bottom'} \
                and ({s, *moved} & {'left', 'right'}) != {'left', 'right'}:
            sides.append(s)
    order = ['top', 'bottom', 'left', 'right']
    return sorted(sides, key=order.index)


def is_resize(start, now):
    """Does going from rect start to rect now look like an edge or corner
    drag? Some side moved, and on each axis one side stayed put. (marco
    unmaximizing a window it is moving changes all four.)"""
    moved = set(moved_sides(start, now))
    return bool(moved) and not {'left', 'right'} <= moved and not {'top', 'bottom'} <= moved


def inside(rect, px, py):
    return rect.x <= px < rect.right and rect.y <= py < rect.bottom
