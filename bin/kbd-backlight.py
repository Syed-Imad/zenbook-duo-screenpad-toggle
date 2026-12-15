#!/usr/bin/env python3
"""Set / cycle the Zenbook Duo (UX8406MA) detachable keyboard backlight.

The keyboard (USB 0b05:1b2c) has no Linux LED class device. The backlight is
set with a HID *feature report* ID 0x5A on the vendor interface
(usage page 0xFF31): bytes 5A BA C5 C4 <level>, zero-padded to 16 bytes.
Level: 0 = off, 1 = low, 2 = medium, 3 = high.

Usage: kbd-backlight.py {0|1|2|3|off|low|med|high|up|down|cycle|status}
Needs read/write on the hidraw node (see udev/70-zenbook-duo-kbd.rules).
"""
import fcntl, glob, os, sys

VID, PID = "0B05", "1B2C"
NAMES = {"off": 0, "low": 1, "med": 2, "medium": 2, "high": 3}
STATE = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "kbd-backlight-level")


def _HIDIOCSFEATURE(n):  # _IOC(READ|WRITE, 'H', 0x06, n)
    return (3 << 30) | (n << 16) | (ord("H") << 8) | 0x06


def find_node():
    """hidraw node of the keyboard's vendor interface that carries report 0x5A."""
    for h in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        dev = os.path.join(h, "device")
        try:
            uevent = open(os.path.join(dev, "uevent")).read().upper()
            desc = open(os.path.join(dev, "report_descriptor"), "rb").read()
        except OSError:
            continue
        # HID_ID=0003:00000B05:00001B2C ; descriptor contains "85 5A" (Report ID 0x5A)
        if (f"0000{VID}:0000{PID}" in uevent or f"0000{VID}:00001B2D" in uevent) and b"\x85\x5a" in desc:
            return "/dev/" + os.path.basename(h)
    sys.exit("Keyboard not found (is it docked / connected?)")


def set_level(level):
    level = max(0, min(3, level))
    buf = bytearray(16)
    buf[0:5] = bytes([0x5A, 0xBA, 0xC5, 0xC4, level])
    fd = os.open(find_node(), os.O_RDWR)
    try:
        fcntl.ioctl(fd, _HIDIOCSFEATURE(len(buf)), buf)
    finally:
        os.close(fd)
    try:
        open(STATE, "w").write(str(level))
    except OSError:
        pass
    return level


def current():
    try:
        return int(open(STATE).read())
    except (OSError, ValueError):
        return 0


def main():
    arg = (sys.argv[1] if len(sys.argv) > 1 else "cycle").lower()
    cur = current()
    if arg == "status":
        print(cur); return
    if arg in NAMES:      lvl = NAMES[arg]
    elif arg.isdigit():   lvl = int(arg)
    elif arg == "up":     lvl = min(3, cur + 1)
    elif arg == "down":   lvl = max(0, cur - 1)
    elif arg == "cycle":  lvl = (cur + 1) % 4
    else: sys.exit(__doc__)
    print(set_level(lvl))


if __name__ == "__main__":
    main()
