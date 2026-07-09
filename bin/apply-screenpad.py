#!/usr/bin/env python3
"""Turn the Zenbook Duo ScreenPad (eDP-2) on or off via mutter's
DisplayConfig D-Bus API. Bypasses monitors.xml entirely, since GNOME
does not reliably live-reload that file on external changes -- this
applies the config directly and immediately, the same way the
Settings > Displays panel does.

Usage: apply-screenpad.py on|off
"""
import sys
import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

BUS_NAME = "org.gnome.Mutter.DisplayConfig"
OBJ_PATH = "/org/gnome/Mutter/DisplayConfig"
SCALE = 1.6666666269302368


def get_proxy():
    return Gio.DBusProxy.new_for_bus_sync(
        Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None,
        BUS_NAME, OBJ_PATH, BUS_NAME, None,
    )


def preferred_mode(monitors, connector):
    for spec, modes, _mprops in monitors:
        if spec[0] != connector:
            continue
        for mode_id, *_rest, mode_props in modes:
            if mode_props.get("is-current") or mode_props.get("is-preferred"):
                return mode_id
        return modes[0][0]
    raise RuntimeError(f"connector {connector} not found in current state")


METHOD_TEMPORARY = 1
METHOD_PERSISTENT = 2


def build_logical_monitors(monitors, screenpad_on: bool):
    edp1_mode = preferred_mode(monitors, "eDP-1")
    logical = [(0, 0, SCALE, 0, True, [("eDP-1", edp1_mode, {})])]
    if screenpad_on:
        edp2_mode = preferred_mode(monitors, "eDP-2")
        logical.append((1728, 0, SCALE, 0, False, [("eDP-2", edp2_mode, {})]))
    return logical


def apply(screenpad_on: bool):
    proxy = get_proxy()

    # A lone PERSISTENT call is a silent no-op on this mutter version --
    # it only takes effect as a *confirmation* of an already-pending
    # TEMPORARY config (mirrors what GNOME's own "Keep Changes" button
    # does). So: apply TEMPORARY first, then immediately re-confirm with
    # PERSISTENT using a freshly fetched serial. This applies instantly
    # and skips the "keep these display settings?" dialog.
    for method in (METHOD_TEMPORARY, METHOD_PERSISTENT):
        result = proxy.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, -1, None)
        serial, monitors, _logical_monitors, _properties = result.unpack()
        logical = build_logical_monitors(monitors, screenpad_on)
        variant = GLib.Variant(
            "(uua(iiduba(ssa{sv}))a{sv})",
            (serial, method, logical, {"layout-mode": GLib.Variant("u", 1)}),
        )
        proxy.call_sync("ApplyMonitorsConfig", variant, Gio.DBusCallFlags.NONE, -1, None)


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("on", "off"):
        print("usage: apply-screenpad.py on|off", file=sys.stderr)
        sys.exit(1)
    apply(sys.argv[1] == "on")
