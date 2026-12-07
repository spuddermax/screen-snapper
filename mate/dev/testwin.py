"""A test window for the nested desktop (mate/dev/nest.sh).

  testwin.py NAME X Y W H              a plain window
  testwin.py --dock X0 WIDTH ROOTH H   a dock with a bottom strut
"""
import sys
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('GdkX11', '3.0')
from gi.repository import Gdk, GdkX11, Gtk  # noqa: F401

if sys.argv[1] == '--dock':
    import Xlib.display
    x0, w, rooth, h = map(int, sys.argv[2:6])
    win = Gtk.Window(title='Dock')
    win.set_type_hint(Gdk.WindowTypeHint.DOCK)
    win.set_decorated(False)
    win.move(x0, rooth - h)
    win.set_default_size(w, h)
    win.show_all()
    d = Xlib.display.Display()
    xw = d.create_resource_object('window', win.get_window().get_xid())
    xw.change_property(d.intern_atom('_NET_WM_STRUT_PARTIAL'), d.intern_atom('CARDINAL'), 32,
                       [0, 0, 0, h, 0, 0, 0, 0, 0, 0, x0, x0 + w - 1])
    d.flush()
else:
    name, x, y, w, h = sys.argv[1], *map(int, sys.argv[2:6])
    win = Gtk.Window(title=name)
    win.set_default_size(w, h)
    win.move(x, y)
    win.show_all()
win.connect('destroy', Gtk.main_quit)
Gtk.main()
