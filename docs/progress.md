# Progress — anticater-linux-hyprland

English | [Bahasa Indonesia](progress.id.md)

Last status: 2026-11-28. A snapshot so the next session can continue without losing context.

> **Session 2026-11-28 — wheel root cause found & fixed.** It wasn't "Hyprland
> discards axis events from synthetic devices": **absolute warp (`hl.dsp.cursor.move`)
> kills the next axis event** from the uinput device (measured, raw control
> DROPS right after the warp). One small relative motion from the same device
> restores it. Fix: `Actor.nudge()` before the action, warp skipped when the
> pointer is already in the focused window, `BTN_LEFT/RIGHT/MIDDLE` registered
> on uinput (previously clicks from `mouse` actions were dropped by the kernel),
> and `REL_WHEEL` direction corrected (old map inverted). Verified end-to-end
> on a GTK client; **live daemon restarted 12:26:47 (pid 1857029, new code,
> grab `/dev/input/event5` OK)**; **verified in Brave with the original config**
> via a fake knob (`/tmp/uji3/knob_brave.py`): daemon log
> `rotate_right brave-browser -> scroll ['up']` / `rotate_left -> scroll ['down']`,
> and page content scrolled properly and returned exactly (screenshot `grim`).
> **PHYSICAL knob rotation confirmed by the owner 2026-11-28 12:31** — scrolling
> in Brave works (live daemon log `rotate_left/right brave-browser -> scroll
> ['down'/'up']`). Fix done & active.

> **0.57.2-2.1 test done (from the office, no knob)** — synthetic wheel still
> DROPS (same as 0.57.2-2). PageUp/PageDown workaround kept; Spotify profile
> unchanged. Details: see "Wheel test probe" + Pending #2.
> **(Already explained 2026-11-28: the cause is the post-warp penalty.)**

> **Home session 2026-11-27**: `sequence` action type (office) tested across
> 8 cases — 2 bugs fixed (dry-run didn't descend into steps; a non-dict step
> could crash with `AttributeError`). Daemon restarted with new code (knob grab
> OK). GUI smoke HTTP 200; `makepkg -f` OK. Details in the Done table.

## Done ✅

