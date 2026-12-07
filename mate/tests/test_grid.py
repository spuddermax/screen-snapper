"""Outcome tests for the pure grid logic (README is the spec)."""
import grid as g
from grid import Rect

# A landscape work area under a 24 px top panel, and a portrait one.
LAND = Rect(0, 24, 1920, 1056)
PORT = Rect(1920, 0, 1080, 1920)


def even(W=LAND):
    return g.grid_from(W)


def drop(grid, px, py):
    t = g.grid_target(grid, px, py)
    return (t['res']['rule'], t['rect']) if t else None


# -- Snapping into the grid -------------------------------------------------

def test_open_middle_of_a_cell_does_not_snap():
    assert drop(even(), 240, 24 + 264) is None


def test_corner_gives_the_quarter_in_that_corner():
    assert drop(even(), 10, 30) == ('corner', Rect(0, 24, 960, 528))
    assert drop(even(), 1915, 1075) == ('corner', Rect(960, 552, 960, 528))


def test_long_side_edge_gives_three_quarters_and_the_row_under_the_pointer():
    assert drop(even(), 10, 24 + 200) == ('edge', Rect(0, 24, 1440, 528))
    assert drop(even(), 10, 24 + 528) == ('edge', Rect(0, 24, 1440, 1056))   # middle line
    assert drop(even(), 1915, 24 + 900) == ('edge', Rect(480, 552, 1440, 528))


def test_short_side_edge_on_the_center_line_maximizes():
    assert drop(even(), 960, 30)[0] == 'max'
    assert drop(even(), 960, 1075)[0] == 'max'


def test_short_side_edge_on_a_quarter_line_gives_a_full_length_strip():
    assert drop(even(), 480, 30) == ('strip', Rect(0, 24, 1920, 528))
    assert drop(even(), 1440, 1075) == ('strip', Rect(0, 552, 1920, 528))


def test_other_bands_cover_every_cell_touching_the_drop_spot():
    assert drop(even(), 480, 24 + 264) == ('touch', Rect(0, 24, 960, 528))      # on a line
    assert drop(even(), 480, 24 + 528) == ('touch', Rect(0, 24, 960, 1056))     # line crossing
    assert drop(even(), 240, 30) == ('touch', Rect(0, 24, 480, 528))            # edge, mid-cell


def test_all_30_rectangles_are_reachable():
    seen = set()
    for x in range(0, 1920, 10):
        for y in range(24, 1080, 10):
            t = g.grid_target(even(), x, y)
            if t:
                seen.add(t['rect'])
    assert len(seen) == 30


def test_portrait_monitor_has_its_long_axis_down_the_screen():
    grid = even(PORT)
    # In portrait the long-side edges are the top and bottom.
    assert drop(grid, 1925, 10) == ('corner', Rect(1920, 0, 540, 960))
    assert drop(grid, 1920 + 200, 5) == ('edge', Rect(1920, 0, 540, 1440))
    assert drop(grid, 1925, 960)[0] == 'max'


def test_bands_are_50px_each_side_of_a_line():
    assert drop(even(), 480 - 50, 300) is not None
    assert drop(even(), 480 - 51, 300) is None
    assert drop(even(), 480 + 49, 300) is not None


def test_zones_cover_every_band_with_its_rule():
    rules = {rule for rule, _ in g.zones(even())}
    assert rules == {'touch', 'corner', 'edge', 'strip', 'max'}


# -- Saved grids --------------------------------------------------------------

def test_grid_key_matches_the_extension_format():
    assert g.grid_key(1, 1920, 1080, 0) == '1:1920x1080/0'


def test_saved_fractions_round_trip_and_even_grids_are_not_saved():
    grid = even()
    assert g.fractions_of(grid) is None
    grid['long'][1] = 1180
    f = g.fractions_of(grid)
    assert g.grid_from(LAND, f)['long'] == [480, 1180, 1440]


