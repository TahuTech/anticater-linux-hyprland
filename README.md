# anticater-linux-hyprland

English | [Bahasa Indonesia](README.id.md)

Control the **ANTICATER VK-01** knob on Linux (target: CachyOS + Hyprland):
HID probes, protocol documentation, and a per-app action remapping daemon.

Linux port of [dreamug/anticater-knob-control](https://github.com/dreamug/anticater-knob-control)
(macOS/Swift). The device has already been reverse-engineered by the community
([x0rloser](https://github.com/x0rloser/anticater_vk01),
[zackwag](https://github.com/zackwag/anticater-web),
[knobctl](https://github.com/ciiiii/knobctl)) — we build on those findings
instead of reverse-engineering it again.

## Status

| Component | Status |
|---|---|
| Input probe (evdev) | ✅ verified on hardware (cable `514c:8850`) |
| Config/LED probe (hidraw) | ✅ verified — CH57x/knobctl variant |
| Protocol (binding + LED) | ✅ documented — `docs/device-protocol.md` |
| Per-app daemon (evdev → hyprctl → uinput/shell) | ✅ verified live (grab, profiles, actions, press+rotate) |
| GUI (config editor + daemon control, local web) | ✅ ready — `gui/anticater-gui.py` |
| USB battery channel | ❌ input-only dongle; cable: 30 s sniff = zero packets. BLE: untested (`upower -d`) |
| Packaging (PKGBUILD) | ✅ ready — `packaging/PKGBUILD` (AUR: `anticater-linux-hyprland-git`; manual submit) |

## Per-app daemon — `daemon/anticaterd.py`

```
knob (evdev, exclusive grab) → gesture → WM_CLASS profile → action
hyprctl -j activewindow      → class → app-mapping.json → key/shortcut/mouse/scroll/command
LED ring (when cabled): green = global profile, rainbow = app profile; off when daemon stops
```

- **Input**: auto-detects the evdev `514c` + Keyboard device (`--device` to
  force a path); exclusive `EVIOCGRAB` — knob events no longer reach
  Hyprland/system.
- **Actions**: input synthesis via **uinput** (python-evdev, no ydotool):
  `key` = single key/media key, `shortcut` = combination, `mouse` = click,
  `scroll` = wheel, `command` = shell argv. `noop` = ignore.
  Clicks/scrolls automatically move the pointer to the center of the active
  window and then restore it — gestures always hit the focused app, not the
  app under the cursor (via `hyprctl cursorpos` + `hl.dsp.cursor.move`).

  > **Hyprland ≥ 0.55 note** (verified on 0.57.2, CachyOS): button & axis
  > events from synthetic devices (uinput) are **not delivered to
  > applications** (compositor regression, see hyprwm/Hyprland #15423 —
  > motion & keys still work). For scrolling in app profiles, use `key`
  > PageUp/PageDown instead of `scroll`; `mouse`/`scroll` remain supported
  > for other environments (X11, older Hyprland).
- **Profiles**: `apps[WM_CLASS]` → `apps[wmclass.lower()]` → `global`.
  `kitty`, `brave-browser`, `code` (VS Code), etc — keys are arbitrary.
- **Press+rotate**: the `press` action is delayed 180 ms; if rotation arrives
  while the knob is held, only `press_rotate_*` actions run (no duplicate
  `press`).
- **LED**: write-only + effects only (see docs); only works when cabled.
- **Shutdown**: SIGINT/SIGTERM → ungrab + LED off.

### Run

```bash
# prerequisites: the udev rule below + user in the `input` group + python-evdev
sudo pacman -S python-evdev

python3 daemon/anticaterd.py --check-config   # validate config
python3 daemon/anticaterd.py --list-devices   # knob node + LED channel
python3 daemon/anticaterd.py --dry-run        # test without grabbing/executing
python3 daemon/anticaterd.py                  # run (grab + execute)
```

Autostart in Hyprland (`hyprland.conf`):

```text
exec-once = python3 /path/to/anticater-linux-hyprland/daemon/anticaterd.py
```

Config is looked up in order: `$ANTICATER_CONFIG` → `~/.config/anticater/app-mapping.json`
→ `/etc/anticater/app-mapping.json` (default when installed via package) → `config/app-mapping.json`
(repo). Use `--config` for a custom path.

### Config format — `config/app-mapping.json`

Compatible with the macOS project [dreamug/anticater-knob-control]
(https://github.com/dreamug/anticater-knob-control) `config/app-mapping.json`;
differences: **app keys are WM_CLASS** (not bundle-id), and `command` actions
use argv arrays (not shell strings).

```jsonc
{
  "global": {
    "rotate_left":        { "type": "key",      "keys": ["volume_down"] },
    "rotate_right":       { "type": "key",      "keys": ["volume_up"] },
    "press":              { "type": "key",      "keys": ["play_pause"] },
    "press_rotate_left":  { "type": "key",      "keys": ["previous_track"] },
    "press_rotate_right": { "type": "key",      "keys": ["next_track"] }
  },
  "apps": {
    "brave-browser": {
      "rotate_left":       { "type": "shortcut", "keys": ["control", "shift", "tab"] },
      "rotate_right":      { "type": "shortcut", "keys": ["control", "tab"] },
      "press":             { "type": "shortcut", "keys": ["control", "r"] },
      "press_rotate_left": { "type": "shortcut", "keys": ["control", "left"] },
      "press_rotate_right":{ "type": "shortcut", "keys": ["control", "right"] }
    },
    "Spotify": {
      "rotate_left":       { "type": "key", "keys": ["pageup"] },
      "rotate_right":      { "type": "key", "keys": ["pagedown"] }
    }
  }
}
```

- Slots: `rotate_left`, `rotate_right`, `press`, `press_rotate_left`, `press_rotate_right`.
- Types: `key`/`shortcut` (key names: `control`, `shift`, `alt`, `command`,
  letters/digits, `f1..f12`, `tab`, `return`, media `volume_up`/`volume_down`/
  `play_pause`/`next_track`/`previous_track`, etc — check with `--check-config`),
  `mouse` (`keys: ["left"|"right"|"middle"]`), `scroll` (`keys: ["up"|"down"|"left"|"right"]`),
  `command` (`keys`: argv array, e.g. `["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "5%+"]`),
  `noop`.
- `description` is free-form, used in logs/GUI.

## GUI — `gui/anticater-gui.py`

An `app-mapping.json` editor plus daemon control in one local web interface
(no extra dependencies; key validation is borrowed from the daemon):

```bash
python3 gui/anticater-gui.py --open     # open http://127.0.0.1:8099 in the browser
python3 gui/anticater-gui.py --config ~/.config/anticater/app-mapping.json
```

Features:

- Edit the 5 gesture slots per profile (global & per WM_CLASS); atomic saves
  (temp + rename); the daemon **hot-reloads** — edits take effect without a restart
- Ready-made templates: Browser, Coding, Media, Design, Clipboard
- Add an app from the active window's WM_CLASS list (`hyprctl clients`) or manually
- Start/stop the daemon plus a live log; active-window focus badge
- `command` actions are written as argv strings (split with `shlex` on save)
- When the GUI closes, the daemon started by it is stopped as well
  (daemons started separately are left alone)

## Probes

```bash
# input probe (requires python-evdev)
python3 probes/probe_evdev.py --list
python3 probes/probe_evdev.py

# config/LED probe (device MUST be CABLE-CONNECTED — the dongle is input-only)
python3 probes/probe_hidraw.py --list
python3 probes/probe_hidraw.py --query-led
python3 probes/probe_hidraw.py --set-led 2 --variant knobctl
python3 probes/probe_hidraw.py --sniff 120
```

Detailed commands: `probes/README.md`.

## Layout

```text
daemon/
  anticaterd.py          per-app daemon: evdev+EVIOCGRAB → hyprctl → uinput/shell actions + status LED
config/
  app-mapping.json       default config (format compatible with the macOS repo)
gui/
  anticater-gui.py       local web editor + daemon control (stdlib)
probes/
  probe_evdev.py         input: knob gestures via evdev
  probe_hidraw.py        config: LED, query, battery sniff, binding
docs/
  device-protocol.md     consolidated HID protocol (vk01 & knobctl variants — CH57x verified)
rules/
  60-anticater.rules     udev: hidraw + input access without sudo
```

## Credits

- [dreamug/anticater-knob-control](https://github.com/dreamug/anticater-knob-control) — original project
- [x0rloser/anticater_vk01](https://github.com/x0rloser/anticater_vk01) — read/LED reverse engineering
- [zackwag/anticater-web](https://github.com/zackwag/anticater-web) — full WebHID protocol
- [ciiiii/knobctl](https://github.com/ciiiii/knobctl) — CH57x protocol variant
- [zerni/ha-ble-knob](https://github.com/zerni/ha-ble-knob) — Linux BLE input
- [frostvalley-hussey/vk01-anticater](https://github.com/frostvalley-hussey/vk01-anticater) — macOS per-app daemon
