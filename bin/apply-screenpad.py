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
# eDP-1 (main) and eDP-2 (ScreenPad) are stacked vertically in the chassis,
# not side by side -- eDP-2 sits physically below eDP-1. Its y-offset is
# eDP-1's logical height: 1800 physical px / 1.6666666269302368 scale = 1080.
EDP2_Y_OFFSET = 1080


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


def build_logical_monitors(monitors, screenpad_on: bool):
    edp1_mode = preferred_mode(monitors, "eDP-1")
    logical = [(0, 0, SCALE, 0, True, [("eDP-1", edp1_mode, {})])]
    if screenpad_on:
        edp2_mode = preferred_mode(monitors, "eDP-2")
        logical.append((0, EDP2_Y_OFFSET, SCALE, 0, False, [("eDP-2", edp2_mode, {})]))
    return logical


def apply(screenpad_on: bool):
    # Earlier version of this function chained TEMPORARY then an immediate
    # PERSISTENT "confirm" call, on the theory that a lone PERSISTENT call
    # is a no-op without a pending TEMPORARY config to confirm. That combo
    # turned out to reliably corrupt the 1->2 monitor transition: mutter
    # would silently collapse the second logical monitor back onto eDP-1
    # (a duplicated/mirrored output) right at the PERSISTENT step, even
    # with a freshly re-fetched serial. Confirmed via direct testing:
    # TEMPORARY alone applies correctly, holds past the ~20s window GNOME
    # normally uses for "keep these settings?" auto-revert, and -- for a
    # config applied by an external D-Bus client rather than through
    # gnome-control-center's own confirmation UI -- never actually shows
    # or needs that confirmation dialog at all. So: TEMPORARY only.
    proxy = get_proxy()
    result = proxy.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, -1, None)
    serial, monitors, _logical_monitors, _properties = result.unpack()
    logical = build_logical_monitors(monitors, screenpad_on)
    variant = GLib.Variant(
        "(uua(iiduba(ssa{sv}))a{sv})",
        (serial, METHOD_TEMPORARY, logical, {"layout-mode": GLib.Variant("u", 1)}),
    )
    proxy.call_sync("ApplyMonitorsConfig", variant, Gio.DBusCallFlags.NONE, -1, None)


def status() -> str:
    """Query mutter's actual live state (not our own assumption) --
    used for drift detection, since anything (Settings, another script,
    a suspend/resume reprobe) can change the display config without
    going through this tool."""
    proxy = get_proxy()
    result = proxy.call_sync("GetCurrentState", None, Gio.DBusCallFlags.NONE, -1, None)
    _serial, _monitors, logical_monitors, _properties = result.unpack()
    for _x, _y, _scale, _transform, _primary, mons, _lprops in logical_monitors:
        if any(connector == "eDP-2" for connector, *_ in mons):
            return "on"
    return "off"


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("on", "off", "status"):
        print("usage: apply-screenpad.py on|off|status", file=sys.stderr)
        sys.exit(1)
    if sys.argv[1] == "status":
        print(status())
    else:
        apply(sys.argv[1] == "on")
