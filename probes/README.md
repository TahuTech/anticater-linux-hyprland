# Probes

English | [Bahasa Indonesia](README.id.md)

Two probes for verifying the device on real hardware (dongle / cable / BLE).

## `probe_evdev.py` — input (gestures)

```bash
sudo pacman -S python-evdev          # the only dependency
python3 probe_evdev.py --list        # detect the ANTICATER device
python3 probe_evdev.py               # watch gesture events (Ctrl-C to stop)
python3 probe_evdev.py --duration 30
```

What it verifies: the factory default keycodes — 114/115 (rotate), 113 (press),
224/225 (press+rotate). Paste the `--list` output and the event summary into an
issue if anything looks off.

## `probe_hidraw.py` — configuration & LED (zero dependencies)

```bash
python3 probe_hidraw.py --list                          # detect the vendor interface
python3 probe_hidraw.py --query-led                     # read LED mode + colors
python3 probe_hidraw.py --set-led 3 --color ff0000      # mode 3, all LEDs red
python3 probe_hidraw.py --set-led 3 --colors ff0000,00ff00,0000ff,ffffff,ff00ff,00ffff
python3 probe_hidraw.py --set-led 1 --variant knobctl   # alternate format (CH57x)
python3 probe_hidraw.py --blink ff0000 --blink-ms 500 --times 8
python3 probe_hidraw.py --sniff 120                     # look for periodic reports (battery?)
python3 probe_hidraw.py --query-layer 1                 # read bindings stored in device memory
python3 probe_hidraw.py --probe-battery                 # speculative query opcode
python3 probe_hidraw.py --hexdump                       # report descriptor
```

### On-device verification checklist

Actual status (verified 2026-11-27 on the dongle):

- Dongle `514c:4155` = **input-only** keyboard interface (no 0xFF00).
  Gesture input works; config/LED **cannot** go through the dongle.
- The config/LED channel only exists when the **device is plugged in directly
  via cable** (probably VID:PID `514c:8850` + vendor interface 0xFF00 — not
  yet verified on hardware).

Test order:

1. `probe_evdev.py --list` — a `514c:4155 … Keyboard` node shows up ✓
2. `probe_evdev.py` — rotate/press the knob: keycodes 113-115/224-225 appear ✓
3. Plug the device in via **cable**, then `probe_hidraw.py --list` —
   a node with `VENDOR = yes` in its column appears (descriptor `06 00 ff`) ✓
4. `--query-led` returns the mode + 6 colors ✓
5. `--set-led 3 --color <color>` changes the LED ring ✓
6. `--sniff` + rotate/press/plug-unplug: packets come in; watch for packets
   that appear periodically while idle (battery percentage candidates)
7. `--query-layer` / `--probe-battery` (experimental)

### Permissions

`/dev/hidraw*` and `/dev/input/event*` need read-write access. How:

```bash
sudo cp ../rules/60-anticater.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules && sudo udevadm trigger
sudo usermod -aG input $USER   # then log out/in
# or run the probes with sudo (temporarily)
```

### Important notes

- Only **one** program may hold the HID vendor interface. Close `anticater-web`
  / the official app before running the probes.
- LED mode persists in device memory; if the device stops responding,
  unplug and plug it back in.
- `--variant knobctl` exists because two firmware variants with the same
  VID/PID are documented with different layouts (see docs/device-protocol.md).
  The `vk01` default is the one proven to work on Linux (WebHID/Chromium).
