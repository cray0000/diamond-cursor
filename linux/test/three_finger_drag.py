"""Replay gestures on an isolated five-slot touchpad using umockdev and the built libinput."""
import argparse
import ctypes as c
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import tempfile
import time

NODE = "/dev/input/event252"
# Public Linux evdev and libinput enum values.
BTN_LEFT = 0x110
POINTER_MOTION, POINTER_BUTTON, POINTER_SCROLL_FINGER = 400, 402, 405
SWIPE_BEGIN, SWIPE_UPDATE, SWIPE_END = 800, 801, 802


def describe_pad(directory):
    # Only this fake event node exists in the testbed. Advertise type-B slots,
    # touch positions, tracking IDs and the usual touchpad tool-count buttons.
    device = """P: /devices/virtual/input/input252/event252
N: input/event252
E: DEVNAME=/dev/input/event252
E: SUBSYSTEM=input
E: ID_INPUT=1
E: ID_INPUT_TOUCHPAD=1
E: MAJOR=13
E: MINOR=252
A: dev=13:252
L: device=../../input252

P: /devices/virtual/input/input252
E: SUBSYSTEM=input
A: name=Test Multitouch Pad
A: properties=5
"""
    (directory / "pad.dev").write_text(device)
    def bits(indices, size):
        return sum(1 << n for n in indices).to_bytes(size, "little")

    records = []
    def ioctl(name, result, data):
        records.append(f"{name} {result} {data.hex()}")
    ioctl("EVIOCGVERSION", 0, struct.pack("=I", 0x10001))
    ioctl("EVIOCGID", 0, struct.pack("=4H", 0x18, 0x1234, 1, 1))
    for name, value in (("NAME", b"Test Multitouch Pad"), ("PHYS", b"test/input0")):
        ioctl("EVIOCG" + name + "(0)", len(value) + 1, value.ljust(255, b"\0"))
    ioctl("EVIOCGPROP(0)", 8, bits([0, 2], 8))
    ioctl("EVIOCGBIT(0)", 8, bits([0, 1, 3], 8))
    keys = [0x110, 0x145, 0x14a, 0x14d, 0x14e, 0x14f]
    ioctl("EVIOCGBIT(1)", 96, bits(keys, 96))
    axes = {0: (6000, 48), 1: (4000, 48), 47: (4, 0), 53: (6000, 48),
            54: (4000, 48), 57: (65535, 0)}
    ioctl("EVIOCGBIT(3)", 8, bits(axes, 8))
    for kind, length in ((2, 8), (4, 8), (5, 8), (17, 8), (18, 8), (21, 16)):
        ioctl(f"EVIOCGBIT({kind})", length, bytes(length))
    for kind, length in (("KEY", 96), ("LED", 8), ("SW", 8)):
        ioctl(f"EVIOCG{kind}(0)", length, bytes(length))
    for axis, (maximum, resolution) in axes.items():
        ioctl(f"EVIOCGABS({axis})", 0, struct.pack("=6i", 0, 0, maximum, 0, 0, resolution))
        if axis > 47:
            empty = -1 if axis == 57 else 0
            ioctl("EVIOCGMTSLOTS(0)", 0, struct.pack("=6i", axis, *([empty] * 5)))
    (directory / "pad.ioctl").write_text("\n".join(records) + "\n")


