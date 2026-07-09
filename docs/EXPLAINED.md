# Everything Explained, From Scratch

This document assumes you don't already know Linux internals, USB, D-Bus, or
any of the other pieces this project touches. Each section builds on the
last. If you just want to *use* the tool, see the main [README](../README.md)
instead — this is for understanding *why* it works.

## 1. The problem, restated simply

The Zenbook Duo has two screens stacked vertically. The keyboard is a
separate physical piece that magnetically clips on top of the bottom
screen — when it's attached, it physically covers that screen; when you
lift it off, that screen is exposed and usable.

Nothing in Ubuntu knows to turn that bottom screen on or off just because
you moved a piece of plastic. We have to teach it to.

That splits into two separate problems:
1. **How do we detect** that the keyboard was attached or removed?
2. **How do we turn a screen on/off** once we know?

Neither is as simple as it sounds, for reasons below.

## 2. Linux fundamental: everything is a file (or a message)

Two big ideas run through this whole project:

- **Hardware state is exposed as files.** Linux doesn't make you write a
  custom driver to check "is this USB device plugged in" — the kernel
  keeps a live, constantly-updated record you can just read.
- **Software talks to other software over structured messages, not shared
  memory.** When one program (like GNOME Settings) wants another program
  (like the compositor drawing your screens) to do something, it sends a
  message in a well-defined format, rather than reaching into its memory
  directly. This is `D-Bus`, covered in section 5.

Both ideas matter here: detection (part 1) uses the "files" idea; changing
the screen (part 2) uses the "messages" idea.

## 3. Detecting the keyboard: USB, `lsusb`, and the kernel log

### USB devices have a fixed ID

Every USB device, when plugged in, tells the computer two numbers: a
**vendor ID** (who made it) and a **product ID** (which specific product it
is). Together, `vendor:product` uniquely identifies "this exact model of
device" — not this specific unit, but this model. ASUS's vendor ID is
`0b05`; this keyboard's product ID is `1b2c`. So `0b05:1b2c` means "an ASUS
Zenbook Duo Keyboard, of any unit," the same way a barcode identifies a
product, not one specific can off the shelf.

You can list currently-connected USB devices with:

```bash
lsusb
```

And check for one specific device, without parsing free text, with:

```bash
lsusb -d 0b05:1b2c
```

This prints a line if it's present, and nothing (with a "not found" exit
code) if it's absent. That's a clean yes/no signal a script can check.

### Finding a device's ID in the first place

`lsusb` only shows currently-connected devices, and its wording can be
inconsistent. The more reliable source is the **kernel log** —
`journalctl -k` (the `-k` means "kernel messages only," this replaces the
older `dmesg` command). Every time a USB device connects, the kernel writes
a line like:

```
usb 3-6: New USB device found, idVendor=0b05, idProduct=1b2c, bcdDevice= 1.27
usb 3-6: Product: ASUS Zenbook Duo Keyboard
```

So: plug/unplug the device you care about, then grep the kernel log around
that timestamp for `idVendor`, and you have your answer.

### Gotcha #1: a Bluetooth decoy

This particular keyboard also has a Bluetooth radio, and it auto-pairs as a
fallback the instant it's physically removed — so you can keep typing
briefly after lifting it off. That means "is a keyboard input device
present" is **true in both states** (docked over USB, or undocked over
Bluetooth) — it's not a useful signal. The fix is to check for the specific
USB device (`0b05:1b2c`), which genuinely only exists while physically
docked. **General lesson**: when you're polling for hardware presence,
check for the *specific* thing you actually care about, not something that
merely correlates with it — correlations break.

### Gotcha #2: contact bounce

Docking the keyboard doesn't produce one clean "connected" signal. Like a
light switch with worn contacts, the physical pogo pins bounce on contact,
so the kernel log shows several rapid connect/disconnect cycles within
about a second before it settles into a stable connection. A naive script
that reacts to the very first change would fire multiple times for one
physical dock action.

