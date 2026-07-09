# Zenbook Duo ScreenPad Auto-Toggle

Automatically turns the ASUS Zenbook Duo's second screen (the "ScreenPad")
on and off based on whether the detachable keyboard is physically docked —
on GNOME + Wayland, where the usual tools (`xrandr`, `autorandr`) don't work.

## The problem

The Zenbook Duo has two screens stacked on top of each other. The keyboard
sits magnetically on top of the bottom screen (the ScreenPad) when attached,
physically covering it. When you lift the keyboard off, the ScreenPad is
exposed and becomes a second usable display.

Windows handles this automatically. Ubuntu does not — GNOME has no built-in
concept of "the keyboard was removed, so reveal the hidden screen under it."
This project adds that behavior with a small background script.

## Why this is harder than it sounds

If you search for "toggle monitor on Linux," almost everything you'll find
uses `xrandr`. That doesn't work here, for one specific reason:

**This laptop runs Wayland, not X11.** You can check which one you're on
with:

```bash
echo $XDG_SESSION_TYPE   # "wayland" or "x11"
```

X11 lets any application reach in and directly reconfigure the display
server — that's what `xrandr` does. Wayland was designed specifically to
*not* allow that, for security reasons (a malicious X11 app could
screenshot or inject input into any window; Wayland apps are sandboxed
from each other). So `xrandr` simply fails silently or errors out under
Wayland. Any working solution has to go through the compositor
(GNOME Shell / Mutter) itself, using the interfaces it deliberately
exposes for this.

## How detection works: USB device identity

The keyboard isn't a simple on/off switch — from Linux's point of view, it's
a whole USB device that appears and disappears. We can watch for that.

### Finding the right identifier

Every USB device advertises a **vendor ID** and **product ID** (e.g.
`0b05:1b2c` — `0b05` is ASUS). You can see currently-connected devices with:

```bash
lsusb
```

But to catch the *exact* identity of a specific device — including ones
that misbehave or aren't currently connected — the kernel log is more
reliable than `lsusb`:

```bash
journalctl -k | grep -i "idVendor"
```

Dock and undock the device you care about, then re-run that command and
look at the timestamps around when you did it. For this laptop's keyboard,
that produced:

```
usb 3-6: New USB device found, idVendor=0b05, idProduct=1b2c, bcdDevice= 1.27
usb 3-6: Product: ASUS Zenbook Duo Keyboard
usb 3-6: Manufacturer: Primax Electronics Ltd.
```

So the stable identifier is **`0b05:1b2c`**. Once you have it, you can poll
for presence directly instead of parsing `lsusb`'s free-text output:

```bash
lsusb -d 0b05:1b2c   # prints a line if present, nothing (exit code 1) if not
```

### The gotcha: this keyboard has a Bluetooth fallback

While debugging, we found this keyboard *also* auto-reconnects over
Bluetooth the moment it's physically undocked — it's paired as a backup
input method so you can keep typing briefly after lifting it off. That
means "a keyboard input device exists" is **not** a reliable signal, because
one exists in both states. The USB vendor:product check above only matches
the physical dock connection, which is what we actually want to key off of.
This is a good general lesson: when polling for hardware presence, poll for
the *specific* thing you care about, not a proxy that might be true for
unrelated reasons.

### The gotcha: connector bounce

Docking the keyboard doesn't produce one clean "connected" event — the pogo
pins bounce on contact, so the kernel log shows several rapid
connect/disconnect cycles within about a second before it settles. If you
act on every single state change immediately, you'll thrash. The script
handles this with a **debounce**: when it sees a state change, it waits a
beat and re-checks before acting on it.

## How the screen toggle works: mutter's D-Bus API

This was the harder half of the problem, and it went through a few wrong
turns worth explaining, because the "obvious" approaches don't actually work.

### Wrong turn #1: editing `monitors.xml` directly

GNOME stores your display layout in `~/.config/monitors.xml`. It's tempting
to keep two versions of this file (ScreenPad-on / ScreenPad-off) and just
`cp` the right one into place when the keyboard state changes.

