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

VENDOR_PRODUCT="0b05:1b2c"
APPLY_SCRIPT="$HOME/.local/bin/apply-screenpad.py"
LOG="$HOME/.local/state/screenpad-toggle.log"
POLL_INTERVAL=2
DEBOUNCE=1

mkdir -p "$(dirname "$LOG")"

log() {
    echo "$(date '+%F %T') $*" >> "$LOG"
}

is_docked() {
    lsusb -d "$VENDOR_PRODUCT" >/dev/null 2>&1
}

last_state=""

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
            if [[ "$confirmed" == "on" ]]; then
                "$APPLY_SCRIPT" off
                log "keyboard docked -> ScreenPad off"
            else
                "$APPLY_SCRIPT" on
                log "keyboard undocked -> ScreenPad on"
            fi
            last_state="$confirmed"
        fi
    fi

    sleep "$POLL_INTERVAL"
done
