# The Build Journey: Every Wrong Turn, in Order

This is the actual chronological story of building this project, including
the dead ends — kept because the dead ends are often more instructive than
the final answer. If you want concepts explained topic-by-topic instead of
as a story, see [EXPLAINED.md](EXPLAINED.md). If you just want to use the
finished tool, see the main [README](../README.md).

## Starting point: a plausible-looking plan

The original plan (sketched before any testing) was:
1. Detect the keyboard via `lsusb`, watching for its USB identity to
   appear/disappear.
2. Keep two saved copies of GNOME's `~/.config/monitors.xml` — one with the
   ScreenPad on, one with it off — and `cp` the right one into place when
   the keyboard's state changes.

This is a reasonable-sounding plan, and pieces of it survived (the USB
detection idea was correct, just needed refinement). The `monitors.xml`
swapping idea did not survive contact with testing.

## Wrong turn #1: `monitors.xml` file-swapping

The theory: GNOME watches that file and reloads it live when it changes on
disk. This is repeated in various online guides.

**We tested it directly and it doesn't reliably work.** We manually
overwrote the file with a known-different, valid configuration and checked
whether the screen changed — it didn't, and querying Mutter's own live
state via D-Bus confirmed the file and the actual running configuration
disagreed. (In one specific instance a file swap coincidentally appeared to
work, right after the Settings app had been open — this is very likely
what leads to the guides claiming this works. It is not a mechanism you can
depend on.)

**Lesson**: don't trust "just edit this config file" folklore without
verifying it against the actual live state, not just what looks like a
plausible outcome.

## Wrong turn #2: a bare `PERSISTENT` D-Bus call

Having found the real interface — Mutter's `org.gnome.Mutter.DisplayConfig`
D-Bus service — the obvious next guess was: call `ApplyMonitorsConfig` once,
with `method=2` (PERSISTENT, which sounds like "apply this permanently").

**Result: silent no-op.** No error was raised, but re-querying the state
showed nothing had changed. This was confusing, because there was no
indication anything had gone wrong — the call simply succeeded and did
nothing.

## Wrong turn #3: `TEMPORARY` then `PERSISTENT` to "confirm" it

The next hypothesis: maybe `PERSISTENT` only works as a *confirmation* of
a config that was just applied via `TEMPORARY` — mirroring what clicking
"Keep Changes" does in the Settings UI (apply live first, confirm second).

Sequence tried: fetch a fresh serial, apply with `method=1` (TEMPORARY),
fetch another fresh serial, apply the same layout again with `method=2`
(PERSISTENT).

**This looked like a real breakthrough at first.** It applied the config,
and — critically — it *stuck*, surviving well past the ~20 second window
GNOME normally uses for "did you mean to keep this?" auto-revert, without
needing anyone to click anything. A confirmation dialog would flash on
screen during this, but it didn't seem to block anything or require
interaction, so at the time it was filed away as a minor cosmetic
annoyance, not a real problem.

**It was actually broken in a much worse way that took longer to surface.**
Under repeated testing, this exact sequence turned out to reliably corrupt
the transition from one screen to two: instead of correctly bringing up
the ScreenPad (`eDP-2`) as a genuine second screen, Mutter would silently
collapse the second logical monitor's slot back onto the primary panel
(`eDP-1`) — producing a duplicated/broken output instead of a real second
screen. This was confirmed by reading Mutter's live state back via
`GetCurrentState` immediately after each step, not just by looking at the
physical screen.

Going the *other* direction — from two screens down to one — worked
correctly almost every time with this same sequence, which is exactly what
made this so slow to diagnose: the "off" path looked completely solid
across dozens of tests, and only the "on" path (the less-tested direction,
since it requires physically undocking the keyboard) was consistently
broken.

## The incident: this got out of hand during live testing

While chasing down exactly when the corruption happened, a lot of manual
D-Bus calls were fired in quick succession, directly, outside of the actual
script — checking state, applying a change, checking state again, over and
over. At some point during this, Mutter's internal state got wedged badly
enough that it stopped responding correctly to *any* further config
changes, and its confirmation dialog started appearing repeatedly without
resolving anything.

**Wayland has no equivalent of X11's "restart the window manager without
logging out"** (the old `Alt+F2`, type `r`, trick). Recovering required a
full logout and log back in, which restarts GNOME Shell and Mutter fresh
and closes all open applications in the process.

**Lesson**: when you're scripting a compositor or window manager's live
control API, test changes deliberately and one at a time, with a pause to
actually observe the result, rather than firing many calls back-to-back.
The failure mode isn't just "this individual call didn't do what I
expected" — it can be "the whole compositor's internal bookkeeping is now
wrong until the process restarts."