**This does not reliably work.** GNOME Shell (via Mutter, the window
manager/compositor underneath it) does not consistently watch that file for
external changes and re-apply it live. We tested this directly: overwriting
the file produced no visible change, confirmed by querying Mutter's own
live state (see below) and finding it disagreed with what was on disk. Any
guide that tells you to just swap `monitors.xml` files is telling you
something that *sometimes* appears to work by coincidence (e.g. right after
you've had the Settings app open) but isn't dependable.

### Wrong turn #2 (partial): the D-Bus API, but the "obvious" method

The actual, supported way to change display configuration on Wayland is
Mutter's own D-Bus interface: `org.gnome.Mutter.DisplayConfig`. This is
exactly what GNOME Settings → Displays calls internally — so driving it
directly is the same thing a first-party tool would do, just scripted.

Two methods matter here:

```bash
gdbus introspect --session \
  --dest org.gnome.Mutter.DisplayConfig \
  --object-path /org/gnome/Mutter/DisplayConfig
```

- **`GetCurrentState`** — returns every connected monitor, its available
  modes (resolutions/refresh rates), and the currently active layout. You
  need this before every change, because...
- **`ApplyMonitorsConfig(serial, method, logical_monitors, properties)`**
  — applies a new layout. The `serial` is a number from the most recent
  `GetCurrentState` call — it's how Mutter guards against you applying a
  config based on stale information (if the display state changed since you
  last checked, your `serial` is rejected).

  `method` is the interesting part. It's one of:
  - `0` = **VERIFY** — dry-run, checks if a config is valid, applies nothing.
  - `1` = **TEMPORARY** — applies immediately, but GNOME shows its "Keep
    these display settings?" confirmation dialog and reverts automatically
    if nobody responds in time. This is what happens when you drag monitors
    around in Settings, before you click Apply.
  - `2` = **PERSISTENT** — meant to apply and save permanently, no
    confirmation needed.

  The intuitive guess is: just call `ApplyMonitorsConfig` once with method
  `2`. **We tried this and it silently did nothing** — no error, but the
  screen didn't change and querying the state back showed the old config
  still active.

### Wrong turn #3: chaining TEMPORARY then PERSISTENT to "confirm" it

The next reasonable-looking guess: a **bare** `PERSISTENT` call is a no-op
(confirmed by testing — no error, but nothing changes) unless it's
confirming a config that was *just* applied with `TEMPORARY` moments
earlier, mirroring what the "Keep Changes" button in Settings does
internally. So: apply `TEMPORARY`, immediately re-fetch a fresh `serial`,
then apply the same layout again with `PERSISTENT`.

This looked like it worked at first, and would flash GNOME's "keep these
display settings?" dialog while doing it. But it turned out to be **actively
harmful**: repeated testing showed the `PERSISTENT` confirm step reliably
corrupted the 1-screen-to-2-screen transition specifically — Mutter would
silently collapse the second logical monitor back onto `eDP-1` (the primary
panel), producing a broken duplicated output instead of a real second
screen, confirmed by reading the live state back via `GetCurrentState` right
after each step. Going from 2 screens down to 1 worked fine every time;
going from 1 up to 2 broke almost every time. Chasing this cost real time
and, at one point, briefly wedged Mutter badly enough that recovering it
needed a full logout/login (Wayland has no per-app "restart the compositor"
the way X11's `Alt+F2, r` did).

### What actually works: TEMPORARY, alone, nothing else

The fix was to stop trying to "confirm" anything. A **lone `TEMPORARY`
call**, with no follow-up `PERSISTENT` call at all:

1. Fetch a fresh `serial` via `GetCurrentState`.
2. Call `ApplyMonitorsConfig` once, with method `1` (TEMPORARY).

That's it. Verified by direct testing: this applies correctly for both
directions (1↔2 screens), holds indefinitely (checked well past the ~20s
window GNOME normally uses for its "keep these settings?" auto-revert), and
critically — **never shows that confirmation dialog at all**. That dialog
turns out to be a courtesy feature of the *Settings app itself*, not
something Mutter enforces on every config change; since nothing here goes
through Settings or calls `PERSISTENT`, there's nothing to trigger it.
Both the corruption and the dialog trace back to that one unnecessary call.

See `apply-screenpad.py`'s `apply()` for the final, working, much shorter
version of this.

## Files in this repo

| File | Purpose |
|---|---|
| `bin/apply-screenpad.py` | Talks to Mutter over D-Bus. `on`/`off` apply the corresponding layout with a lone TEMPORARY call (see above). `status` reads back the *actual* live state, used for drift detection. |
| `bin/screenpad-toggle.sh` | The background loop. Polls `lsusb -d 0b05:1b2c` every 2s, debounces state changes, and reconciles the live ScreenPad state against what the dock state implies — see [Level-triggered, with a safety cap](#level-triggered-with-a-safety-cap) below. Logs to `~/.local/state/screenpad-toggle.log`. |
| `autostart/screenpad-toggle.desktop` | An [XDG autostart entry](https://specifications.freedesktop.org/autostart-spec/autostart-spec-latest.html) — this is literally what Ubuntu's "Startup Applications" GUI creates under the hood when you add a program through it. Drop it in `~/.config/autostart/` and the toggle script starts automatically on login. |

## Level-triggered, with a safety cap

The daemon doesn't just react to USB dock/undock *events* — every poll cycle
it also checks whether the ScreenPad's actual live state (queried fresh via
`apply-screenpad.py status`) matches what the current dock state says it
should be, and corrects if they've drifted apart. This matters because
plenty of things can change the display config without a dock/undock event
firing at all: someone flipping it manually in Settings, a suspend/resume
reprobe, another script. That's the difference between **edge-triggered**
(react only to a state *change*, like a doorbell — press it, it rings once)
and **level-triggered** (continuously check reality against the target and
correct regardless of *why* it drifted, like a thermostat). Pure
edge-triggering would let that kind of drift sit uncorrected indefinitely.

The catch: a correction isn't guaranteed to visibly land the instant it's
sent. Retrying on every single 2-second poll while a correction is still
settling turned one real mismatch into a rapid-fire loop that spammed
GNOME's confirmation dialog and contributed to wedging Mutter's state during
development (see the D-Bus section above). So corrections now have a
cooldown after each attempt, and give up after a few consecutive failures
for the same mismatch rather than retrying forever — logged, and left alone
until the next real dock/undock transition resets the retry budget. See the
`CORRECTION_COOLDOWN` / `MAX_CONSECUTIVE_CORRECTIONS` constants in
`screenpad-toggle.sh`.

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
the resolution (`2880x1800@120.000`), and the layout offsets (`1728, 0`)
are all specific to this exact laptop model. To adapt this project:

1. Find your device's vendor:product ID using `journalctl -k | grep -i
   idVendor` while plugging/unplugging it (see above).
2. Find your connector names and modes with the `GetCurrentState` query —
   see the Python snippet in `bin/apply-screenpad.py`, `preferred_mode()`.
3. Update the constants at the top of `apply-screenpad.py` and
   `screenpad-toggle.sh` accordingly.

## Known issues

None currently open. Earlier development hit a confirmation-dialog flash
and a Mutter state-corruption bug, both traced to the same root cause (an
unnecessary `PERSISTENT` confirm call) and resolved — see
[What actually works](#what-actually-works-temporary-alone-nothing-else)
above.

## Background reading if you're new to this (like I was)

- **`/sys` and `/proc`** — Linux exposes live hardware and kernel state as
  virtual files you can `cat`. `/proc/bus/input/devices` lists input
  devices; `/sys/class/backlight/` controls screen brightness, etc.
- **`journalctl -k`** — shows kernel log messages (what used to be `dmesg`),
  including every USB device that's ever connected and why.
- **D-Bus** — the inter-process messaging system Linux desktop apps use to
  talk to each other and to system services. `gdbus introspect` lets you
  see what any service on the bus exposes, without reading its source code.
- **XDG autostart** — the standard (desktop-environment-agnostic) way to
  make a program launch automatically on login: drop a `.desktop` file in
  `~/.config/autostart/`.
- **Edge- vs level-triggered control loops** — a general systems concept,
  not specific to Linux. Edge-triggered reacts once to a *change*; missing
  the event means missing the correction. Level-triggered continuously
  checks reality against the target state and self-corrects regardless of
  why it drifted, at the cost of needing safety limits (like the retry cap
  here) so a stuck correction doesn't retry forever.
