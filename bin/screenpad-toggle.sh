#!/bin/bash
# Toggles GNOME's ScreenPad (eDP-2) based on whether the Zenbook Duo
# keyboard is physically docked (USB vendor:product 0b05:1b2c).
#
# The keyboard also has a Bluetooth fallback (auto-reconnects over BT
# when undocked), so "a keyboard is present" is NOT a reliable signal —
# we key off the specific USB device, which only exists while docked.
#
# monitors.xml is NOT touched directly: GNOME/mutter does not reliably
# live-reload that file on external changes. Instead we drive mutter's
# DisplayConfig D-Bus API via apply-screenpad.py, which is what
# Settings > Displays itself uses under the hood. Keyboard docked ->
# ScreenPad off (physically covered by the keyboard); undocked ->
# ScreenPad on (exposed).
#
# This loop is level-triggered, not just edge-triggered: every cycle it
# re-checks the *actual* live ScreenPad state (via apply-screenpad.py
# status) against what the current dock state says it should be, and
# corrects any drift -- e.g. from someone manually flipping it in
# Settings, or any other process changing display config. Pure
# edge-triggering (act only on USB dock/undock transitions) would miss
# that kind of drift indefinitely.
#
# Safety limit: a correction is not guaranteed to visibly land the
# instant it's applied (GNOME's own confirmation flow takes a moment to
# settle). Retrying on every single 2s poll while a correction is still
# settling is what caused a real incident -- it turned one mismatch into
# a rapid-fire ApplyMonitorsConfig loop that spammed GNOME's "keep
# these settings?" dialog and left Mutter's internal state wedged
# (duplicated eDP-1 output on both logical monitor slots). So: after any
# correction, wait out a cooldown before checking again, and if the same
# mismatch survives several corrections in a row, stop retrying
# automatically -- log it and wait for the next real dock/undock
# transition instead of hammering indefinitely.

VENDOR_PRODUCT="0b05:1b2c"
APPLY_SCRIPT="$HOME/.local/bin/apply-screenpad.py"
LOG="$HOME/.local/state/screenpad-toggle.log"
# Written by duo-keys-daemon.py (F12). Holds "on" or "off"; wins over the dock
# state until the next genuine dock/undock transition clears it.
OVERRIDE="$HOME/.local/state/screenpad-override"
POLL_INTERVAL=2
DEBOUNCE=1
CORRECTION_COOLDOWN=5
MAX_CONSECUTIVE_CORRECTIONS=3

mkdir -p "$(dirname "$LOG")"

log() {
    echo "$(date '+%F %T') $*" >> "$LOG"
}

is_docked() {
    lsusb -d "$VENDOR_PRODUCT" >/dev/null 2>&1
}

last_state=""
correction_count=0
gave_up_logged=0

log "screenpad-toggle started (pid $$)"

while true; do
    if is_docked; then state="on"; else state="off"; fi

    if [[ "$state" != "$last_state" ]]; then
        # Docking/undocking causes rapid connect/disconnect bounce on the
        # USB bus (seen repeatedly in journalctl -k during seating) —
        # re-check after a beat so we don't act mid-bounce.
        sleep "$DEBOUNCE"
        if is_docked; then confirmed="on"; else confirmed="off"; fi

        if [[ "$confirmed" != "$last_state" ]]; then
            # Genuine new transition -- reset the retry budget.
            correction_count=0
            gave_up_logged=0
            rm -f "$OVERRIDE"
        fi
        last_state="$confirmed"
    fi

    # Level-triggered reconciliation: ensure the live display actually
    # matches what the current dock state implies.
    if [[ -n "$last_state" ]]; then
        if [[ "$last_state" == "on" ]]; then desired="off"; else desired="on"; fi
        if [[ -f "$OVERRIDE" ]]; then desired="$(<"$OVERRIDE")"; fi
        actual="$("$APPLY_SCRIPT" status)"
        if [[ "$actual" != "$desired" ]]; then
            if (( correction_count >= MAX_CONSECUTIVE_CORRECTIONS )); then
                if (( ! gave_up_logged )); then
                    log "giving up after $correction_count corrections: dock=$last_state wants ScreenPad=$desired, still $actual. Waiting for next dock/undock transition instead of retrying."
                    gave_up_logged=1
                fi
            else
                "$APPLY_SCRIPT" "$desired"
                correction_count=$((correction_count + 1))
                log "drift corrected (attempt $correction_count): dock=$last_state expected ScreenPad=$desired (was $actual)"
                sleep "$CORRECTION_COOLDOWN"
            fi
        else
            correction_count=0
        fi
    fi

    sleep "$POLL_INTERVAL"
done
