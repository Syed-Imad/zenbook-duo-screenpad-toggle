# Roadmap: other Zenbook Duo (UX8406MA) features to get working on Linux

What's already done is in [KEYBOARD_AND_FN_KEYS.md](KEYBOARD_AND_FN_KEYS.md) and the
README (ScreenPad auto-toggle, keyboard backlight, Fn row, F8/F11/F12).

This page lists what's left. Each item says what was **checked on a real UX8406MA**
(Ubuntu 26.04, kernel 7.0, GNOME 50) and what is only a guess. Nothing here is
implemented yet.

Legend: ✅ already works · 🔧 looks doable · ❓ unclear / needs investigation · ❌ blocked

## Power and battery

| Feature | Status | Notes |
|---|---|---|
| **Battery charge limit** (e.g. stop at 80%) | 🔧 | `/sys/class/power_supply/BAT0/charge_control_end_threshold` exists and reads `100`. Writing it needs root, so it wants a small systemd service or udev rule to set it at boot. Worth doing if the laptop is often plugged in. |
| **Performance modes** | ✅ | `power-profiles-daemon` offers power-saver / balanced / performance. Not yet bound to a key. |
| **Thermal / fan policy** | ❓ | `asus-nb-wmi` exposes `throttle_thermal_policy` (currently `0`). Haven't tested what the other values do. |
| **ASUS firmware settings** (`asus-armoury`) | ❓ | Driver is loaded and `/sys/class/firmware-attributes/asus-armoury` exists, but only `pending_reboot` showed up in a quick look. Need to check whether power-limit attributes are exposed. |
| **Sleep / battery drain** | ❓ | Only `s2idle` is active (`deep` is listed as available). Modern-standby drain is a common complaint; measure overnight drain before changing anything. |

## Screens and sensors

| Feature | Status | Notes |
|---|---|---|
| **Touchscreen on the bottom screen** | ❌ | Both panels have byte-identical EDIDs, so GNOME sends all touch to the first screen. Only fix found is a boot-time EDID override. See section 8 of KEYBOARD_AND_FN_KEYS.md. |
| **Ambient-light auto-brightness** | 🔧 | An ambient light sensor (`als`) is present via IIO, and GNOME's `ambient-enabled` setting is currently `false`. May just need enabling; check it works with two screens. |
| **Auto-rotate** | ❓ | Accelerometer (`accel_3d`) and `iio-sensor-proxy` are running. Not tested in tablet/tent poses, or what the second screen does. |
| **Hinge-angle awareness** | 🔧 | A `hinge` IIO sensor exists. Could drive posture-based behaviour (laptop / desk / tent / flat) alongside the dock detection. |
| **Dual-screen gestures** (ScreenXpert-style three-finger swipe to move windows) | 🔧 | Windows-only on ASUS. F8 already moves a window; a touchpad or touch gesture could do the same. |
| **On-screen keyboard on the bottom screen** when the keyboard is detached | 🔧 | GNOME has one; the open question is making it appear on the bottom screen only. |

## Keyboard

| Feature | Status | Notes |
|---|---|---|
| **Backlight idle timeout** (auto-off after N seconds) | 🔧 | Simple extension of `duo-keys-daemon.py`. |
| **Keyboard battery level** | 🔧 | Over Bluetooth the keyboard advertises a Battery Service (reports a percentage). Not yet shown in the desktop. |
| **Fn-lock** (swap F-row between media keys and F1–F12) | ❓ | Behaviour after the ASUS handshake is "media keys first, Fn gives F1–F12". Not tested whether Fn+Esc toggles it. |
| **Camera key (F10)** | ❌ | F10 is the Bluetooth key on this keyboard, and no code reaches Linux. A camera toggle would need a different shortcut. |
| **Kernel support** | 🔧 | The proper fix for the Fn row is adding `0b05:1b2c` / `0b05:1b2d` to the kernel's `hid-asus` driver. A small upstream patch, which would make the daemon unnecessary for most keys. |

## Pen and input

| Feature | Status | Notes |
|---|---|---|
| **Stylus (pressure, buttons)** | ❓ | Both touch controllers expose a "Stylus" input device and a battery node. Not tested with an actual ASUS Pen. |
| **Pen battery** | ❓ | `hid-...-battery` power-supply entries exist for both digitizers. |

## Hardware that may simply not be there

| Feature | Status | Notes |
|---|---|---|
| **Fingerprint reader** | ❓ | `fprintd` runs but finds no device, and nothing fingerprint-like appears in `lsusb`. Check the spec for this exact SKU before spending time. |
| **IR camera (face login)** | ❓ | Only one UVC webcam is visible. Probably absent or not exposed. |

## AI and misc

| Feature | Status | Notes |
|---|---|---|
| **Intel NPU** | 🔧 | A Meteor Lake NPU is present and `/dev/accel/accel0` exists. Usable with OpenVINO; nothing set up. |
| **Airplane-mode key** | ❓ | `asus-wlan` and `asus-bluetooth` rfkill switches exist. Haven't found out which key (if any) drives them. |
| **F7 display-mode key** | ✅ | Already works through GNOME / ASUS WMI. |
| **MyASUS-only features** (fan curves, ScreenXpert, etc.) | ❌ | Windows software; some parts can be rebuilt, not ported. |

## Suggested order

1. Battery charge limit (biggest practical win, small).
2. Ambient-light auto-brightness and a quick sleep/battery-drain measurement.
3. Backlight idle timeout and keyboard battery in the desktop.
4. Upstream `hid-asus` patch for the keyboard IDs.
5. Revisit the touchscreen only if the boot-level EDID route becomes acceptable.
