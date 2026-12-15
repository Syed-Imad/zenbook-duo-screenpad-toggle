#!/usr/bin/env python3
"""Make the Zenbook Duo (UX8406MA) keyboard's special keys work on Linux.

Why this exists: the kernel's hid-asus driver doesn't list this keyboard
(USB 0b05:1b2c), so it runs on hid-generic and never sends its Fn-row codes.
They are switched on by an ASUS handshake (feature report 0x5A + "ASUS Tech.Inc.").
After that the F-row sends codes on the vendor hidraw interface as input
report 0x5A <code>; this daemon reads them and acts.

It re-sends the handshake and restores the backlight level every time the
keyboard (re)appears, so it survives undock/dock.
"""
import fcntl, glob, os, select, struct, subprocess, sys, threading, time

VID_PIDS = ("00000B05:00001B2C", "00000B05:00001B2D")  # USB dock / Bluetooth
STATE = os.path.expanduser("~/.local/state/duo-kbd-backlight")
LEVELS = 4  # 0 off .. 3 high


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def sfeature(n):
    return (3 << 30) | (n << 16) | (ord("H") << 8) | 0x06


def find_node():
    for h in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        dev = h + "/device"
        try:
            uev = open(dev + "/uevent").read().upper()
            if not any(v in uev for v in VID_PIDS):
                continue
            if b"\x85\x5a" in open(dev + "/report_descriptor", "rb").read():
                return "/dev/" + os.path.basename(h)
        except OSError:
            pass
    return None


def send(fd, payload):
    buf = bytearray(16)
    buf[: len(payload)] = payload
    fcntl.ioctl(fd, sfeature(16), buf)


def handshake(fd):
    send(fd, bytes([0x5A]) + b"ASUS Tech.Inc.")


def get_level():
    try:
        return int(open(STATE).read()) % LEVELS
    except (OSError, ValueError):
        return 0


def set_level(fd, level):
    send(fd, bytes([0x5A, 0xBA, 0xC5, 0xC4, level]))
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    open(STATE, "w").write(str(level))


def run(*cmd):
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


_notif_id = 0


def osd(text):
    """One popup that is updated in place, so spamming a key never queues up."""
    global _notif_id
    cmd = ["notify-send", "-p", "-t", "700", "-u", "normal"]
    if _notif_id:
        cmd += ["-r", str(_notif_id)]
    r = subprocess.run(cmd + [text], capture_output=True, text=True)
    if r.returncode != 0 and _notif_id:   # stale id (popup already gone)
        _notif_id = 0
        return osd(text)
    try:
        _notif_id = int(r.stdout.strip())
    except ValueError:
        return
    _schedule_close()


_close_timer = None


def _close_popup():
    global _notif_id
    nid, _notif_id = _notif_id, 0
    if nid:
        run("gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
            "--object-path", "/org/freedesktop/Notifications",
            "--method", "org.freedesktop.Notifications.CloseNotification", str(nid))


def _schedule_close(delay=0.8):
    """GNOME ignores notify-send -t, so close the popup ourselves after a short delay."""
    global _close_timer
    if _close_timer:
        _close_timer.cancel()
    _close_timer = threading.Timer(delay, _close_popup)
    _close_timer.daemon = True
    _close_timer.start()


MAIN_BL = "intel_backlight"            # top screen (eDP-1)
SECOND_BL = "card1-eDP-2-backlight"    # bottom screen (eDP-2); asus_screenpad is a dud


def _bl_read(device):
    base = f"/sys/class/backlight/{device}/"
    return int(open(base + "brightness").read()), int(open(base + "max_brightness").read())


def _bl_write(device, value):
    """Set a backlight through systemd-logind (no root needed)."""
    run("busctl", "call", "org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
        "org.freedesktop.login1.Session", "SetBrightness", "ssu", "backlight", device, str(value))


def set_brightness(device, delta_pct):
    """Change a backlight by delta_pct of its max."""
    try:
        cur, mx = _bl_read(device)
    except OSError:
        return
    _bl_write(device, max(1, min(mx, cur + round(mx * delta_pct / 100))))


def _mirror_brightness():
    """Keep the bottom screen at the top screen's brightness, so GNOME's slider and
    auto-brightness move both. Polls one sysfs file; negligible cost."""
    last = None
    while True:
        try:
            cur, mx = _bl_read(MAIN_BL)
            if cur != last:
                cur2, mx2 = _bl_read(SECOND_BL)
                target = max(1, round(cur / mx * mx2))
                if target != cur2:
                    _bl_write(SECOND_BL, target)
                last = cur
        except OSError:
            pass  # bottom screen not present (e.g. docked)
        time.sleep(0.4)