# -- Recognizing grid windows -------------------------------------------------

def test_spans_of_a_rect_on_grid_lines():
    assert g.spans_of(even(), Rect(480, 24, 960, 528)) == {'l': [2, 3], 's': [1, 1]}


def test_spans_of_allows_terminal_size_steps_but_not_off_grid_or_maximized():
    assert g.spans_of(even(), Rect(480, 24, 950, 520)) == {'l': [2, 3], 's': [1, 1]}
    assert g.spans_of(even(), Rect(300, 24, 960, 528)) is None
    assert g.spans_of(even(), LAND) is None


def test_adopt_spans_finds_a_window_sitting_on_a_cell():
    assert g.adopt_spans(even(), Rect(0, 552, 480, 528)) == {'l': [1, 1], 's': [2, 2]}
    assert g.adopt_spans(even(), Rect(100, 100, 500, 400)) is None


# -- Moving lines -------------------------------------------------------------

def test_moving_a_line_stops_200px_from_its_neighbours():
    grid = even()
    third = {'l': [3, 3], 's': [1, 2]}   # stops line 2 handing off to line 3
    g.move_line(grid, [third], 'long', 1, 1500, False)
    assert grid['long'] == [480, 1240, 1440]


def test_ctrl_shift_jumps_to_even_eighths():
    grid = even()
    grid['long'][1] = 1180
    g.move_line(grid, [], 'long', 1, 1000, True)
    assert grid['long'][1] == 960


def test_hand_off_to_a_hidden_line():
    # Editor covers columns 1-2 (line 1 is hidden inside it); Browser and
    # Files share line 2 with it. Dragging line 2 to 330 carries on with line 1.
    grid = even()
    editor = {'l': [1, 2], 's': [1, 2]}
    browser = {'l': [3, 4], 's': [1, 1]}
    files = {'l': [3, 4], 's': [2, 2]}
    moved = g.move_line(grid, [editor, browser, files], 'long', 1, 330, False)
    assert moved == {'axis': 'long', 'idx': 0}
    assert g.grid_rect(grid, editor).width == 330
    assert g.grid_rect(grid, browser).x == 330
    assert editor['l'] == [1, 1] and browser['l'] == [2, 4]


def test_no_hand_off_when_a_window_would_be_squeezed_to_nothing():
    grid = even()
    small = {'l': [2, 2], 's': [1, 1]}   # only the cell between lines 1 and 2
    left = {'l': [1, 2], 's': [2, 2]}
    g.move_line(grid, [small, left], 'long', 1, 330, False)
    assert grid['long'] == [480, 680, 1440]


def test_side_line_and_outer_line():
    sp = {'l': [1, 2], 's': [1, 1]}
    assert g.side_line(LAND, sp, 'right') == {'axis': 'long', 'idx': 1}
    assert g.side_line(LAND, sp, 'left') == 'outer'
    assert g.outer_line(LAND, sp, 'left')['j'] == 1
    assert g.outer_line(LAND, {'l': [1, 1], 's': [1, 1]}, 'left') is None


# -- Edge drags -----------------------------------------------------------------

def two_columns():
    """Editor on columns 1-2, Browser on 3-4, both full height."""
    grid = even()
    spans = {'editor': {'l': [1, 2], 's': [1, 2]}, 'browser': {'l': [3, 4], 's': [1, 2]}}
    return grid, spans


def editor_right_drag():
    grid, spans = two_columns()
    start = g.grid_rect(grid, spans['editor'])
    return g.EdgeDrag(grid, spans, 'editor', g.SIDES['e'], start, 960, 500)


def test_plain_edge_drag_resizes_only_that_window():
    d = editor_right_drag()
    r = d.update(1060, 500, ctrl=False, shift=False)
    assert r['mode'] == 'plain' and not r['dots']
    assert r['rects']['editor'] == Rect(0, 24, 1060, 1056)
    assert r['rects']['browser'] == Rect(960, 24, 960, 1056)