def write_gesture(path, fingers, delay, dx, dy):
    events = []
    start = time.monotonic()
    def event(t, kind, code, value):
        events.append(f"E: {start+t:.6f} {kind:04x} {code:04x} {value}")

    event(0, 0, 0, 0)
    t = .2
    tool_key = {2: 0x14d, 3: 0x14e, 4: 0x14f}[fingers]
    for slot in range(fingers):
        event(t, 3, 47, slot)
        event(t, 3, 57, slot + 1)
        event(t, 3, 53, 1600 + 400 * slot)
        event(t, 3, 54, 1500)
    event(t, 1, 0x14a, 1)
    event(t, 1, tool_key, 1)
    event(t, 3, 0, 1600)
    event(t, 3, 1, 1500)
    event(t, 0, 0, 0)
    t += delay
    for frame in range(1, 16):
        for slot in range(fingers):
            event(t, 3, 47, slot)
            event(t, 3, 53, 1600 + 400 * slot + dx * frame)
            event(t, 3, 54, 1500 + dy * frame)
        event(t, 3, 0, 1600 + dx * frame)
        event(t, 3, 1, 1500 + dy * frame)
        event(t, 0, 0, 0)
        t += .008
    for slot in range(fingers):
        event(t, 3, 47, slot)
        event(t, 3, 57, -1)
    event(t, 1, tool_key, 0)
    event(t, 1, 0x14a, 0)
    event(t, 0, 0, 0)
    path.write_text("\n".join(events) + "\n")