## Making the daemon self-correcting — which caused a second incident

Separately, real-world testing surfaced a design gap: the daemon was
purely **edge-triggered** — it only reacted when the USB device's presence
actually changed. Any *other* cause of drift (a manual Settings change,
this project's own debugging calls, anything) left it stuck out of sync
indefinitely, since nothing about the USB device had changed to trigger a
re-check.

The fix was to make it **level-triggered**: every poll cycle, compare the
actual live screen state (queried fresh) against what the current dock
state implies it should be, and correct any mismatch — not just react to
transitions.

**This immediately caused a second, related incident.** Because the
underlying `TEMPORARY`+`PERSISTENT` "on" path was still silently
unreliable at this point (per wrong turn #3, not yet root-caused), the new
level-triggered loop kept detecting "this is still wrong" on every 2-second
poll and kept retrying — each retry firing another `ApplyMonitorsConfig`
call and flashing the confirmation dialog again. One bad correction turned
into a rapid, repeating spam of dialogs, visibly disruptive.

The daemon was immediately stopped, and two changes were made:
1. A **cooldown** after each correction attempt, so the loop doesn't
   immediately retry while a previous change might still be settling.
2. A **retry cap**: after a few consecutive failed corrections for the
   same mismatch, stop retrying automatically, log it, and wait for the
   next genuine dock/undock transition to reset the retry budget — rather
   than retrying forever.

This made the *symptom* (spam) bounded and safe, but didn't yet fix the
*actual* underlying bug — it just stopped it from cascading.

## Root cause, finally isolated

With the retry storm contained, the real question remained: why does
turning the ScreenPad *on* specifically keep failing? A careful, step-by-
step trace — checking Mutter's live state after *each individual* D-Bus
call, not just at the end of a sequence — isolated it precisely:

1. Fresh state, single screen: correct.
2. Apply `TEMPORARY` for the two-screen layout: **state correctly shows
   both `eDP-1` and `eDP-2`**, exactly as requested.
3. Immediately follow with the `PERSISTENT` "confirm" call, using a
   properly fresh serial: **state now shows `eDP-1` duplicated into both
   slots.** The `PERSISTENT` call itself was the moment of corruption —
   caught red-handed, not "sometimes" or "under load," but on that exact
   step, reproducibly.

Once isolated, the fix was almost anticlimactic: **stop calling
`PERSISTENT` at all.** A lone `TEMPORARY` call, tested directly:
- Applied the two-screen layout correctly.
- Held correctly for 20+ seconds with no revert (contradicting the
  assumption that TEMPORARY configs always need confirming or they
  disappear).
- Triggered no confirmation dialog whatsoever.

Both the corruption bug *and* the "harmless" dialog-flash annoyance from
wrong turn #3 traced back to the exact same unnecessary line of code.
Removing it fixed both at once.

## A smaller bug, after everything else was fixed: wrong screen position

Once the D-Bus mechanics were solid, a different problem showed up: the
ScreenPad turned on and off correctly, but appeared *beside* the main
screen instead of *below* it — even though the two panels are physically
stacked vertically in the chassis.

The cause: the coordinates used in `apply-screenpad.py` (`x=1728, y=0`,
placing the ScreenPad to the right) were copied from a `monitors.xml`
snapshot captured earlier during manual testing, without checking that the
captured arrangement was actually correct. GNOME had defaulted to a
side-by-side layout when the screen was re-enabled through Settings during
that test, and that default got baked into the script as if it were
ground truth. The very first `monitors.xml` read at the start of this
project (before anything was changed) actually had the right answer the
whole time — `eDP-2` at `x=0, y=1080`, stacked below `eDP-1` — it just
wasn't the one that got copied into the code.

**Lesson**: a config captured from a live system is a *fact about what
happened to be configured at that moment*, not necessarily a *correct*
target state. Verify it against physical/independent reality (in this
case, the fact that the two screens are physically stacked, not side by
side) before hardcoding it as the source of truth.

## Final state

- `apply-screenpad.py` makes exactly one `ApplyMonitorsConfig` call per
  invocation, method `TEMPORARY`, nothing else.
- `screenpad-toggle.sh` is level-triggered with a cooldown and retry cap,
  so a stuck correction degrades gracefully into a logged, bounded warning
  instead of a spam loop.
- Verified across multiple real, physical dock/undock cycles after the
  fix: every correction lands on the first attempt, no dialog, no
  corruption.
