# ANTICATER VK-01 protocol

English | [Bahasa Indonesia](device-protocol.id.md)

A summary of the community reverse-engineering findings, consolidated for the
Linux port. Sources: [x0rloser/anticater_vk01](https://github.com/x0rloser/anticater_vk01),
[zackwag/anticater-web](https://github.com/zackwag/anticater-web) (verified
against real fixture bytes, runs on Linux via WebHID),
[ciiiii/knobctl](https://github.com/ciiiii/knobctl) (CH57x variant, different layout),
[zerni/ha-ble-knob](https://github.com/zerni/ha-ble-knob).

## Identity per transport

| Transport | VID:PID | Notes |
|---|---|---|
| Dongle (2.4 GHz USB) | `0x514C:0x4155` (verified) | 1 input-only HID interface — no config/LED channel |
| Cable (USB) | `0x514C:0x8850` (community documentation) | 2 HID interfaces: vendor 0xFF00 + keyboard |
| Bluetooth (BLE) | spoofs `0x05ac:0x022c` (Apple) | this is why the macOS app hardcodes an Apple ID |

Verified dongle serial: `EB6012112xxxx` — the same prefix as
[x0rloser](https://github.com/x0rloser/anticater_vk01)'s capture. On Linux,
match on **vendor `0x514C`** (LiQi Technology = LQKJ, owner of the ANTICATER
brand; app bundle `COM.LQKJ.KEYBOARD.ANTICATER`) — product ids differ between
units/receivers (`0x8850`, `0x4155`, …). Do not match the Apple VID
(collides with genuine Apple hardware).

## USB structure

**Cable / device plugged in directly** (community documentation, x0rloser):

```
Interface 0 — vendor HID: usage page 0xFF00, usage 0x01, report id 0x03,
              64-byte IN + 64-byte OUT.  -> configuration & LED channel
Interface 1 — keyboard HID: report id 0x01/0x02/0x04/0x05.
              -> input events (knob gestures)
```

**2.4 GHz dongle (verified on hardware, VID:PID `514c:4155`)**: only one
keyboard/mouse/consumer HID interface (report id 0x01/0x02/0x04/0x05),
1 interrupt IN endpoint. No vendor interface, no OUT endpoint →
**the dongle has no config/LED channel**; `fb/fd/fe/fa` commands only work
when the device is plugged in via cable (or BLE). Full gesture input is still
present through the dongle: 2 evdev nodes — `… Keyboard` (keycodes
113-115/224-225) and `… Mouse`.

Access to the vendor interface is **exclusive**: only one program may hold it
(close the official app / anticater-web while the daemon runs). LED mode
persists in device memory; if the device "hangs" and refuses commands →
unplug and plug back in.

## Gestures (factory default, evdev events)

| Gesture | Consumer usage | evdev key |
|---|---|---|
| Rotate left | VolumeDecrement (0xEA) | `KEY_VOLUMEDOWN` (114) |
| Rotate right | VolumeIncrement (0xE9) | `KEY_VOLUMEUP` (115) |
| Press | Mute (0xE2) | `KEY_MUTE` (113) |
| Press + rotate left | BrightnessDown (0x70) | `KEY_BRIGHTNESSDOWN` (224) |
| Press + rotate right | BrightnessUp (0x6F) | `KEY_BRIGHTNESSUP` (225) |

Note: in BLE mode these codes arrive as HID over GATT events — evdev still
works (proven by ha-ble-knob). Lag: the device sleeps aggressively, ~1 second
to reconnect; the first click can be swallowed — hardware behavior.

## Message format (vk01/WebHID variant — probe default)

> ⚠️ Not the variant of this test unit (see the knobctl section — verified).
> Kept for community reference/captures & older firmware units.

All messages: report id `0x03` + 64-byte payload. On the hidraw side, writes
and reads include the report id byte (65 bytes on the bus).

```text
init           : fb fb fb            (send first; without this the device doesn't respond)
                -> 64-byte response (session info; full hexdump in the probe)
save/finish    : fd fe ff            (after writing a binding)
bind           : fd <slot> <layer> <type> [flag-mouse] <len> 00 00 <code-low> 00 00 00 <code-high>
                slot: 2=rot left, 3=press, 4=rot right, 5=rot left+held, 6=rot right+held
                type: 1=keyboard, 2=media, 3=mouse (does not work on the VK-01 rotary unit)
                layer: 1..3 (device has 3 layers; VK-01 firmware usually uses only 1)
LED write       : 3 packets: fe b0 <idx 0..2> <mode if idx=0, else 00> + 18 bytes (6 RGB colors)
                mode: 0=off 1=red 2=green 3=custom 6 LEDs 4=rainbow CW 5=rainbow CCW
                (no finish — per anticater-web)
LED query       : fa b0 00  ->  fa <mode> <6x RGB>
Layer query     : fa 19 00 <layer>  ->  25 packets, one per key slot
```

## Message format (knobctl/CH57x variant — VERIFIED on this unit)

The test cabled unit (`514c:8850`, serial `…042302`) answers init with
`03 fb 00 01` → **CH57x/knobctl firmware** (not vk01/WebHID). The grammar
below was verified live on hardware on 2026-11-27; source [ciiiii/knobctl]
(https://github.com/ciiiii/knobctl) `docs/protocol.md`.

```text
init        : fb fb fb 01          -> fb 00 01   (3-byte fb fb fb is also accepted)
rgb mode    : fe b0 <layer+1> 08 00 00 00 00 00 01 00 <0x50+mode>  + finish fd fe ff
bind        : fd <key_id> <layer+1> <kind> 00 00 00 00 00 <count> <payload>  + finish + fd fe ff
latency     : fd 00 <layer+1> 05 <ms16 LE>       + finish
read query  : fa 0f 03 <layer+1>   -> 03 fa <key_id> <layer+1> <kind> 00x5 <count> <payload>
              (this unit also answers the vk01-format fa 19 00 <layer> — 25 packets)
```

key_id: button n = n+1; knob: ccw=16 (0x10), press=17 (0x11), cw=18 (0x12);
slots 19..24 = press+rotate (readable, not settable). ids 1..15 = default
phantom keyboard keys on the knob-only unit (not the knob).

kind: 1=keyboard (`<count>` × `<mod> <hid-code>` 2 bytes), 2=media
(`<count>=02` + 16-bit LE usage), 3=mouse (`<count>=01` + `<mod> <buttons> <dx> <dy> <wheel>`).

### Verified LED modes (write-only, NO custom color payload)

| `0x50+` | mode | Display (visual test) |
|---|---|---|
| 0x50 | 0 | off |
| 0x51 | 1 | white |
| 0x52 | 2 | green |
| 0x53 | 3 | multicolor (effect; colors are stored) |
| 0x54 | 4 | rainbow |
| 0x55 | 5 | rainbow (other direction) |

Mode 6 = no effect. **There is no per-LED RGB channel** — the daemon's LED
status is limited to the effects above. `--variant knobctl` in the probe uses
this format.

## Battery — INVESTIGATION STATUS

- **USB dongle**: **impossible** — input-only, no extra HID channel.
- **USB cable**: **tested negative** — a 30 s `--sniff` idle on the vendor
  interface = zero periodic packets; no battery usage page; the protocol is
  write-only with no battery opcode.
- **BLE**: not yet tested — almost certainly present via the GATT Battery
  Service (0x180F) → `upower -d` while in BLE mode.
- Design fallback if it can't be found: the LED ring serves as an app-state /
  connection notification (not battery percentage).

## References

- https://github.com/x0rloser/anticater_vk01 — Python RE, query & LED
- https://github.com/zackwag/anticater-web — WebHID configurator (Linux/Chromium), full protocol in `protocol.js`
- https://github.com/ciiiii/knobctl — CH57x variant, `docs/protocol.md`
- https://github.com/zerni/ha-ble-knob — BLE input on Linux (evdev), default keycodes
- https://github.com/frostvalley-hussey/vk01-anticater — macOS daemon, per-app layer concept
- https://github.com/dreamug/anticater-knob-control — the original (macOS) project that was ported