def test_ctrl_edge_drag_moves_the_shared_line_and_every_window_on_it():
    d = editor_right_drag()
    d.update(960, 500, ctrl=True, shift=False)
    r = d.update(1180, 500, ctrl=True, shift=False)
    assert r['mode'] == 'line' and r['dots']
    assert r['rects']['editor'].width == 1180
    assert r['rects']['browser'] == Rect(1180, 24, 740, 1056)
    assert r['grid']['long'][1] == 1180


def test_ctrl_mode_is_kept_until_ctrl_is_released():
    d = editor_right_drag()
    d.update(960, 500, ctrl=True, shift=False)
    assert d.update(1300, 500, ctrl=True, shift=False)['mode'] == 'line'


def test_releasing_ctrl_puts_the_line_back():
    d = editor_right_drag()
    d.update(960, 500, ctrl=True, shift=False)
    d.update(1180, 500, ctrl=True, shift=False)
    r = d.update(1180, 500, ctrl=False, shift=False)
    assert r['mode'] == 'plain'
    assert r['rects']['browser'] == Rect(960, 24, 960, 1056)


def test_ctrl_after_dragging_past_the_band_snaps_to_the_next_line():
    grid = even()
    spans = {'editor': {'l': [1, 1], 's': [1, 2]}}   # an empty cell opened beside it
    start = g.grid_rect(grid, spans['editor'])
    d = g.EdgeDrag(grid, spans, 'editor', ['right'], start, 480, 500)
    d.update(700, 500, ctrl=False, shift=False)
    r = d.update(940, 500, ctrl=True, shift=False)
    assert r['mode'] == 'snap'
    assert r['rects']['editor'] == Rect(0, 24, 960, 1056)
    assert r['spans']['editor']['l'] == [1, 2]
    assert r['grid']['long'] == [480, 960, 1440]   # no line moved


def test_outer_edge_takes_over_the_next_line_once_200px_in():
    grid, spans = two_columns()
    start = g.grid_rect(grid, spans['editor'])
    d = g.EdgeDrag(grid, spans, 'editor', ['left'], start, 0, 500)
    d.update(0, 500, ctrl=True, shift=False)
    r = d.update(150, 500, ctrl=True, shift=False)       # too close: edge is loose
    assert r['rects']['editor'] == Rect(150, 24, 810, 1056)
    assert r['grid']['long'][0] == 480
    r = d.update(300, 500, ctrl=True, shift=False)
    assert r['grid']['long'][0] == 300
    assert r['rects']['editor'] == Rect(300, 24, 660, 1056)


def test_outer_edge_of_a_one_cell_window_does_nothing():
    grid = even()
    spans = {'a': {'l': [1, 1], 's': [1, 2]}}
    start = g.grid_rect(grid, spans['a'])
    d = g.EdgeDrag(grid, spans, 'a', ['left'], start, 0, 500)
    d.update(0, 500, ctrl=True, shift=False)
    r = d.update(300, 500, ctrl=True, shift=False)
    assert r['rects']['a'] == start


def test_off_grid_window_snaps_the_dragged_edge_with_ctrl():
    grid = even()
    start = Rect(100, 100, 700, 500)
    d = g.EdgeDrag(grid, {}, 'w', ['right'], start, 800, 300)
    assert d.update(900, 300, ctrl=False, shift=False)['rects']['w'] == Rect(100, 100, 800, 500)
    r = d.update(930, 300, ctrl=True, shift=False)
    assert r['mode'] == 'free' and r['rects']['w'] == Rect(100, 100, 860, 500)


def test_cancel_puts_everything_back():
    d = editor_right_drag()
    d.update(1180, 500, ctrl=True, shift=False)
    back = d.cancel_rects()
    assert back['editor'] == Rect(0, 24, 960, 1056)
    assert back['browser'] == Rect(960, 24, 960, 1056)
