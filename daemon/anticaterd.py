#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""anticaterd — per-app ANTICATER knob mapping daemon for Hyprland (Wayland).

Flow:
  evdev knob (exclusive grab)  -> gesture  -> WM_CLASS profile  -> action
  hyprctl -j activewindow      -> class    -> app-mapping.json  -> key/shortcut/mouse/scroll/command
  LED ring (cable): profile status — 2=green (global), 4=rainbow (app profile), 0=off (stopped)

Configuration: app-mapping.json — format compatible with the macOS project
dreamug/anticater-knob-control; on Linux app keys use WM_CLASS
(e.g. "brave-browser") instead of bundle-id.

Examples:
  python3 anticaterd.py                      # run
  python3 anticaterd.py --dry-run --no-grab  # test without executing / grabbing
  python3 anticaterd.py --list-devices
  python3 anticaterd.py --check-config
"""

import argparse
import json
import logging
import os
import select
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from evdev import InputDevice, UInput, ecodes, list_devices

# evdev >=1.x: ecodes.KEY = {code: "KEY_NAME"} — invert it to name -> code.
# Codes with several names (e.g. 113: KEY_MIN_INTERESTING & KEY_MUTE) are a
# tuple/list depending on the python-evdev version, so each name is split out.
KEY_BY_NAME = {name: code for code, names in ecodes.KEY.items()
               for name in ((names,) if isinstance(names, str) else names)}

VID_ANTICATER = 0x514C  # LiQi / ANTICATER
NAME_KEYBOARD = "USB Composite Device Keyboard"
VID_PID_CABLE = (0x514C, 0x8850)

SLOT_NAMES = ("rotate_left", "rotate_right", "press",
              "press_rotate_left", "press_rotate_right")
SLOTS = {  # evdev keycode -> gesture slot (verified on hardware)
    114: "rotate_left",        # KEY_VOLUMEDOWN
    115: "rotate_right",       # KEY_VOLUMEUP
    113: "press",              # KEY_MUTE
    224: "press_rotate_left",  # KEY_BRIGHTNESSDOWN
    225: "press_rotate_right", # KEY_BRIGHTNESSUP
}
KEY_MUTE = 113

PRESS_GRACE = 0.18   # seconds: if rotation appears, cancel the press action (hold+rotate)
POLL_MS = 700        # active focus check interval
RETRY_S = 2.0        # delay before retrying to open the device

LED_MODE_GLOBAL = 2  # green
LED_MODE_APP = 4     # rainbow
LED_MODE_OFF = 0

# Human-readable key names -> evdev KEY_* name stem
KEY_ALIASES = {
    "command": "LEFTMETA", "cmd": "LEFTMETA", "meta": "LEFTMETA",
    "super": "LEFTMETA", "win": "LEFTMETA",
    "control": "LEFTCTRL", "ctrl": "LEFTCTRL",
    "shift": "LEFTSHIFT",
    "option": "LEFTALT", "alt": "LEFTALT",
    "return": "ENTER", "enter": "ENTER",
    "escape": "ESC", "esc": "ESC",
    "space": "SPACE",
    "backspace": "BACKSPACE",
    "delete": "DELETE", "del": "DELETE",
    "tab": "TAB",
    "home": "HOME", "end": "END",
    "pageup": "PAGEUP", "pagedown": "PAGEDOWN",
    "insert": "INSERT",
    "volume_up": "VOLUMEUP", "volumeup": "VOLUMEUP",
    "volume_down": "VOLUMEDOWN", "volumedown": "VOLUMEDOWN",
    "play_pause": "PLAYPAUSE", "playpause": "PLAYPAUSE",
    "next_track": "NEXTSONG", "next": "NEXTSONG",
    "previous_track": "PREVIOUSSONG", "prev": "PREVIOUSSONG",
    "mute": "MUTE",
    "stop": "STOPCD",
    "up": "UP", "down": "DOWN", "left": "LEFT", "right": "RIGHT",
    "bracketleft": "LEFTBRACE", "bracketright": "RIGHTBRACE",
    "comma": "COMMA", "period": "DOT", "slash": "SLASH",
    "backslash": "BACKSLASH", "semicolon": "SEMICOLON",
    "quote": "APOSTROPHE", "backquote": "GRAVE", "grave": "GRAVE",
    "minus": "MINUS", "equal": "EQUAL",
}

log = logging.getLogger("anticaterd")
stop = threading.Event()


# ---------- utilities ----------

def keycode(name):
    """Human-readable key name -> evdev keycode. Raises KeyError if unknown."""
    base = KEY_ALIASES.get(name.strip().lower(), name.strip().lower())
    code = KEY_BY_NAME["KEY_" + base.upper()]
    # KEY_RESERVED/KEY_MAX/KEY_CNT are not keys; KEY_CNT is beyond the kernel
    # limit and makes uinput device creation fail entirely
    if not 0 < code < ecodes.KEY_MAX:
        raise KeyError(name)
    return code


def required_keycodes(config):
    """Collect every keycode used by the config + the static base."""
    keys = {KEY_BY_NAME["KEY_" + n] for n in KEY_ALIASES.values()
            if "KEY_" + n in KEY_BY_NAME}
    for ch in "abcdefghijklmnopqrstuvwxyz0123456789":
        n = ch.upper() if ch.isalpha() else ch
        if "KEY_" + n in KEY_BY_NAME:
            keys.add(KEY_BY_NAME["KEY_" + n])
    for i in range(1, 13):
        keys.add(KEY_BY_NAME["KEY_F%d" % i])
    # config = {"global": {slot: action}, "apps": {app: {slot: action}}}
    # Corrupt data is skipped: a failure here kills the daemon / focus thread.
    for profile in (config.get("global", {}), *config.get("apps", {}).values()):
        for slot in profile.values():
            if not isinstance(slot, dict):
                continue
            acts = [slot] if slot.get("type") != "sequence" else slot.get("steps")
            if not isinstance(acts, list):
                continue
            for a in acts:
                if not isinstance(a, dict) or a.get("type") not in ("key", "shortcut"):
                    continue
                names = a.get("keys")
                if not isinstance(names, list):
                    continue
                for n in names:
                    if not isinstance(n, str):
                        continue
                    try:
                        keys.add(keycode(n))
                    except KeyError:
                        pass  # validated separately in --check-config
    return keys


# ---------- device discovery ----------

def find_keyboard():
    """Find the knob evdev node: exact name first, then vid 0x514c + name Keyboard."""
    for path in list_devices():
        try:
            d = InputDevice(path)
        except OSError:
            continue
        try:
            if d.info.vendor == VID_ANTICATER and d.name == NAME_KEYBOARD:
                return path
        finally:
            d.close()
    for path in list_devices():
        try:
            d = InputDevice(path)
        except OSError:
            continue
        try:
            name = d.name.lower()
            if d.info.vendor == VID_ANTICATER and "keyboard" in name and "mouse" not in name:
                return path
        finally:
            d.close()
    return None


def hidraw_vendor_paths():
    """(/dev/hidrawN, vendor, product) for HID interfaces with usage page 0xFF00."""
    out = []
    base = Path("/sys/class/hidraw")
    if not base.exists():
        return out
    for entry in sorted(base.iterdir()):
        dev = entry / "device"
        rdesc = dev / "report_descriptor"
        uevent = dev / "uevent"
        if not rdesc.exists():
            continue
        try:
            data = rdesc.read_bytes()
        except OSError:
            continue
        if b"\x06\x00\xff" not in data:  # usage page vendor 0xFF00 (LE)
            continue
        try:
            line = next(l for l in uevent.read_text().splitlines() if l.startswith("HID_ID="))
            parts = line.split("=")[1].split(":")
            vendor, product = int(parts[1], 16), int(parts[2], 16)
        except (StopIteration, ValueError, IndexError):
            continue
        out.append(("/dev/" + entry.name, vendor, product))
    return out


# ---------- LED (write-only, effects; cable only) ----------

class Led:
    """LED channel through the hidraw vendor interface (only present when cabled)."""

    def __init__(self, path):
        self.path = path
        try:
            self.fd = os.open(path, os.O_RDWR)
            os.write(self.fd, b"\xfb\xfb\xfb")  # init, same as the probe
            log.info("LED ready: %s", path)
        except OSError as e:
            self.fd = None
            log.warning("cannot open LED %s: %s", path, e)

    def set_mode(self, mode):
        if self.fd is None:
            return False
        try:
            os.write(self.fd, bytes([0xFE, 0xB0, 0x01, 0x08, 0, 0, 0, 0, 0, 0x01, 0x00,
                                     0x50 + mode]))
            os.write(self.fd, b"\xFD\xFE\xFF")  # finish
            return True
        except OSError as e:
            log.warning("LED write failed: %s", e)
            return False

    def close(self):
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


# ---------- configuration ----------

def default_config_path():
    env = os.environ.get("ANTICATER_CONFIG")
    if env:
        return Path(env)
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    usr = xdg / "anticater" / "app-mapping.json"
    if usr.exists():
        return usr
    etc = Path("/etc/anticater/app-mapping.json")
    if etc.exists():
        return etc
    return Path(__file__).resolve().parent.parent / "config" / "app-mapping.json"


def load_config(path):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)

    def norm(mapping):
        return {s: mapping.get(s, {"type": "noop"}) for s in SLOT_NAMES}

    cfg = {
        "global": norm(raw.get("global", {})),
        "apps": {k: norm(v) for k, v in raw.get("apps", {}).items()},
    }
    if not raw.get("global"):
        log.warning("config has no global section — all slots fall back to noop")
    return cfg


def check_action(app, slot, act, errs, depth=0):
    """Validate one action; sequences are validated per step (one level)."""
    t = act.get("type", "noop")
    if t not in ("key", "shortcut", "mouse", "scroll", "command", "sequence", "noop"):
        errs.append(f"{app}/{slot}: unknown type '{t}'")
        return
    if t in ("key", "shortcut", "command"):
        keys = act.get("keys")
        if not isinstance(keys, list) or not keys:
            errs.append(f"{app}/{slot}: needs 'keys' (list)")
            return
        if t in ("key", "shortcut"):
            for n in keys:
                try:
                    keycode(n)
                except KeyError:
                    errs.append(f"{app}/{slot}: unknown key '{n}'")
    elif t == "scroll":
        d = (act.get("keys") or ["down"])[0]
        if d not in ("up", "down", "left", "right"):
            errs.append(f"{app}/{slot}: unknown scroll direction '{d}'")
    elif t == "mouse":
        btn = act.get("keys", ["left"])[0]
        if btn not in ("left", "right", "middle"):
            errs.append(f"{app}/{slot}: unknown mouse button '{btn}'")
    elif t == "sequence":
        steps = act.get("steps")
        if not isinstance(steps, list) or not steps:
            errs.append(f"{app}/{slot}: sequence needs 'steps' (list of actions)")
            return
        if depth > 0:
            errs.append(f"{app}/{slot}: nested sequences are not supported")
            return
        for i, step in enumerate(steps):
            if not isinstance(step, dict):
                errs.append(f"{app}/{slot}[{i}]: step is not an action object")
                continue
            check_action(app, f"{slot}[{i}]", step, errs, depth + 1)


def check_config(cfg):
    """Validate: known action types, key names exist. Returns a list of errors."""
    errs = []
    for scope, items in (("global", [cfg["global"]]),
                         ("apps", [(k, v) for k, v in cfg["apps"].items()])):
        for entry in items:
            if scope == "global":
                app, slots = "global", entry
            else:
                app, slots = entry
            for slot, act in slots.items():
                check_action(app, slot, act, errs)
    return errs


# ---------- window focus ----------

def get_active_class():
    """Active window WM_CLASS via hyprctl. None on failure / no window."""
    try:
        p = subprocess.run(["hyprctl", "-j", "activewindow"],
                           capture_output=True, text=True, timeout=3)
    except (subprocess.SubprocessError, FileNotFoundError):
        return None
    if p.returncode != 0:
        return None
    try:
        cls = json.loads(p.stdout).get("class") or None
    except json.JSONDecodeError:
        return None
    return cls if cls and cls != "invalid" else None


# ---------- pointer targeting (for mouse/scroll actions) ----------

# Hyprland 0.57.2: an absolute warp (hl.dsp.cursor.move) moves the cursor, but
# axis events (REL_WHEEL/REL_HWHEEL) from a synthetic device sent right after
# it do NOT reach the client. One relative motion step from the same uinput
# device beforehand restores delivery (measured, see docs/progress.md). That is
# why every mouse/scroll action is preceded by nudge().
WARP_SETTLE = 0.05
NUDGE_PX = 3
NUDGE_GAP = 0.01
NUDGE_SETTLE = 0.03


def hyprctl_out(args):
    """Run hyprctl with the given arguments; return stdout or None."""
    try:
        p = subprocess.run(["hyprctl", *args], capture_output=True, text=True,
                           timeout=3)
    except (subprocess.SubprocessError, FileNotFoundError):
        return None
    if p.returncode != 0:
        return None
    return p.stdout


def cursor_pos():
    """Pointer position (x, y) in layout coordinates; None on failure."""
    out = hyprctl_out(["cursorpos"])
    if not out:
        return None
    try:
        x, y = out.strip().split(",")
        return int(x), int(y)
    except ValueError:
        return None


def focus_rect():
    """Active window rect (x, y, w, h); None on failure / no window."""
    out = hyprctl_out(["-j", "activewindow"])
    if not out:
        return None
    try:
        j = json.loads(out)
        at, size = j.get("at"), j.get("size")
    except json.JSONDecodeError:
        return None
    if not at or not size:
        return None
    return at[0], at[1], size[0], size[1]


def inside(pos, rect):
    """True if pos (x, y) is inside rect (x, y, w, h)."""
    return (rect[0] <= pos[0] < rect[0] + rect[2]
            and rect[1] <= pos[1] < rect[1] + rect[3])


def warp_pointer(target):
    """Warp the pointer to the absolute position (x, y) — hl.dsp.cursor.move is
    absolute (equivalent to the old movecursor), fully precise as long as the
    coordinates are inside the monitor. True only when the dispatch was really
    accepted (not merely that the hyprctl process ran)."""
    out = hyprctl_out(["dispatch",
                       "hl.dsp.cursor.move({ x = %d, y = %d })" % target])
    return bool(out) and "error" not in out.lower()


def with_pointer_on_focus(fn, nudge=None):
    """Run fn with the pointer inside the active window, then restore it.

    Synthesized mouse/scroll actions go to the window under the pointer, not
    the focused window — the pointer is first aimed at the center of the
    active window so knob gestures always hit the app in use. The warp is
    skipped when the pointer is already inside the active window; before the
    action nudge() is called (a small relative motion) because the warp drops
    the next axis. The initial pointer position is restored at the end so
    leftover motion does not accumulate.
    """
    cur = cursor_pos()
    rect = focus_rect()
    if cur and rect and not inside(cur, rect):
        center = (rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)
        if not warp_pointer(center):
            return fn()
        time.sleep(WARP_SETTLE)
    if nudge:
        nudge()
        time.sleep(NUDGE_SETTLE)
    try:
        return fn()
    finally:
        if cur:
            warp_pointer(cur)


def resolve_actions(cfg, app):
    """Active profile: apps[app] -> apps[app.lower()] -> global."""
    if app:
        for candidate in (app, app.lower()):
            if candidate in cfg["apps"]:
                return cfg["apps"][candidate]
    return cfg["global"]


# ---------- actions ----------

class Actor:
    """Input synthesis via uinput + command execution through the shell."""

    MOUSE_BUTTONS = (ecodes.BTN_LEFT, ecodes.BTN_RIGHT, ecodes.BTN_MIDDLE)

    def __init__(self, keys):
        self._lock = threading.Lock()
        self._keys = set(keys)
        self.ui = None
        self._open()

    def _open(self):
        with self._lock:
            if self.ui is not None:
                try:
                    self.ui.close()
                except OSError:
                    pass
            try:
                self.ui = UInput(
                    events={
                        ecodes.EV_KEY: sorted(self._keys
                                             | set(self.MOUSE_BUTTONS)),
                        ecodes.EV_REL: [ecodes.REL_X, ecodes.REL_Y,
                                        ecodes.REL_WHEEL, ecodes.REL_HWHEEL],
                    },
                    name="anticaterd", vendor=VID_ANTICATER)
                log.info("uinput ready: %s", self.ui.name)
            except OSError as e:
                self.ui = None
                log.warning("uinput failed (%s) — key/shortcut/mouse/scroll actions disabled", e)

    def rebind(self, keys):
        """Rebuild uinput with a new keyset (used on config hot-reload)."""
        self._keys = set(keys)
        self._open()
        log.info("uinput rebuilt (%d keys)", len(self._keys))

    def chord(self, codes):
        with self._lock:
            if self.ui is None:
                return False
            for c in codes:
                self.ui.write(ecodes.EV_KEY, c, 1)
            self.ui.syn()
            for c in reversed(codes):
                self.ui.write(ecodes.EV_KEY, c, 0)
            self.ui.syn()
        return True

    def click(self, btn=ecodes.BTN_LEFT):
        with self._lock:
            if self.ui is None:
                return False
            self.ui.write(ecodes.EV_KEY, btn, 1)
            self.ui.syn()
            self.ui.write(ecodes.EV_KEY, btn, 0)
            self.ui.syn()
        return True

    def scroll(self, direction):
        with self._lock:
            if self.ui is None:
                return False
            axis, val = {
                # Direction measured on Hyprland 0.57.2 (test /tmp/uji3/t_dir.py,
                # GTK window): REL_WHEEL +1 -> GDK UP, -1 -> GDK DOWN (same on
                # the Wayland and XWayland backends). REL_HWHEEL +1 -> LEFT on
                # Wayland clients, but RIGHT on XWayland, so the horizontal
                # direction follows the evdev/X11 convention and cannot be
                # right on both backends.
                "up": (ecodes.REL_WHEEL, 1),
                "down": (ecodes.REL_WHEEL, -1),
                "left": (ecodes.REL_HWHEEL, -1),
                "right": (ecodes.REL_HWHEEL, 1),
            }[direction]
            self.ui.write(ecodes.EV_REL, axis, val)
            self.ui.syn()
        return True

    def nudge(self):
        """Small back-and-forth relative motion (net ~0 px) before the action.

        Hyprland drops axis events from a synthetic device sent right after an
        absolute warp; a relative motion beforehand restores routing.
        """
        with self._lock:
            if self.ui is None:
                return False
            for dx in (NUDGE_PX, -NUDGE_PX):
                self.ui.write(ecodes.EV_REL, ecodes.REL_X, dx)
                self.ui.syn()
                time.sleep(NUDGE_GAP)
        return True

    def run_cmd(self, argv):
        try:
            subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            log.warning("command failed %s: %s", argv, e)

    def close(self):
        with self._lock:
            if self.ui is not None:
                self.ui.close()
                self.ui = None


def exec_action(actor, slot, act, app, dry_run):
    if not isinstance(act, dict):
        log.warning("%s/%s: skipping non-object action", app, slot)
        return
    t = act.get("type", "noop")
    desc = act.get("description", "")
    if t == "noop":
        return
    if t == "sequence":
        for i, step in enumerate(act.get("steps") or []):
            if not isinstance(step, dict):
                log.warning("%s/%s: skipping step %d, not an action object", app, slot, i + 1)
                continue
            exec_action(actor, f"{slot}[{i+1}]", step, app, dry_run)
        return
    if dry_run:
        log.info("[dry-run] %-16s %-16s -> %s %s", slot, app or "?", t,
                 act.get("keys") or "")
        return
    if t in ("key", "shortcut"):
        try:
            codes = [keycode(n) for n in act.get("keys", [])]
        except KeyError as e:
            log.warning("%s/%s: skipping unknown key %s", app, slot, e)
            return
        if actor.chord(codes):
            log.info("%-16s %-16s -> %s %s", slot, app or "?", t, act.get("keys"))
    elif t == "scroll":
        direction = (act.get("keys") or ["down"])[0]
        if direction not in ("up", "down", "left", "right"):
            log.warning("%s/%s: unknown scroll direction '%s'", app, slot, direction)
            return
        with_pointer_on_focus(lambda: actor.scroll(direction), actor.nudge)
        log.info("%-16s %-16s -> scroll %s (pointer -> focus)", slot, app or "?",
                 act.get("keys"))
    elif t == "mouse":
        btn = (act.get("keys") or ["left"])[0]
        if btn not in ("left", "right", "middle"):
            log.warning("%s/%s: unknown mouse button '%s'", app, slot, btn)
            return
        code = {"left": ecodes.BTN_LEFT, "right": ecodes.BTN_RIGHT,
                "middle": ecodes.BTN_MIDDLE}[btn]
        with_pointer_on_focus(lambda: actor.click(code), actor.nudge)
        log.info("%-16s %-16s -> mouse click %s (pointer -> focus)", slot,
                 app or "?", btn)
    elif t == "command":
        actor.run_cmd(act["keys"])
        log.info("%-16s %-16s -> command %s", slot, app or "?", act["keys"])


# ---------- global state ----------

def make_ctx(cfg, args):
    """Wrap thread-mutated state (profile/LED) in a simple object."""
    class Ctx:
        pass
    ctx = Ctx()
    ctx.cfg = cfg
    ctx.args = args
    ctx.app = None
    ctx.pressed = False
    ctx.press_deadline = None
    ctx.config_path = None
    ctx.config_mtime = None
    ctx.led = None
    if not args.no_led and not args.dry_run:
        for path, vendor, product in hidraw_vendor_paths():
            if (vendor, product) == VID_PID_CABLE:
                ctx.led = Led(path)
                break
        if ctx.led is None:
            log.info("LED not available (probably using the dongle) — status via log only")
    return ctx


# ---------- input loop ----------

def handle_key(ctx, actor, code, value):
    if value == 2:  # auto-repeat, ignore
        return
    slot = SLOTS.get(code)
    app = ctx.app
    if code == KEY_MUTE:
        if value == 1:
            ctx.pressed = True
            ctx.press_deadline = time.monotonic() + PRESS_GRACE
        else:
            ctx.pressed = False
        return
    if slot is None or value != 1:
        return
    if slot in ("press_rotate_left", "press_rotate_right") and ctx.press_deadline:
        ctx.press_deadline = None  # hold+rotate: cancel the regular press action
    try:
        act = resolve_actions(ctx.cfg, app)[slot]
    except KeyError:
        act = {"type": "noop"}
    exec_action(actor, slot, act, app, ctx.args.dry_run)


def open_device(path, grab):
    dev = InputDevice(path)
    if grab:
        dev.grab()  # EVIOCGRAB: only the daemon receives knob events
        log.info("grab: %s (%s)", path, dev.name)
    else:
        log.info("without grab: %s (%s)", path, dev.name)
    return dev


def main_loop(ctx, actor, keyboard_path):
    dev = None
    pressed = False
    ctx.pressed = False
    ctx.press_deadline = None
    lock = threading.Lock()

    def focus_loop():
        while not stop.is_set():
            ctx.config_mtime = maybe_reload(ctx, actor)
            cls = get_active_class()
            if cls and cls != ctx.app:
                with lock:
                    ctx.app = cls
                    start = None  # LED update below, outside the lock
                on_profile_change(ctx, cls, ctx.args.dry_run)
            elif cls is None and ctx.app is not None:
                with lock:
                    ctx.app = None
                on_profile_change(ctx, None, ctx.args.dry_run)
            stop.wait(POLL_MS / 1000)

    t = threading.Thread(target=focus_loop, name="focus", daemon=True)
    t.start()

    try:
        while not stop.is_set():
            if dev is None:
                path = keyboard_path if keyboard_path else find_keyboard()
                if path is None:
                    log.warning("knob not found — retrying in %ss", RETRY_S)
                    stop.wait(RETRY_S)
                    continue
                try:
                    dev = open_device(path, not (ctx.args.dry_run or ctx.args.no_grab))
                except OSError as e:
                    log.warning("opening %s failed: %s — retrying", path, e)
                    stop.wait(RETRY_S)
                    continue
            timeout = 0.2
            if ctx.press_deadline is not None:
                timeout = min(timeout, max(0.0, ctx.press_deadline - time.monotonic()))
            try:
                r, _, _ = select.select([dev.fd], [], [], timeout)
            except OSError:
                # fd dead (knob unplugged) — close and let the loop reconnect
                try:
                    dev.close()
                except OSError:
                    pass
                dev = None
                continue
            if r:
                try:
                    # dev.read() is a generator: the fd is read lazily during
                    # iteration — try must cover the loop, not just generator creation
                    for e in dev.read():
                        if e.type == ecodes.EV_KEY:
                            handle_key(ctx, actor, e.code, e.value)
                except OSError:
                    try:
                        dev.close()
                    except OSError:
                        pass
                    dev = None
                    continue
            if ctx.press_deadline is not None and time.monotonic() >= ctx.press_deadline:
                ctx.press_deadline = None
                act = resolve_actions(ctx.cfg, ctx.app)["press"]
                exec_action(actor, "press", act, ctx.app, ctx.args.dry_run)
        return 0
    finally:
        if dev is not None:
            try:
                if not ctx.args.dry_run:
                    dev.ungrab()
            except OSError:
                pass
            dev.close()


def maybe_reload(ctx, actor):
    """Reload the config when the file changes (so GUI edits apply immediately)."""
    try:
        m = Path(ctx.config_path).stat().st_mtime
    except OSError:
        return ctx.config_mtime
    if m == ctx.config_mtime:
        return m
    ctx.config_mtime = m
    try:
        new = load_config(ctx.config_path)
    except Exception as e:
        log.warning("config reload failed: %s", e)
        return m
    ctx.cfg = new
    actor.rebind(required_keycodes(new))
    log.info("config reloaded: %s", ctx.config_path)
    on_profile_change(ctx, ctx.app, ctx.args.dry_run)
    return m


def on_profile_change(ctx, app, dry_run):
    """Set the LED per profile (only when the LED channel exists / cabled)."""
    is_app = app is not None and any(
        c in ctx.cfg["apps"] for c in (app, app.lower()))
    if dry_run:
        log.info("profile: %-16s -> %s", app or "(none)",
                 "app" if is_app else "global")
        return
    if ctx.led is None:
        return
    if is_app:
        ctx.led.set_mode(LED_MODE_APP)   # rainbow = active app profile
    else:
        ctx.led.set_mode(LED_MODE_GLOBAL)  # green = global/default


# ---------- CLI ----------

def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", default=None, help="path to app-mapping.json (default: %(default)s)")
    p.add_argument("--device", default=None, help="evdev knob path (default: auto-detect)")
    p.add_argument("--poll-ms", type=int, default=POLL_MS, help="focus check interval (ms)")
    p.add_argument("--dry-run", action="store_true", help="print actions without executing/grabbing/LED")
    p.add_argument("--no-grab", action="store_true", help="do not EVIOCGRAB (events still reach Hyprland)")
    p.add_argument("--no-led", action="store_true", help="disable LED synchronization")
    p.add_argument("--list-devices", action="store_true", help="print knob + LED devices then exit")
    p.add_argument("--check-config", action="store_true", help="validate the config then exit")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s",
                        datefmt="%H:%M:%S")
    if args.list_devices:
        print("evdev knob:")
        print("  ", find_keyboard() or "(not found)")
        print("interface hidraw vendor 0xFF00:")
        for path, vendor, product in hidraw_vendor_paths():
            mark = " <-- LED" if (vendor, product) == VID_PID_CABLE else ""
            print(f"   {path}  {vendor:04x}:{product:04x}{mark}")
        print("uinput:", "/dev/uinput" if os.path.exists("/dev/uinput") else "MISSING")
        return 0

    cfg_path = Path(args.config) if args.config else default_config_path()
    cfg = load_config(cfg_path)
    log.info("config: %s (%d app)", cfg_path, len(cfg["apps"]))
    errs = check_config(cfg)
    for e in errs:
        log.warning("config: %s", e)
    if args.check_config:
        print(f"{cfg_path}: {'OK' if not errs else '%d WARNINGS' % len(errs)}")
        return 0

    keys = required_keycodes(cfg)
    if args.no_grab:
        log.warning("--no-grab: knob events are still forwarded to Hyprland")

    actor = Actor(keys)
    ctx = make_ctx(cfg, args)
    ctx.config_path = str(cfg_path)
    try:
        ctx.config_mtime = cfg_path.stat().st_mtime
    except OSError:
        ctx.config_mtime = None

    def shutdown(signum, frame):
        log.info("received signal %d — stopping", signum)
        stop.set()
        if ctx.led is not None:
            ctx.led.set_mode(LED_MODE_OFF)
            ctx.led.close()
        actor.close()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    return main_loop(ctx, actor, args.device)


if __name__ == "__main__":
    sys.exit(main())