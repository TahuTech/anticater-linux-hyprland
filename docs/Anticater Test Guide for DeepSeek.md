# Anticater: Test Guide for DeepSeek

English | [Bahasa Indonesia](Anticater%20Panduan%20Uji%20untuk%20DeepSeek.id.md)

Nov 27, 2026 · @Tahutech

## Context and safety rules

Anticater is a Linux daemon (`daemon/anticaterd.py`) plus a web GUI (`gui/anticater-gui.py`) for configuring a physical knob with per-app profiles (global and per `WM_CLASS`). Config lives in `config/app-mapping.json`; the system in use is Linux with Hyprland.

Rules to follow while testing:

- Do not touch, stop, or restart the owner's running daemon and GUI.
- Do not modify the original `config/app-mapping.json`. Always test with a copy of the config and a free GUI port.
- Do not fix code and do not commit. This task is only to test and report.
- Do not change the profile format.

## Status: what's done

Phases 1 through 3 are done and passed automated tests in headless Chrome, plus a manual test of one numpad key on the real device (`KEY_KP5`, code 76), which passed.

- GUI redesign: profile tabs, large knob, editor panel next to the knob, a single accent color.
- Save button fix (the failure message always appeared) and quote handling in commands.
- Visual key picker: full ANSI virtual keyboard with numpad and multimedia row, synced with the text input and the recorder.
- Daemon fixes: keys in app profiles are now registered with uinput, `mute` is accepted, right-hand modifiers (`rightctrl`, `rightshift`, `rightalt`, `rightmeta`) can be picked and recorded.

Not proven or not done yet: mouse clicks (`BTN_LEFT`, `BTN_RIGHT`, `BTN_MIDDLE`) were possibly never registered with uinput; the daemon crashes on certain manual configs; browsers other than Chrome are untested; there is no visual keyboard for the Sequence action type yet.

## Safe test preparation

1. Make sure there isn't a second daemon: run `pgrep -af anticaterd`. If the owner is still running a daemon, ask them to stop it first.
2. Make a copy of the config: `cp config/app-mapping.json ~/uji.json`.
3. Run the GUI with that copy: `python3 gui/anticater-gui.py --config ~/uji.json --open`.
4. To read events from the virtual device: `python3 -m evdev.evtest`, then pick the `anticaterd` device. Requires the `input` group or `sudo`. The device is recreated every time the config changes, so open `evtest` after saving.
5. Use `kitty` (or another terminal, adjust `WM_CLASS`) as the focused window. App profiles only activate while their window is focused.
6. When done: Ctrl+C, delete `~/uji.json`, and don't change the original config.

## Test list

All tests use the config copy from the preparation above. The result column is what's expected; record what actually happens.

| ID | Test | Steps | Expected result |
| --- | --- | --- | --- |
| U1 | Numpad in an app profile | `kitty` profile, Rotate right = `kp5` key, save, start the daemon, rotate the knob right | `evtest` shows code 76 (`KEY_KP5`), value 1 then 0 |
| U2 | Right-hand modifiers | One test per key in the app profile: `rightctrl`, `rightshift`, `rightalt`, `rightmeta` | Codes 97, 54, 100, 126 respectively, value 1 then 0 |
| U3 | Mute | Global profile, Rotate left = `mute` key, save, rotate the knob | Code 113 (`KEY_MUTE`), value 1 then 0; save is not rejected |
| U4 | Recorder | Shortcut tab, press Record, press 5 on the numpad, then `\`, then Mute | `kp5` (not `5`), `\` recorded, Mute recorded and savable |
| U5 | Mouse click (diagnosis only) | App profile, Press = left mouse click, save, press the knob, watch `evtest` | Expected: no `BTN_LEFT` (code 272) even though the daemon log writes "mouse click". Record the result, don't fix |
| U6 | Broken manual config | In the config copy, change one slot to `"type": "mouse", "keys": []`, run the daemon in a separate instance | Expected: the daemon crashes on start. Save the traceback |
| U7 | Broken manual config 2 | Slot `"type": "key"` with `"keys": null`, move the knob | Expected: the daemon crashes when the gesture is used. Save the traceback |
| U8 | GUI: save failure | Stop the GUI server then click Save; write a command with an unterminated quote | The bottom bar shows "Failed to save: ..."; the unterminated quote is rejected with an explanation |
| U9 | GUI: command quotes | Command `notify-send 'hello world'`, save, reload, edit, save again | Shown intact with one chip per argument; the saved file doesn't split arguments |
| U10 | GUI in other browsers | Repeat U8 and U9, then check the layout in Firefox and Chromium | Same functionality; no overlapping elements |
| U11 | Layout | Check at 1920x1080, 1440x900, and 1100 px width | 1920x1080 without scrolling; keyboard beside the knob from 1440 px, below it under that |
| U12 | Focus switching | With different profiles for two apps, switch focus between windows, rotate the knob in each window | The action sent follows the focused window's profile; global is used when there is no app profile |

## How to report results

For each test ID, write one short block:

- Status: PASS, FAIL, or CANNOT TEST (with the reason).
- Evidence: `evtest` output, daemon log snippet, or traceback, as much as needed.
- Deviation from the expected result, if any.

At the end, give a three-line summary: how many tests passed, how many failed, and new findings not yet listed in this document. Don't fix anything, don't commit, and don't touch the original config or daemon.
