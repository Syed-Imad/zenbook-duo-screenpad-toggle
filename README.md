# Zenbook Duo ScreenPad Auto-Toggle

Automatically turns the ASUS Zenbook Duo's second screen (the "ScreenPad")
on and off based on whether the detachable keyboard is physically docked —
on GNOME + Wayland, where the usual tools (`xrandr`, `autorandr`) don't work.

**New to the concepts here (USB device IDs, D-Bus, Wayland, GNOME's Mutter
compositor)?** Everything is explained from scratch in
**[docs/EXPLAINED.md](docs/EXPLAINED.md)**.

**Fn keys and keyboard backlight:** see [docs/KEYBOARD_AND_FN_KEYS.md](docs/KEYBOARD_AND_FN_KEYS.md).

**Want the full story of how this was built** — including the dead ends,
a data-corruption bug, and an incident that needed a logout to recover
from? See **[docs/BUILD_JOURNEY.md](docs/BUILD_JOURNEY.md)**.

This document just covers what the tool does and how to install it.

## The problem, in short

The Zenbook Duo has two screens stacked vertically. The keyboard clips on
top of the bottom screen (the ScreenPad) magnetically, physically covering
it while attached. Lift the keyboard off, and that screen is exposed and
usable. Ubuntu has no built-in concept of "the keyboard moved, so
show/hide the screen underneath it" — this project adds that.

- Keyboard **docked** → ScreenPad turns **off** (it's covered anyway)
- Keyboard **undocked** → ScreenPad turns **on** (now exposed)

## How it works (short version)

1. A background daemon (`bin/screenpad-toggle.sh`) polls for the
   keyboard's specific USB identity (`0b05:1b2c`) every 2 seconds, with
   debouncing for connector bounce during docking.
2. On a dock-state change — or if the live screen state has drifted from
   what it should be for any other reason — it calls
   `bin/apply-screenpad.py`, which talks directly to GNOME's compositor
   (Mutter) over D-Bus to apply the correct screen layout.
3. An [XDG autostart entry](autostart/screenpad-toggle.desktop) launches
   the daemon automatically on login.

Full technical detail on *why* it's built this specific way — and what
doesn't work, which is most of what makes this hard — is in
[docs/EXPLAINED.md](docs/EXPLAINED.md) and
[docs/BUILD_JOURNEY.md](docs/BUILD_JOURNEY.md).

## Files in this repo

| File | Purpose |
|---|---|
| `bin/apply-screenpad.py` | Talks to Mutter over D-Bus. `on`/`off` apply the ScreenPad layout; `status` reads back the actual live state (used for drift detection). |
| `bin/screenpad-toggle.sh` | The background daemon described above. Logs to `~/.local/state/screenpad-toggle.log`. |
| `autostart/screenpad-toggle.desktop` | XDG autostart entry — starts the daemon on login. |
| `bin/duo-keys-daemon.py` | Fn-row keys, keyboard backlight, F8/F11/F12 actions. Works docked (USB) and undocked (Bluetooth). See [docs/KEYBOARD_AND_FN_KEYS.md](docs/KEYBOARD_AND_FN_KEYS.md). |
| `bin/kbd-backlight.py` | Command-line keyboard backlight control. |
| `systemd/duo-keys.service` | User service that runs the keys daemon. |
| `udev/*.rules` | Permissions so none of this needs root at runtime. |
| `docs/KEYBOARD_AND_FN_KEYS.md` | Why the Fn row and backlight are dead on Linux, the protocol, install and what each key does. |
| `docs/ROADMAP.md` | Other Zenbook Duo features still to get working (battery limit, sensors, pen, NPU, …), with what's been verified. |
| `docs/EXPLAINED.md` | Every concept involved, explained from scratch: USB IDs, Wayland vs X11, D-Bus, Mutter's DisplayConfig API, edge- vs level-triggered systems, XDG autostart. |
| `docs/BUILD_JOURNEY.md` | The chronological story of building this, including every dead end and what each one taught. |

## Installation

```bash
git clone <this-repo-url>
cd zenbook-duo-screenpad-toggle

mkdir -p ~/.local/bin
cp bin/apply-screenpad.py bin/screenpad-toggle.sh ~/.local/bin/
chmod +x ~/.local/bin/apply-screenpad.py ~/.local/bin/screenpad-toggle.sh

mkdir -p ~/.config/autostart
cp autostart/screenpad-toggle.desktop ~/.config/autostart/

# starts now, and will auto-start on every future login
~/.local/bin/screenpad-toggle.sh &
disown
```

Requires `python3` with `PyGObject` (`python3-gi`), which ships by default
on Ubuntu's GNOME desktop.

## Adapting this for a different device

The vendor:product ID (`0b05:1b2c`), the connector names (`eDP-1`/`eDP-2`),
the resolution (`2880x1800@120.000`), and the layout offset (`EDP2_Y_OFFSET
= 1080`, since the two panels are stacked vertically, not side by side) are
all specific to this exact laptop model. To adapt this project:

1. Find your device's vendor:product ID with `journalctl -k | grep -i
   idVendor` while plugging/unplugging it — see
   [docs/EXPLAINED.md](docs/EXPLAINED.md#3-detecting-the-keyboard-usb-lsusb-and-the-kernel-log).
2. Find your connector names and modes with the `GetCurrentState` D-Bus
   call — see `preferred_mode()` in `bin/apply-screenpad.py`.
3. Update the constants at the top of `apply-screenpad.py` and
   `screenpad-toggle.sh` accordingly.

## Known issues

The touchscreen on the second screen is sent to the first (both panels report identical EDID data) — see [docs/KEYBOARD_AND_FN_KEYS.md](docs/KEYBOARD_AND_FN_KEYS.md#7-known-limitations). Otherwise none currently open. Development hit a confirmation-dialog flash and a
Mutter state-corruption bug, both traced to the same root cause (an
unnecessary D-Bus call) and resolved — see
[docs/BUILD_JOURNEY.md](docs/BUILD_JOURNEY.md) for the full story.

## License

MIT — see [LICENSE](LICENSE).