# --- virtual keyboard (uinput) so F8 can press GNOME's move-to-monitor shortcut ---
KEY_LEFTSHIFT, KEY_LEFTMETA, KEY_UP, KEY_DOWN = 42, 125, 103, 108
_uinput = None
_f8_next = "down"   # the two screens are stacked: main on top, ScreenPad below


def _uinput_open():
    global _uinput
    if _uinput:
        return _uinput
    try:
        fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
    except OSError as e:
        log("uinput unavailable (F8 disabled):", e)
        return None
    UI_SET_EVBIT, UI_SET_KEYBIT, UI_DEV_CREATE = 0x40045564, 0x40045565, 0x5501
    fcntl.ioctl(fd, UI_SET_EVBIT, 1)  # EV_KEY
    for k in (KEY_LEFTSHIFT, KEY_LEFTMETA, KEY_UP, KEY_DOWN):
        fcntl.ioctl(fd, UI_SET_KEYBIT, k)
    # struct uinput_user_dev: name[80], id{bus,vendor,product,version}, ff_effects_max, abs*[64]x4
    dev = struct.pack("80sHHHHi", b"duo-keys virtual keyboard", 0x06, 0x1, 0x1, 1, 0) + bytes(4 * 64 * 4)
    os.write(fd, dev)
    fcntl.ioctl(fd, UI_DEV_CREATE)
    time.sleep(0.4)  # let the compositor notice the new device
    _uinput = fd
    return fd


def _key(fd, code, down):
    os.write(fd, struct.pack("llHHi", 0, 0, 1, code, 1 if down else 0))
    os.write(fd, struct.pack("llHHi", 0, 0, 0, 0, 0))  # EV_SYN


def move_window_to_other_screen():
    """Super+Shift+Down / Up. Alternates, since we can't see which screen the window is on."""
    global _f8_next
    fd = _uinput_open()
    if not fd:
        return
    arrow = KEY_DOWN if _f8_next == "down" else KEY_UP
    _f8_next = "up" if _f8_next == "down" else "down"
    for k in (KEY_LEFTMETA, KEY_LEFTSHIFT, arrow):
        _key(fd, k, True); time.sleep(0.02)
    for k in (arrow, KEY_LEFTSHIFT, KEY_LEFTMETA):
        _key(fd, k, False); time.sleep(0.02)


def on_code(fd, code):
    if code == 0xC7:  # keyboard backlight
        lvl = (get_level() + 1) % LEVELS
        set_level(fd, lvl)
        osd(f"Keyboard backlight: {['off', 'low', 'medium', 'high'][lvl]}")
    elif code in (0x10, 0x20):  # brightness down / up (both screens)
        step = -5 if code == 0x10 else 5
        for dev in (MAIN_BL, SECOND_BL):
            set_brightness(dev, step)
    elif code == 0x7C:  # mic mute
        run("wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle")
        out = subprocess.run(["wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"],
                             capture_output=True, text=True).stdout
        osd("Microphone muted" if "MUTED" in out else "Microphone on")
    elif code == 0x7E:  # F11: emoji picker (press again to close)
        if subprocess.run(["pkill", "-f", "ibus-ui-emojier"]).returncode != 0:
            subprocess.Popen(["gtk-launch", "org.freedesktop.IBus.Panel.Emojier"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif code == 0x86:  # F12 (MyASUS key): manually flip the ScreenPad
        apply = os.path.expanduser("~/.local/bin/apply-screenpad.py")
        cur = subprocess.run([apply, "status"], capture_output=True, text=True).stdout.strip()
        new = "on" if cur == "off" else "off"
        ov = os.path.expanduser("~/.local/state/screenpad-override")
        os.makedirs(os.path.dirname(ov), exist_ok=True)
        open(ov, "w").write(new)   # tell screenpad-toggle.sh not to undo this
        osd(f"Bottom screen: {new}")
        subprocess.Popen([apply, new], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    elif code == 0x9C:  # F8: move focused window to the other screen
        move_window_to_other_screen()
    elif code != 0:
        log(f"unhandled key code {code:#04x}")


def session(path):
    fd = os.open(path, os.O_RDWR)
    try:
        handshake(fd)
        set_level(fd, get_level())
        log("keyboard ready:", path)
        while True:
            r, _, _ = select.select([fd], [], [], 5)
            if not r:
                continue
            data = os.read(fd, 64)
            if len(data) >= 2 and data[0] == 0x5A and data[1] != 0:
                on_code(fd, data[1])
    finally:
        os.close(fd)


def main():
    _uinput_open()  # create the virtual keyboard now so F8 responds instantly
    threading.Thread(target=_mirror_brightness, daemon=True).start()
    while True:
        path = find_node()
        if path:
            try:
                session(path)
            except OSError as e:  # unplugged / permission race
                log("lost keyboard:", e)
        time.sleep(2)


if __name__ == "__main__":
    main()
