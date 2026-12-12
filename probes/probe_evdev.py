#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Probe input from the ANTICATER knob (dongle / Bluetooth / cable).

Requires python-evdev:
    sudo pacman -S python-evdev

Usage:
    python3 probes/probe_evdev.py --list
    python3 probes/probe_evdev.py              # attach to the first matching device
    python3 probes/probe_evdev.py --duration 30
    python3 probes/probe_evdev.py --device /dev/input/eventX

Factory default keycodes (evdev):
    rotate left     -> KEY_VOLUMEDOWN (114)
    rotate right    -> KEY_VOLUMEUP   (115)
    press           -> KEY_MUTE       (113)
    press+rot left  -> KEY_BRIGHTNESSDOWN (224)
    press+rot right -> KEY_BRIGHTNESSUP   (225)

Note: this probe is passive (no grab). The daemon uses EVIOCGRAB so events
do not leak to Hyprland / other apps.
"""

from __future__ import annotations

import argparse
import sys
import time

try:
    from evdev import InputDevice, ecodes, list_devices
except ImportError:
    sys.exit("python-evdev is not installed. Install:  sudo pacman -S python-evdev")

VENDOR_LQKJ = 0x514C    # LQKJ — dongle & cable
PRODUCT_VK01 = 0x8850
VENDOR_APPLE = 0x05AC   # Apple spoof used by BLE mode
PRODUCT_APPLE = 0x022C

EXPECTED_KEYS = {
    114: "KEY_VOLUMEDOWN     -> rotate left",
    115: "KEY_VOLUMEUP       -> rotate right",
    113: "KEY_MUTE           -> press",
    224: "KEY_BRIGHTNESSDOWN -> press + rotate left",
    225: "KEY_BRIGHTNESSUP   -> press + rotate right",
}

BUS_NAMES = {0x03: "usb", 0x05: "bluetooth", 0x06: "virtual", 0x18: "i2c"}


def match_reason(dev: InputDevice) -> str | None:
    info = dev.info
    name = (dev.name or "").lower()
    if "anticater" in name:
        return "name"
    if info.vendor == VENDOR_LQKJ:
        return f"LiQi vendor (514c:{info.product:04x})"
    if info.vendor == VENDOR_APPLE and info.product == PRODUCT_APPLE and "anticater" in name:
        return "vid:pid 05ac:022c (Apple spoof, BLE)"
    return None


def cmd_list() -> int:
    print(f"{'DEVICE':<22} {'BUS':<11} {'VID:PID':<12} {'NAME':<32} MATCH")
    found = 0
    for path in list_devices():
        try:
            dev = InputDevice(path)
        except OSError as e:
            print(f"{path:<22} (cannot open: {e})")
            continue
        info = dev.info
        reason = match_reason(dev)
        if reason:
            found += 1
        bus = BUS_NAMES.get(info.bustype, hex(info.bustype))
        print(f"{path:<22} {bus:<11} {info.vendor:04x}:{info.product:04x} "
              f"{(dev.name or '')[:32]:<32} {reason or ''}")
        dev.close()
    if found == 0:
        print("\nNo ANTICATER device detected yet.")
        print("Make sure the dongle/cable is connected, or BLE mode is paired.")
    return 0


def _key_name(code: int) -> str:
    """Modern name from ecodes. python-evdev >=1.9 returns a tuple
    (old name, alias); the alias can be None."""
    raw = ecodes.KEY.get(code, code)
    return str(raw[1] or raw[0]) if isinstance(raw, tuple) else str(raw)


def cmd_watch(args: argparse.Namespace) -> int:
    if args.device:
        device = InputDevice(args.device)
    else:
        matched = []
        for path in list_devices():
            try:
                dev = InputDevice(path)
            except OSError:
                continue
            if match_reason(dev):
                matched.append(dev)
            else:
                dev.close()
        if not matched:
            print("No ANTICATER device. Run --list first.")
            return 1
        device = matched[0]
        for extra in matched[1:]:
            extra.close()

    info = device.info
    print(f"Watching: {device.path}  name={device.name!r}  "
          f"bus={BUS_NAMES.get(info.bustype, hex(info.bustype))}  "
          f"vid:pid={info.vendor:04x}:{info.product:04x}")
    print("\nKey capabilities (factory default):")
    caps = device.capabilities(verbose=False)
    keys = {k for t, lst in caps.items() if t == ecodes.EV_KEY for k in lst}
    for code, label in sorted(EXPECTED_KEYS.items()):
        ok = "OK" if code in keys else "-"
        print(f"  [{ok:>2}] {code:<4} {label}")
    print("\nRotate/press the knob to see events. Ctrl-C to stop.")

    counts: dict[int, int] = {}
    start = time.monotonic()
    deadline = start + args.duration if args.duration else None
    try:
        for event in device.read_loop():
            if event.type != ecodes.EV_KEY or event.value != 1:
                continue
            counts[event.code] = counts.get(event.code, 0) + 1
            name = (EXPECTED_KEYS.get(event.code) or "").split(" -> ")[0] \
                or _key_name(event.code)
            print(f"[{time.monotonic() - start:7.3f}] code={event.code:<4} "
                  f"{name:<28} value={event.value}")
            if deadline and time.monotonic() >= deadline:
                break
    except KeyboardInterrupt:
        pass
    finally:
        device.close()

    print("\nSummary (keydown only):")
    for code in sorted(counts):
        hint = EXPECTED_KEYS.get(code, "")
        name = (EXPECTED_KEYS.get(code) or "").split(" -> ")[0] or _key_name(code)
        print(f"  {code:<4} {name:<28} x{counts[code]}  {hint}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list all input devices")
    ap.add_argument("--device", help="specific /dev/input/eventX")
    ap.add_argument("--duration", type=int, metavar="SECONDS",
                    help="stop automatically after N seconds")
    args = ap.parse_args()

    if args.list:
        return cmd_list()
    return cmd_watch(args)


if __name__ == "__main__":
    sys.exit(main())