| Item | Detail |
|---|---|
| Phase 1 — pointer & focus | Scroll/mouse actions aimed at the center of the focused window (`hl.dsp.cursor.move` absolute + `focus_center`); Spotify profile. `626ce38` |
| Phase 2 — Spotify scroll | Root cause of the **old version** (2026-11-28 correction: not the compositor dropping axis, but the post-warp penalty — see the "Wheel root cause" row). Workaround at the time: Spotify profile → `key` `pageup`/`pagedown` (user-verified). `c021cc1` |
| Packaging | `packaging/PKGBUILD` (AUR `anticater-linux-hyprland-git`), verified with `makepkg -f`. Daemon: config is also looked up in `/etc/anticater/app-mapping.json`. `4a2ebb3` |
| Autostart | `exec-once` added to `~/.config/hypr/custom.lua` (ML4W, **outside the repo**): `hl.on("hyprland.start")` → run the daemon. Effective on the next login |
| Hyprland repro | Draft per the `bugs-input` template (manual post, see Pending). `d927ebc` |
| Unplug/replug resilience | **Fix 1 (0c1f4c0) NOT enough** — found 2026-11-27: evdev `dev.read()` returns a *generator*; the fd is read lazily during iteration, outside the guard. The `OSError No such device` crash still happened when the knob was unplugged. **Fix 2 (this commit)**: iteration wrapped in `try/except OSError` → reconnect. Tested: the daemon stays alive without the device (loop "knob not found") |
| Wheel test probe | `probes/probe_synthetic_input.py` — one-shot, no knob (uinput injection): verdict wheel ARRIVES/DROPS (exit 0/1). 3× on 0.57.2 + 1× on **0.57.2-2.1** (2026-11-27, from the office): wheel DROPS consistently |
| `sequence` action type | Daemon: steps `key`/`shortcut`/`mouse`/`scroll`/`command` in order (e6381b3, office). Tested 8 cases (2026-11-27): validation, nested sequence rejected, unknown key/type, dry-run order per step, mock execution in order, broken step safe. Fix: dry-run descends into steps + guard for non-dict steps (previously crashed). This commit |
| Daemon restart | Old-code instance (881157) killed; new code running 2026-11-27: config 3 apps OK, uinput ready, grab `/dev/input/event6` (knob) OK |
| Package build | `makepkg -f` OK (`e6381b3-1`); pkgver from `pkgver()` (git describe); `.SRCINFO` synced; build artifacts added to `.gitignore` |
| **Wheel root cause** | **Measured 2026-11-28** (`/tmp/uji3/t_persist.py`, `t_nop.py`, `probe_input.py`): absolute warp `hl.dsp.cursor.move` makes axis events (`REL_WHEEL`/`REL_HWHEEL`) sent **right after it** not accepted by the client; one relative motion from the same uinput device restores it. Both a warp with no position change (no-op) and a warp that actually moves the cursor kill the next axis. So the old diagnosis "Hyprland discards axis from synthetic devices" was off-target: what's special is the post-warp axis |
| **Wheel fix: nudge + skip warp** | `Actor.nudge()` (REL_X `+3`/`-3`, net ~0 px) called before every mouse/scroll action; `with_pointer_on_focus` skips the warp when the pointer is already inside the focused window rect, and restores the pointer position at the end so leftover motion doesn't accumulate. Verified: (a) no-warp path through the full daemon → `SCROLL` arrives; (b) warp path (pointer outside the window, raw control DROPS) → `SCROLL` + `BUTTON_PRESS` arrive, `cursorpos` back to the starting point |
| **Uinput: mouse buttons** | `Actor.MOUSE_BUTTONS` (BTN_LEFT/RIGHT/MIDDLE) are now registered on uinput too; previously `EV_KEY` only had the config keyset so `BTN_LEFT` writes from `mouse` actions were dropped by the kernel. Verified: `BUTTON_PRESS 1` reaches the client |
| **Reversed scroll direction** | Measure `/tmp/uji3/t_dir.py`: `REL_WHEEL +1` → GDK UP, `-1` → DOWN (same on Wayland & XWayland); `REL_HWHEEL +1` → LEFT on Wayland clients but RIGHT on XWayland. The old map (`up`→`-1`, `down`→`+1`) was inverted on the vertical axis → fixed. The horizontal axis is left following the evdev/X11 convention and documented (can't be correct on both backends) |
| **Brave test, original config** | `2026-11-28 12:27` `/tmp/uji3/knob_brave.py`: fake knob (different name/vendor → the owner's daemon can't grab it) → new-code daemon `--config config/app-mapping.json --device <fake knob>` → Brave focused. Log: `rotate_right brave-browser -> scroll ['up']` + `rotate_left brave-browser -> scroll ['down']`. `grim` window-area proof: after rotating right the markdown pane scrolled (earlier content shown, ±65k pixels changed), after rotating left it **returned exactly** (0.000 difference outside the cursor). Pointer diverted to the window center → scrolling went to the pane under the pointer. User focus restored to the original window (`google-chrome`, ws6). **Then confirmed by the owner with the PHYSICAL knob (2026-11-28 12:31:08–12:31:10)**: live daemon log `rotate_left brave-browser -> scroll ['down']` + `rotate_right brave-browser -> scroll ['up']` ×3, and scrolling in Brave indeed works |

## Environment (important for the next session)

- Repo: `~/Documents/Code/anticater-linux-hyprland` (`TahuTech/anticater-linux-hyprland`, main). Head: see `git log`.
- CachyOS + Hyprland **0.57.2-2.1** (update installed; build `11cbc6c`, 9 Nov 2026).
- Live config: `config/app-mapping.json` — daemon log `/tmp/anticaterd.log`; config hot-reloads automatically.
- `KEY_BY_NAME` in the daemon is **inverted** (name→code, not the reverse) — don't "fix" it.
- Commit: `git -c user.name="tahutech" -c user.email="tahutech@users.noreply.github.com" commit -m …` then `git push`. Sudo forbidden (user password).
- `gh` authenticated (TahuTech) — for reading/posting on GitHub.
- Hyprland config = Lua (`hyprland.lua`, ML4W), custom point = `custom.lua`.

## Pending / Next Steps

1. ~~**Re-post the Hyprland discussion**~~ **SENT** — https://github.com/hyprwm/Hyprland/discussions/17115
   (title: "Buttons and wheel event from device input never reach (motion and keys works)"),
   open, no bot comment yet (checked 2026-11-27). If it gets closed: rewrite it, don't copy-paste
   (the template forbids AI; the old draft #17114 still exists, 2 comments — likely bot closure).
   Material: `docs/hyprland-repro-0.57-synthetic-input.md` + human-voice draft
   `docs/hyprland-repro-0.57-human-draft.md` (runtime version `hyprctl version` 2026-11-27).
2. ~~**Test `hyprland 0.57.2-2.1`**~~ **DONE** (2026-11-27, no knob): wheel
   DROPPED then → PageUp/PageDown workaround kept. **Now outdated
   2026-11-28**: the cause was the post-warp penalty, fixed & verified.
   **Owner decision**: the Spotify profile may be restored to `scroll` actions
   (`rotate_left` -> `down`, `rotate_right` -> `up`) and the `pageup`/`pagedown`
   workaround removed — not done yet, live config untouched.
3. ~~**Submit AUR**~~ **POSTPONED — no AUR account, and AUR account registration
   is currently closed** (paused by Arch; the user has no account). `.SRCINFO` + PKGBUILD
   (`r1.g6a8309b`) are ready in `packaging/`. Until registration reopens:
   **install locally** `cd packaging && makepkg -si` (no account needed; the PKGBUILD is
   verified with `makepkg -f`). After installing: change the path in `custom.lua`
   to `/usr/bin/anticaterd`. The AUR submit can follow when registration reopens
   (needs: account + SSH key `~/.ssh/id_ed25519.pub` + push).
4. **BLE battery**: `upower -d` (dongle input-only; cable zero packets — untested).
5. **Note when continuing**: the daemon currently runs the **wheel-fix code** (restart 2026-11-28
   12:26:47, pid 1857029, grab `/dev/input/event5`) — no longer crash-era code.
   2 uinput devices `anticaterd`/`anticaterd-2` were seen at one point (two instances?) —
   make sure there is only one instance when checking `pgrep -af anticaterd`.
6. Cleanup `/tmp`: already clean (checked 2026-11-27, no `/tmp/mkpkg*`/`/tmp/repro_body.md`).
7. ~~**Restart the daemon so the wheel fix is active**~~ **FULLY DONE 2026-11-28** — restart 12:26:47
   (pid 1857029, fix code, grab `/dev/input/event5`, config 4 apps) + **physical knob
   confirmed by the owner 12:31** (`rotate_left/right brave-browser -> scroll
   ['down'/'up']`, Brave scroll works). Code semantics: `up` = scroll up, `down` =
   scroll down; if a direction in the config feels inverted, just swap `keys` in
   `config/app-mapping.json` (not the code).
8. **Horizontal scroll direction**: `left`/`right` follow the evdev/X11 convention
   (`REL_HWHEEL +1` = right) so they are inverted on native Wayland clients.
   No profile uses `left`/`right` yet, so this is undecided.

## Hyprland bug references

- [hyprwm/Hyprland #15423](https://github.com/hyprwm/Hyprland/discussions/15423) — button state stuck (same family, no fix release yet).
- [hyprwm/Hyprland #15320](https://github.com/hyprwm/Hyprland/discussions/15320) — virtual device motion (fixed in #15003).
- Local facts (retested 2026-11-27, 0.57.2): **synthetic wheel (uinput REL_WHEEL) doesn't reach** XWayland clients (3× consistent); REL_X motion & keys reach; **BTN_LEFT click reaches** an unmasked listener (the old "button dropped" diagnosis was probably a false negative — masked GTK listener).
- **2026-11-28 correction** (see the "Wheel root cause" row): what drops is not synthetic-device axis in general, but **axis after an absolute warp**. `probe_synthetic_input.py` sends `warp` before injecting the wheel (line `warp(*center)`), so the "DROPS consistently" verdict was a warp-penalty symptom — not proof the compositor drops axis. Without warp, uinput wheel arrives normally.
- **The one-shot probe can't be used as a decision tool yet**: in the 2026-11-28 retest (desktop in use) the test window only recorded `ENTER_NOTIFY` — the test window isn't guaranteed topmost/focused when one of the user's fullscreen windows is active. The verification tools used for the wheel fix (all verify the active window title + cursor position): `/tmp/uji3/t_dir.py` (axis direction vs GDK), `/tmp/uji3/t_warp_daemon.py` (warp path: raw control vs daemon recipe), `/tmp/uji3/t_wheel_daemon.py` (full daemon pipeline with a fake knob: config → grab → gesture → uinput → client).
- **GTK trap on 0.57.2** — the old claim "`Gtk.Widget.add_events` (mask) disables ALL events" was **not reconfirmed 2026-11-28**: a masked listener on a **fullscreen + focused** window receives `SCROLL`/`BUTTON_PRESS` on both the Wayland and X11 backends (`/tmp/uji3/t_dir.py`, `t_wheel_daemon.py`, `t_warp_daemon.py`). What made the listener "blind" in the retest was the test window not being topmost (the user's fullscreen window was focused), not the mask. Gdk event names still use underscores (`ENTER_NOTIFY`, `KEY_PRESS`, `BUTTON_PRESS`, `SCROLL`).
- `hyprctl dispatch hl.dsp.cursor.move({…})` returns 'ok' and really moves the cursor (check `hyprctl cursorpos`); `hl.dsp.focus` moves focus + activates.