The fix is called **debouncing**: when you see a state change, don't act
immediately — wait a short beat (we use 1 second), then check again. If
it's still in the new state after that pause, it was real; if it flickered
back, it was bounce. This is a universally common pattern any time you're
reading a physical switch/button through software.

## 4. Wayland vs X11: why the "obvious" tools don't work

If you search "change monitor settings from a script on Linux," almost
everything says to use a tool called `xrandr`. It doesn't work here, and
the reason is worth understanding because it explains this whole project's
difficulty.

Linux desktops use a **display server** — the layer of software that
actually draws windows on screen and manages monitors. For a long time, the
only one was **X11** (or "X"), designed in the 1980s. X11's security model
is very permissive: any app can ask X11 to reconfigure any monitor,
screenshot any window, or even inject fake keystrokes into other
applications. `xrandr` is just a small program that asks X11 to change
monitor settings — it works *because* X11 allows any app to do that.

**Wayland** is the modern replacement, and it was deliberately designed to
*not* allow that — a compromised or malicious app under Wayland can't spy
on or control other apps' windows, which is a real security improvement.
The tradeoff: it also means an app can't just reach in and rearrange your
monitors from the outside, so `xrandr`-style tools don't work at all — they
fail silently or error out.

Check which one you're running with:

```bash
echo $XDG_SESSION_TYPE   # "wayland" or "x11"
```

Under Wayland, the *only* thing allowed to change display configuration is
the **compositor** itself — the program actually drawing your desktop
(on GNOME, that's `gnome-shell`, built on a lower-level library called
`Mutter`). If you want to change monitor settings via a script, you have to
politely *ask* the compositor to do it, using an interface it deliberately
exposes for that purpose. That interface is D-Bus, which brings us to the
messaging idea from section 2.

## 5. D-Bus: how Linux desktop apps talk to each other

D-Bus is a messaging system built into every Linux desktop. Think of it
like an office's internal phone switchboard: any program can "call" any
other program's published "extension" (a *service*) and ask it to do
something, or ask it a question, as long as it knows the number.

Two things you need to open that phone line:
- **A bus name** — which service you're calling (e.g.
  `org.gnome.Mutter.DisplayConfig`, GNOME's display-config service).
- **A method name** — which specific function you're invoking on that
  service (e.g. `GetCurrentState`, or `ApplyMonitorsConfig`).

You can explore what any service on the bus offers — its "phone menu" —
without reading any of its source code, using:

```bash
gdbus introspect --session \
  --dest org.gnome.Mutter.DisplayConfig \
  --object-path /org/gnome/Mutter/DisplayConfig
```

This project uses Python (with the `PyGObject`/`Gio` library) to make these
same calls programmatically instead of typing them by hand each time.

## 6. Mutter's DisplayConfig API, explained method by method

This is the actual interface GNOME Settings' "Displays" panel uses
internally — so scripting it directly is doing the same thing a first-party
tool does, just without the UI.

### `GetCurrentState`

Asks: "what monitors exist right now, what resolutions/refresh rates can
each support, and how are they currently arranged?" It also returns a
**serial number** — think of it as a timestamp/version number for the
current configuration. You must fetch this fresh, right before making any
change, because...

### `ApplyMonitorsConfig(serial, method, logical_monitors, properties)`

Asks Mutter to apply a new arrangement. Breaking down the parameters:

- **`serial`** — the version number from your most recent `GetCurrentState`
  call. This exists to prevent a "lost update" race condition: if the
  display state changed *after* you last checked but *before* your change
  request arrives, your `serial` no longer matches reality, and Mutter
  rejects the change rather than silently overwriting something newer than
  what you saw. This is the same idea as "optimistic concurrency control"
  used in databases and version control — you're saying "apply this change,
  but only if nothing else changed since I last looked."