def probe(library, fingers, dx, dy, natural):
    root = Path(os.environ["UMOCKDEV_DIR"])
    db = root / "run/udev/data"
    db.mkdir(parents=True, exist_ok=True)
    (db / "c13:252").write_text("I:1\nE:ID_INPUT=1\nE:ID_INPUT_TOUCHPAD=1\nV:1\n")
    lib = c.CDLL(str(library))
    ptr = c.c_void_p
    def api(name, result, *args):
        func = getattr(lib, "libinput_" + name)
        func.restype, func.argtypes = result, args
        return func

    open_fn = c.CFUNCTYPE(c.c_int, c.c_char_p, c.c_int, ptr)
    close_fn = c.CFUNCTYPE(None, c.c_int, ptr)
    class Interface(c.Structure):
        _fields_ = [("open", open_fn), ("close", close_fn)]
    def open_mock(path, flags, _):
        if path != NODE.encode():
            return -1
        try:
            return os.open(path, flags)
        except OSError as error:
            return -error.errno

    interface = Interface(open_fn(open_mock),
                          close_fn(lambda fd, _: os.close(fd)))
    ctx = api("path_create_context", ptr, c.POINTER(Interface), ptr)(c.byref(interface), None)
    device = api("path_add_device", ptr, ptr, c.c_char_p)(ctx, NODE.encode())
    assert device and api("device_config_3fg_drag_get_finger_count", c.c_int, ptr)(device) == 5
    assert api("device_config_3fg_drag_get_enabled", c.c_int, ptr)(device) == 1
    for name, value in (("tap_set_enabled", 1), ("tap_set_drag_enabled", 0),
                        ("scroll_set_natural_scroll_enabled", int(natural))):
        assert api("device_config_" + name, c.c_int, ptr, c.c_int)(device, value) == 0
    fd = api("get_fd", c.c_int, ptr)(ctx)
    dispatch = api("dispatch", c.c_int, ptr)
    get_event = api("get_event", ptr, ptr)
    kind = api("event_get_type", c.c_int, ptr)
    pointer = api("event_get_pointer_event", ptr, ptr)
    button = api("event_pointer_get_button", c.c_uint, ptr)
    state = api("event_pointer_get_button_state", c.c_int, ptr)
    gesture = api("event_get_gesture_event", ptr, ptr)
    count = api("event_gesture_get_finger_count", c.c_int, ptr)
    swipe_deltas = [api("event_gesture_get_" + field, c.c_double, ptr)
                    for field in ("dx", "dy", "dx_unaccelerated", "dy_unaccelerated")]
    scroll_has_axis = api("event_pointer_has_axis", c.c_int, ptr, c.c_int)
    scroll_value = api("event_pointer_get_scroll_value", c.c_double, ptr, c.c_int)
    destroy = api("event_destroy", None, ptr)
    seen = []
    swipe_motion = [0.0] * 4
    scroll_motion = [0.0] * 2
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        select.select([fd], [], [], .05)
        assert dispatch(ctx) == 0
        while event := get_event(ctx):
            typ = kind(event)
            if typ == POINTER_BUTTON:
                seen.append(("button", button(pointer(event)), state(pointer(event))))
            elif SWIPE_BEGIN <= typ <= SWIPE_END:
                seen.append(("swipe", typ, count(gesture(event))))
                if typ == SWIPE_UPDATE:
                    for i, delta in enumerate(swipe_deltas):
                        swipe_motion[i] += delta(gesture(event))
            elif typ in (POINTER_MOTION, POINTER_SCROLL_FINGER):
                seen.append(("motion" if typ == POINTER_MOTION else "scroll",))
                if typ == POINTER_SCROLL_FINGER:
                    for i, axis in enumerate((1, 0)):  # horizontal, vertical
                        if scroll_has_axis(pointer(event), axis):
                            scroll_motion[i] += scroll_value(pointer(event), axis)
            destroy(event)
    api("unref", ptr, ptr)(ctx)
    def sign(value):
        return (value > 0) - (value < 0)

    if fingers == 3:
        assert [e for e in seen if e[0] != "motion"] == [("button", BTN_LEFT, 1), ("button", BTN_LEFT, 0)], seen
        assert seen[0][0] == seen[-1][0] == "button" and ("motion",) in seen, seen
    elif fingers == 4:
        assert seen[0] == ("swipe", SWIPE_BEGIN, 4) and seen[-1] == ("swipe", SWIPE_END, 4), seen
        assert all(e[0] == "swipe" for e in seen), seen
        assert all(e[2] == 4 for e in seen), seen
        overview_up = os.environ.get("DIAMOND_CURSOR_SWIPE_UP_FOR_OVERVIEW") == "1"
        expected_y = -dy if overview_up and not natural else dy
        assert list(map(sign, swipe_motion)) == [sign(dx), sign(expected_y)] * 2, swipe_motion
    else:
        assert seen and all(e == ("scroll",) for e in seen), seen
        direction = -1 if natural else 1
        assert list(map(sign, scroll_motion)) == [sign(dx) * direction, sign(dy) * direction], scroll_motion


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("library", type=Path)
    parser.add_argument("--probe", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--motion", type=int, nargs=2, help=argparse.SUPPRESS)
    parser.add_argument("--natural", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    library = args.library.resolve(strict=True)
    if args.probe:
        probe(library, args.probe, *args.motion, args.natural)
    else:
        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            describe_pad(directory)
            def replay(label, fingers, dx, dy, *, delay=.008, overview_up=False, natural=False):
                write_gesture(directory / "gesture", fingers, delay, dx, dy)
                env = dict(os.environ, DIAMOND_CURSOR_SWIPE_UP_FOR_OVERVIEW=str(int(overview_up)))
                subprocess.run(["umockdev-run", "-d", "pad.dev", "-i", NODE + "=pad.ioctl",
                                "-e", NODE + "=gesture", "--", sys.executable, Path(__file__).resolve(),
                                library, "--probe", str(fingers), "--motion", str(dx), str(dy),
                                *(["--natural"] if natural else [])], cwd=directory, env=env, check=True, timeout=10)
                print(label, "passed", flush=True)

            replay("fast drag", 3, 74, 0, overview_up=True)
            replay("slow drag", 3, 16, 0, delay=.24)
            replay("default workspace swipe", 4, 74, 0)
            replay("default overview swipe", 4, 0, -65)
            replay("overview up", 4, 0, -65, overview_up=True)
            replay("overview down", 4, 0, 65, overview_up=True)
            replay("overview up with natural scrolling", 4, 0, -65, overview_up=True, natural=True)
            replay("workspace swipe left", 4, -74, 0, overview_up=True)
            replay("workspace swipe right", 4, 74, 0, overview_up=True)
            replay("horizontal scroll", 2, 55, 0, overview_up=True)
            replay("vertical scroll", 2, 0, 55, overview_up=True)
            replay("natural vertical scroll", 2, 0, 55, overview_up=True, natural=True)
