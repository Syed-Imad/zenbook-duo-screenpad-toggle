# Making the Zenbook Duo keyboard work on Linux (UX8406MA)

The detachable keyboard on the 2024 Zenbook Duo (UX8406MA) types fine on
Linux out of the box, but its backlight and its whole Fn row are dead. This
page explains why, what was done about it, and what every piece does.

Tested on Ubuntu 26.04, kernel 7.0, GNOME 50 (Wayland). Your mileage may vary
on other versions.

## 1. What was wrong

| Symptom | Cause |
|---|---|
| Keyboard backlight never lights; Fn+F4 does nothing | The keyboard has no Linux LED device. The backlight is set with a vendor-specific HID *feature report*, which nothing on Linux sends. |
| The F-row sends plain F1–F12; Fn changes nothing | The kernel's `hid-asus` driver supports many ASUS keyboards, but **`0b05:1b2c` (USB) and `0b05:1b2d` (Bluetooth) are not on its list**. The keyboard falls back to `hid-generic`, which never switches on the special keys. |
| Special keys only work after some ASUS handshake | `hid-asus` sends a handshake the keyboard needs before it reports its Fn-row codes. Without it, the keyboard stays in plain F-key mode. |

## 2. The protocol (discovered by experiment)

The keyboard has a vendor HID interface (usage page `0xFF31`) with report ID
`0x5A`.

**Handshake (feature report, 16 bytes):**

```
5A 41 53 55 53 20 54 65 63 68 2E 49 6E 63 2E 00      "\x5A" + "ASUS Tech.Inc."
```

After this, the F-row sends media/function codes instead of F1–F12, and
Fn+F-key gives plain F-keys.

**Backlight (feature report, 16 bytes):**

```
5A BA C5 C4 <level> 00 00 ...        level: 0 off, 1 low, 2 medium, 3 high
```

**Key presses** arrive as a 6-byte input report on the same interface,
`5A <code> 00 00 00 00`, followed by `5A 00 ...` on release.

Codes seen on this keyboard:

| Key (no Fn) | Code | Function |
|---|---|---|
| F1 / F2 / F3 | — | Volume (arrive as normal media keys, already handled by GNOME) |
| F4 | `0xC7` | Keyboard backlight |
| F5 / F6 | `0x10` / `0x20` | Brightness down / up |
| F7 | — | Display mode (handled by ASUS WMI / GNOME already) |
| F8 | `0x9C` | "Swap content between screens" icon |
| F9 | `0x7C` | Mic mute |
| F10 | none | Bluetooth (handled inside the keyboard; hold to pair) |
| F11 | `0x7E` | Emoji |
| F12 | `0x86` | MyASUS (has no Linux equivalent) |

