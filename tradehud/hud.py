# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (c) 2026 siliconjesus
"""The always-on-top window (GTK 3 through XWayland, which GNOME lets stay above the game)."""
import os
import json
import pathlib
import shutil
import subprocess
import traceback

os.environ.setdefault("GDK_BACKEND", "x11")  # keep-above is ignored for native Wayland windows

import gi  # noqa: E402

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from .journal import Journal  # noqa: E402

CSS = b"""
window { background-color: rgba(10, 14, 20, 0.88); }
label { color: #d8dee9; font-family: sans-serif; }
.action { font-size: 22pt; font-weight: bold; }
.BUY { color: #8fd18f; } .SELL { color: #f2c46d; } .FLY { color: #7fc8f8; } .MIXED { color: #f27d7d; }
.warn { color: #f27d7d; }
.small { font-size: 9pt; color: #8a94a6; }
button { padding: 2px 8px; }
"""


def copy(text):
    if shutil.which("wl-copy"):
        subprocess.run(["wl-copy", text], check=False)
    else:
        Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).set_text(text, -1)


POS = pathlib.Path(os.environ.get("XDG_CONFIG_HOME", pathlib.Path.home() / ".config")) / "elite-trade-hud" / "window.json"


def load_pos():
    try:
        p = json.loads(POS.read_text())
        return int(p["x"]), int(p["y"])
    except (OSError, ValueError, KeyError):
        return None


def save_pos(x, y):
    POS.parent.mkdir(parents=True, exist_ok=True)
    POS.write_text(json.dumps({"x": x, "y": y}))


def run(load_route, describe, session_line, normal=False, summary=None):
    """normal=False: an override-redirect popup, which GNOME draws above everything,
    a borderless-fullscreen game included; it is moved by dragging and remembers
    where it was left. normal=True: an ordinary keep-above window."""
    import signal
    import time
    started = time.time()
    route = load_route()
    j = Journal()
    j.catch_up()

    if normal:
        win = Gtk.Window(title="Trade HUD")
        win.set_keep_above(True)
        win.set_decorated(False)
        win.set_skip_taskbar_hint(True)
    else:
        win = Gtk.Window(type=Gtk.WindowType.POPUP)
    win.set_default_size(420, 150)
    pos = load_pos()
    if pos:
        win.move(*pos)
    elif not normal:
        geo = Gdk.Display.get_default().get_monitor(0).get_geometry()
        win.move(geo.x + geo.width - 460, geo.y + 60)
    screen = win.get_screen()
    visual = screen.get_rgba_visual()
    if visual:
        win.set_visual(visual)
        win.set_app_paintable(True)
    prov = Gtk.CssProvider()
    prov.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(screen, prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=10)
    title = Gtk.Label(xalign=0)
    title.get_style_context().add_class("small")
    action = Gtk.Label(xalign=0)
    action.get_style_context().add_class("action")
    l1, l2, l3 = (Gtk.Label(xalign=0) for _ in range(3))
    session = Gtk.Label(xalign=0)
    session.get_style_context().add_class("small")
    error = Gtk.Label(xalign=0)
    error.get_style_context().add_class("warn")
    row = Gtk.Box(spacing=6)
    copy_btn = Gtk.Button(label="Copy system")
    close_btn = Gtk.Button(label="×")
    row.pack_start(copy_btn, False, False, 0)
    row.pack_end(close_btn, False, False, 0)
    for w in (title, action, l1, l2, l3, session, error, row):
        box.pack_start(w, False, False, 0)

    events = Gtk.EventBox()
    events.add(box)
    win.add(events)

    grab = {}

    def press(_w, ev):
        if ev.button != 1:
            return False
        if normal:
            win.begin_move_drag(ev.button, int(ev.x_root), int(ev.y_root), ev.time)
        else:
            x, y = win.get_position()
            grab.update(dx=ev.x_root - x, dy=ev.y_root - y)
        return True

    def motion(_w, ev):
        if grab:
            win.move(int(ev.x_root - grab["dx"]), int(ev.y_root - grab["dy"]))
        return True

    def release(_w, ev):
        if grab:
            grab.clear()
        save_pos(*win.get_position())
        return True

    events.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                      | Gdk.EventMask.POINTER_MOTION_MASK)
    events.connect("button-press-event", press)
    events.connect("motion-notify-event", motion)
    events.connect("button-release-event", release)
    close_btn.connect("clicked", lambda *_: Gtk.main_quit())
    state = {"target": None}
    copy_btn.connect("clicked", lambda *_: state["target"] and copy(state["target"]))

    def refresh():
        # Never let an error stop the timer: show it and try again next second.
        try:
            update()
            error.set_text("")
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            error.set_text(f"error: {e}"[:80])
        return True

    def update():
        nonlocal route
        j.poll()
        try:
            route = load_route()
        except SystemExit:
            pass
        a, b = route["legs"][0]["buy"], route["legs"][0]["sell"]
        title.set_text(f"{a['station']} <-> {b['station']}  ·  {j.system or '?'}")
        step, lines = describe(route, j)
        ctx = action.get_style_context()
        for c in ("BUY", "SELL", "FLY", "MIXED"):
            ctx.remove_class(c)
        ctx.add_class(step["action"])
        action.set_text(lines[0])
        rest = (lines[1:] + ["", "", ""])[:3]
        for lab, text in zip((l1, l2, l3), rest):
            lab.set_text(text.removeprefix("!! "))
            (lab.get_style_context().add_class if text.startswith("!! ") else
             lab.get_style_context().remove_class)("warn")
        session.set_text(session_line(j))
        state["target"] = step["target"]["system"] if step.get("target") else None
        copy_btn.set_sensitive(bool(state["target"]) and step["action"] == "FLY")

    refresh()
    GLib.timeout_add(1000, refresh)
    win.connect("destroy", Gtk.main_quit)
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, lambda *_: (Gtk.main_quit(), False)[1])
    win.show_all()
    try:
        Gtk.main()
    finally:
        try:
            j.poll()  # pick up a sale made in the last second
        except Exception:  # noqa: BLE001
            pass
        if summary:
            print(summary(j, started), flush=True)
