#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One-shot test: do synthetic events (wheel/click) reach applications in this Hyprland session?

Used to verify the Hyprland fix after an update — no ANTICATER knob needed,
injection goes straight through uinput (python-evdev).

How to run: run INSIDE the Hyprland session (a normal terminal):
    python3 probes/probe_synthetic_input.py

What is tested (XWayland test window; pointer & focus aimed automatically):
  [1] key    KEY_PAGEDOWN     -> focus control (0.57.2: arrives)
  [2] motion REL_X            -> control (0.57.2: cursor moves, enter-notify)
  [3] wheel  REL_WHEEL x3     -> bug symptom (0.57.2: DROPS)
  [4] click  BTN_LEFT         -> extra info (0.57.2: arrives)

Exit: 0 = wheel arrives (fix), 1 = wheel still drops (keep workaround),
      2 = test window not found / error. Key & click are extra info only
      (the GTK listener is sometimes flaky on 0.57.2, not the verdict).

Implementation notes (0.57.2 conditions on this machine):
  - Do not use `Gtk.Widget.add_events`/mask — it makes GTK stop receiving ALL
    events (tested: keys vanish too). The default GTK mask is enough.
  - Gdk event names use underscores: ENTER_NOTIFY, KEY_PRESS, BUTTON_PRESS, etc.
"""

import json
import os
import subprocess
import sys
import threading
import time

import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, GLib

os.environ.setdefault("GDK_BACKEND", "x11")  # test window via Xwayland (deterministic)

import evdev

WINDOW_TITLE = "synthetic test"
events = []          # [(seconds, event_name)]
lock = threading.Lock()


def rec(name):
    with lock:
        events.append((time.monotonic(), name))


class Window(Gtk.Window):
    """Minimal listener — the pattern proven stable (no add_events)."""
    def __init__(self):
        super().__init__(title=WINDOW_TITLE)
        self.set_default_size(480, 360)
        for sig in ("enter-notify-event", "motion-notify-event",
                    "button-press-event", "scroll-event", "key-press-event"):
            self.connect(sig, self.on_ev)
        self.show_all()

    def on_ev(self, w, ev):
        rec(ev.type.name)
        return False


def hyprctl(args):
    try:
        out = subprocess.run(["hyprctl"] + args, capture_output=True, text=True, timeout=5)
        return out.stdout.strip()
    except Exception:
        return ""


def hyprctl_json(args):
    try:
        return json.loads(hyprctl(args))
    except Exception:
        return None


def focus_and_center():
    """Focus the test window; return the center (x, y) of its active geometry."""
    addr = None
    for _ in range(12):  # wait for the window to be registered (race with mapping)
        clients = hyprctl_json(["-j", "clients"]) or []
        addr = next((c["address"] for c in clients
                     if c.get("title") == WINDOW_TITLE), None)
        if addr:
            break
        time.sleep(0.25)
    if not addr:
        return None
    hyprctl(["dispatch", 'hl.dsp.focus({ window = "address:%s" })' % addr])
    time.sleep(0.5)
    win = hyprctl_json(["-j", "activewindow"]) or {}
    at, size = win.get("at"), win.get("size")
    if not at or not size:
        return None
    return (at[0] + size[0] // 2, at[1] + size[1] // 2)


def warp(x, y):
    hyprctl(["dispatch", "hl.dsp.cursor.move({ x = %d, y = %d })" % (x, y)])


def main():
    exit_code = [2]
    Window()
    print("READY — test window open, running the sequence...", flush=True)

    def run_sequence():
        try:
            center = focus_and_center()
            if not center:
                print("FAILED: test window not focused (check the Hyprland session).", flush=True)
                return
            time.sleep(0.5)
            warp(*center)
            time.sleep(0.5)
            warp(center[0] + 80, center[1] + 60)  # shift a bit so enter is recorded
            time.sleep(0.3)

            ui = evdev.UInput(name="wt", events={
                evdev.ecodes.EV_KEY: [evdev.ecodes.BTN_LEFT, evdev.ecodes.KEY_PAGEDOWN],
                evdev.ecodes.EV_REL: [evdev.ecodes.REL_X, evdev.ecodes.REL_WHEEL],
            })
            try:
                def rel(c, v):
                    ui.write(evdev.ecodes.EV_REL, c, v)
                    ui.syn()

                def key(c, v):
                    ui.write(evdev.ecodes.EV_KEY, c, v)
                    ui.syn()

                print("[1] key PageDown (focus control)", flush=True)
                key(evdev.ecodes.KEY_PAGEDOWN, 1); time.sleep(0.05)
                key(evdev.ecodes.KEY_PAGEDOWN, 0)
                time.sleep(0.5)

                print("[2] motion REL_X", flush=True); rel(evdev.ecodes.REL_X, 12); time.sleep(0.6)
                print("[3] wheel REL_WHEEL down x3", flush=True)
                for _ in range(3):
                    rel(evdev.ecodes.REL_WHEEL, 1)
                    time.sleep(0.15)
                time.sleep(0.6)
                print("[4] left click (held 50 ms)", flush=True)
                key(evdev.ecodes.BTN_LEFT, 1); time.sleep(0.05); key(evdev.ecodes.BTN_LEFT, 0)
                time.sleep(0.8)
            finally:
                ui.close()

            names = [n for _, n in events]
            motion_ok = any("ENTER" in n or "MOTION" in n for n in names)
            wheel_ok = any("SCROLL" in n for n in names)
            click_ok = any("BUTTON" in n for n in names)
            key_ok = any("KEY" in n for n in names)

            print("\n=== RESULT (verdict = wheel; key/click are info because the GTK "
                  "listener is sometimes flaky on 0.57.2) ===", flush=True)
            print("  wheel   REL_WHEEL    : %s" % ("ARRIVES — synthetic input supported!" if wheel_ok else "DROPS (Hyprland bug)"), flush=True)
            print("  motion  REL_X        : %s (control, info)" % ("ARRIVES" if motion_ok else "missed"), flush=True)
            print("  key     KEY_PAGEDOWN : %s (control, info)" % ("ARRIVES" if key_ok else "missed"), flush=True)
            print("  click   BTN_LEFT     : %s (info)" % ("ARRIVES" if click_ok else "missed"), flush=True)
            print("  (events recorded: %s)" % (", ".join(sorted(set(names))) if names else "none"), flush=True)
            if wheel_ok:
                print("\nCONCLUSION: synthetic wheel is SUPPORTED now — restore the "
                      "Spotify profile to type: scroll, then confirm manually: rotate "
                      "the knob in Spotify.", flush=True)
                exit_code[0] = 0
            else:
                print("\nCONCLUSION: synthetic wheel is still dropped — keep the "
                      "PageUp/PageDown workaround (current config).", flush=True)
                exit_code[0] = 1
        finally:
            GLib.idle_add(Gtk.main_quit)

    threading.Thread(target=run_sequence, daemon=True).start()
    Gtk.main()
    return exit_code[0]


if __name__ == "__main__":
    sys.exit(main())