> Only F4 and F10/F11-pairing are documented by ASUS for this keyboard
> ([FAQ](https://www.asus.com/support/faq/1051888/)). The rest were identified
> by pressing keys and reading the raw reports, plus the icons on the keys.

## 3. Docked (USB) vs undocked (Bluetooth)

When the keyboard leaves the dock it **becomes a different device**:

| | Docked | Undocked |
|---|---|---|
| Bus | USB | Bluetooth LE |
| ID | `0b05:1b2c` | `0b05:1b2d` |
| HID interfaces | 6 | 2 |
| Vendor channel (`0x5A`) | its own interface | merged into the keyboard interface |

It resets its state on every switch (backlight off, handshake forgotten). The
same protocol works over both, so the daemon simply re-detects the keyboard,
re-sends the handshake and restores the last backlight level each time it
reappears.

## 4. What got installed

| Piece | Location | Purpose |
|---|---|---|
| `bin/duo-keys-daemon.py` | run by `systemd/duo-keys.service` (user service) | Handshake, then listens for Fn-row codes and acts on them. Re-attaches automatically on dock/undock. |
| `bin/kbd-backlight.py` | run by hand | Command-line backlight control: `kbd-backlight.py high` / `off` / `cycle`. |
| `udev/70-zenbook-duo-kbd.rules` | `/etc/udev/rules.d/` | Lets the logged-in user access the keyboard's hidraw nodes (USB and Bluetooth) without root. Must be numbered **below 73** for `uaccess` to be applied. |
| `udev/70-zenbook-duo-uinput.rules` | `/etc/udev/rules.d/` | Lets the user create a virtual keyboard (needed only for F8). |
| `bin/screenpad-toggle.sh` | `~/.local/bin/` | The original dock-detecting daemon, now also honouring a manual override (see F12). |

Nothing touches the kernel, bootloader or initramfs.

## 5. What each key does

- **F4** cycles the backlight off → low → medium → high. A popup appears and is
  replaced (not stacked) if you press repeatedly; it closes about 0.8 s after
  the last press.
- **F5 / F6** change brightness of both screens by 5%, using systemd-logind so
  no root is needed. The two screens have separate backlight devices:
  `intel_backlight` (top) and `card1-eDP-2-backlight` (bottom). There is also an
  `asus_screenpad` device, but it did not control the bottom screen on the
  tested unit, so it is not used. The daemon also mirrors the top screen's
  brightness onto the bottom one, so GNOME's brightness slider and
  auto-brightness move both.
- **F9** toggles microphone mute through WirePlumber (`wpctl`).
- **F8** moves the focused window to the other screen by pressing GNOME's
  `Super+Shift+Up/Down` through a virtual keyboard. It alternates direction
  because the daemon cannot see which screen the window is on; if nothing
  happens, press it again.
- **F11** opens the emoji picker; pressing it again closes it.
- **F12** flips the bottom screen. Docked, the screen is normally off, so F12
  turns it on; undocked it is normally on, so F12 turns it off. The choice
  lasts until the next dock/undock (or logout), when automatic control resumes.
  It works by writing `~/.local/state/screenpad-override`, which
  `screenpad-toggle.sh` obeys.

## 6. Install

```bash
# 1. permissions (needs sudo, once)
sudo cp udev/70-zenbook-duo-kbd.rules udev/70-zenbook-duo-uinput.rules /etc/udev/rules.d/
sudo udevadm control --reload
sudo udevadm trigger --subsystem-match=hidraw --action=change
sudo udevadm trigger --name-match=uinput --action=change

# 2. screen daemon (updated version with override support)
cp bin/screenpad-toggle.sh ~/.local/bin/

# 3. keys daemon
mkdir -p ~/.config/systemd/user
cp systemd/duo-keys.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now duo-keys.service
```

The service file expects the repo at `~/myProjects/zenbook-duo-screenpad-toggle`;
edit `ExecStart` if you cloned elsewhere.

**Uninstall:** `systemctl --user disable --now duo-keys`, delete the two rule
files from `/etc/udev/rules.d/`, and remove the repo.

## 7. Known limitations

- **Touchscreen on the second screen (unsolved).** GNOME assigns a touchscreen
  to a monitor by matching EDID vendor / product / serial. Both panels report
  **byte-for-byte identical EDIDs** (`SDC` / `0x419d` / `0x00000000`), so GNOME
  can't tell them apart and sends all touch input to the first screen. No
  GNOME setting can fix this, because any setting matches both screens.
  See "Touchscreen investigation" below.
- **F8 alternates** direction rather than reading the window's real position.
- **F12 (MyASUS)** and camera/other Windows-only features have no Linux
  equivalent.
- The Fn-row codes are inferred from experiments on one UX8406MA; other units
  or firmware may differ.
- Over Bluetooth, the first key press after reconnecting can lag while the
  link settles.

## 8. Touchscreen investigation (abandoned)

Goal: make touches on the bottom screen land on the bottom screen.

**Diagnosis.** `/sys/class/drm/card1-eDP-1/edid` and `card1-eDP-2/edid` have the
same checksum. The two ELAN touch controllers (`04f3:425a`, `04f3:425b`) exist
and work, but GNOME's `output` mapping key can only refer to
`[vendor, product, serial]`, which is identical for both monitors.

**Idea.** Give eDP-2 a different serial by overriding its EDID (patch bytes
12–15 and fix the checksum at byte 127), then map each touchscreen to its
monitor.

**Tried (runtime, non-persistent).** Wrote the patched EDID to
`/sys/kernel/debug/dri/<pci>/eDP-2/edid_override` and forced a re-probe
(`echo detect > /sys/class/drm/card1-eDP-2/status`). No effect: with the `i915`
driver the built-in panel's EDID is read once at boot and cached, so
`edid_override` is never re-read, and this kernel has no `trigger_hotplug`.

**Not tried (deliberately).** The boot-time route,
`drm.edid_firmware=eDP-2:edid/<file>`, which needs the patched EDID in
`/lib/firmware/edid/` and in the initramfs, a GRUB command-line change and a
reboot. It's the only approach likely to work, but it changes boot
configuration and a mistake can leave the screen black until the parameter is
removed from GRUB, so it was left alone.

**Cleanup.** The runtime override disappears on reboot (or immediately with
`echo reset > .../edid_override`). The helper scripts and the generated EDID
file were deleted and never committed. Nothing in `/boot`, `/etc/default/grub`
or the initramfs was modified.
