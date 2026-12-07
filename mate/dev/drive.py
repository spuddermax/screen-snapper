#!/usr/bin/env python3
"""Drive the nested :5 desktop (mate/dev/nest.sh): drive.py <cmd> ...
  frame NAME
  move NAME TOX TOY [mods]        drag NAME's title bar so the pointer ends at TOX,TOY
  edge NAME SIDE DX DY [mods]  drag NAME's side ('right', 'bottomright', ...) by DX,DY
  set NAME X Y W H                place the frame exactly (via the daemon's code)
  --shot FILE (edge) screenshots mid-drag; --esc (edge) presses Escape before letting go
Mods: ctrl, ctrl+shift, ... Prints the frame after."""
import os, sys, time, subprocess
os.environ['DISPLAY'] = ':5'
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), '..'))
import Xlib.display, grid as g
d = Xlib.display.Display(); root = d.screen().root
def xid(name):
    return int(subprocess.run(['xdotool', 'search', '--name', '^' + name + '$'], capture_output=True, text=True).stdout.split()[0])
def frame(name):
    w = d.create_resource_object('window', xid(name)); geo = w.get_geometry(); t = w.translate_coords(root, 0, 0)
    ext = w.get_full_property(d.intern_atom('_NET_FRAME_EXTENTS'), 0).value
    return g.frame_rect(g.Rect(-t.x, -t.y, geo.width, geo.height), list(ext))
def xdo(*a): subprocess.run(['xdotool', *map(str, a)])
def keys(mods, down):
    for m in mods.split('+') if mods else []:
        xdo('keydown' if down else 'keyup', m)
def path(x0, y0, x1, y1, n=12):
    for i in range(1, n + 1):
        xdo('mousemove', round(x0 + (x1 - x0) * i / n), round(y0 + (y1 - y0) * i / n)); time.sleep(0.03)
cmd, name = sys.argv[1], sys.argv[2]
if cmd == 'move':
    f = frame(name); x0, y0 = f.x + 60, f.y + 15
    tx, ty = int(sys.argv[3]), int(sys.argv[4]); mods = sys.argv[5] if len(sys.argv) > 5 else ''
    xdo('mousemove', x0, y0); keys(mods, True); xdo('mousedown', 1); path(x0, y0, tx, ty)
    time.sleep(0.15); xdo('mouseup', 1); time.sleep(0.05); keys(mods, False); time.sleep(0.4)
elif cmd == 'edge':
    f = frame(name); side = sys.argv[3]; dx, dy = int(sys.argv[4]), int(sys.argv[5])
    mods = sys.argv[6] if len(sys.argv) > 6 else ''
    x0 = f.x if 'left' in side else f.right - 1 if 'right' in side else f.x + f.width // 2
    y0 = f.y if 'top' in side else f.bottom - 1 if 'bottom' in side else f.y + f.height // 2
    xdo('mousemove', x0, y0); time.sleep(0.05); xdo('mousedown', 1)
    path(x0, y0, x0 + dx // 4, y0 + dy // 4, 4)     # start the resize without keys
    keys(mods, True); time.sleep(0.1)
    path(x0 + dx // 4, y0 + dy // 4, x0 + dx, y0 + dy, 8)
    time.sleep(0.15)
    if '--shot' in sys.argv: subprocess.run(['import', '-window', 'root', sys.argv[sys.argv.index('--shot') + 1]])
    if '--esc' in sys.argv: xdo('key', 'Escape'); time.sleep(0.05)
    xdo('mouseup', 1); time.sleep(0.05); keys(mods, False); time.sleep(0.4)
elif cmd == 'set':
    import screen_snapper as ss
    from gi.repository import Gtk; Gtk.init([])
    ss.Snapper._grab_hotkey = lambda self: setattr(self, 'hotkey', 0)
    app = ss.Snapper(); app.place(xid(name), g.Rect(*map(int, sys.argv[3:7]))); time.sleep(0.3)
print(name, tuple(frame(name)))