- **`logical_monitors`** — the actual layout you want: for each screen,
  its position (x, y coordinates), scale, and which physical connector
  (like `eDP-1`, the main panel, or `eDP-2`, the ScreenPad) feeds it.
- **`method`** — see below, this is the part that caused real trouble
  during development.
- **`properties`** — extra options; we set one (`layout-mode`) to match how
  GNOME itself expresses coordinates.

### The three `method` values

- **`0` = VERIFY** — a dry run. Checks whether a config is valid without
  changing anything. Like spell-check versus actually saving a document.
- **`1` = TEMPORARY** — applies the change live, immediately. This is what
  happens the instant you drag monitors around in Settings, before you've
  clicked anything to confirm.
- **`2` = PERSISTENT** — supposedly means "apply and remember this
  permanently."

**The important, hard-won lesson: don't use `2` (PERSISTENT) at all.** It
looks like the "correct" choice for a script (you want the change to stick,
right?) but a lone `PERSISTENT` call is a silent no-op — nothing happens,
no error. Chaining `TEMPORARY` followed immediately by `PERSISTENT` (on the
theory that PERSISTENT "confirms" a pending TEMPORARY config, mirroring
what clicking "Keep Changes" in Settings does) looked like it worked, but
reliably corrupted the exact case we needed most — turning the second
screen *on* — collapsing it into a broken duplicate of the main screen
instead. See [BUILD_JOURNEY.md](BUILD_JOURNEY.md) for the full story of how
that was diagnosed.

**What actually works: a lone `TEMPORARY` call, and nothing else.** Tested
directly: it applies correctly in both directions, holds indefinitely (no
revert after any amount of waiting), and — as a bonus — never triggers
GNOME's "keep these display settings?" confirmation dialog, because that
dialog turns out to be a feature of the *Settings app itself* managing its
own confirm-or-revert flow, not something Mutter forces on every external
caller.

## 7. Edge-triggered vs. level-triggered: a general concept

This isn't Linux-specific — it's a fundamental idea in how you build any
system that reacts to the world, worth understanding on its own.

- **Edge-triggered**: react once, exactly when something *changes*. Like a
  doorbell — pressing it rings once; holding it down doesn't ring
  continuously, and if you don't hear it (or someone unplugs the doorbell
  and plugs it back in without pressing the button), you get no signal at
  all even though something happened.
- **Level-triggered**: continuously check "is the current state what I
  want it to be?" and correct it every time you check, regardless of *why*
  it's wrong. Like a thermostat — it doesn't care whether the room got
  cold because a window opened or because the heater broke; it just keeps
  checking the actual temperature against the target and correcting.

This project's daemon started edge-triggered (only reacting to USB
dock/undock events) and that turned out to be insufficient: if *anything
else* changed the screen state — you manually flipping it in Settings, this
project's own debugging calls, a suspend/resume cycle — the daemon had no
way to notice, because nothing about the USB device had changed. It was
rewritten to be level-triggered: every poll, check the *actual* live screen
state against what the current dock state implies, and correct any
mismatch.

The tradeoff: a level-triggered loop that retries forever on every check
is dangerous if a correction doesn't visibly land — you get a tight loop
hammering the same broken action repeatedly. That's exactly what happened
during development (see the journey doc). The fix is a **cooldown** (wait a
bit after each correction attempt before checking again) and a **retry
cap** (give up and log an error after a few failed attempts, rather than
retrying forever) — reset only when a genuine new dock/undock event occurs.

## 8. XDG autostart: making it launch automatically

Every major Linux desktop (GNOME, KDE, etc.) reads a shared,
desktop-agnostic convention for "launch this program automatically when I
log in": drop a small text file describing the program into
`~/.config/autostart/`. This is literally what Ubuntu's "Startup
Applications" GUI app does when you add something through its interface —
it's not doing anything special, just writing this same kind of file.
That's why `autostart/screenpad-toggle.desktop` in this repo is enough on
its own; no separate systemd service or cron job is needed for a per-user
graphical-session task like this.
