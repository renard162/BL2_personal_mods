#!/usr/bin/env python3
"""Map vertical wheel detents to left clicks or E while Scroll Lock is enabled."""

import argparse
import signal
import sys
import time
from contextlib import ExitStack, closing
from pathlib import Path

from evdev import InputDevice, UInput
from evdev import ecodes as E

WHEEL_CODES = {E.REL_WHEEL, E.REL_WHEEL_HI_RES}

SHORTCUT_HELP = """Mouse wheel shortcuts
---------------------
Scroll Lock: global remapper toggle. OFF disables all remapping.

Scroll Lock ON + hold RMB + wheel up/down
    Left mouse click per wheel detent (LMB must be released).

Scroll Lock ON + Caps Lock ON + wheel up/down
    Press and release E per wheel detent (RMB must be released).

All other combinations: normal mouse wheel scrolling.
Ctrl+C: stop the remapper and restore normal mouse input."""


class Remapper:
    def __init__(self, output, scroll_lock, keyboard_output, caps_lock):
        self.output = output
        self.scroll_lock = scroll_lock
        self.keyboard_output = keyboard_output
        self.caps_lock = caps_lock
        self.right = False
        self.left = False
        self.warned = False

    def enabled(self):
        try:
            value = self.scroll_lock()
            if value not in (0, 1):
                raise ValueError(f"unexpected LED value: {value}")
            self.warned = False
            return value == 1
        except (OSError, ValueError) as exc:
            if not self.warned:
                print(
                    f"Scroll Lock unavailable; passing wheel through: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
                self.warned = True
            return False

    def frame(self, events):
        remap = None
        pending = False
        for event in events:
            if event.type == E.EV_KEY:
                if event.code == E.BTN_RIGHT:
                    self.right = bool(event.value)
                elif event.code == E.BTN_LEFT:
                    self.left = bool(event.value)
            if event.type == E.EV_REL and event.code in WHEEL_CODES:
                # Decide once per wheel frame, including both high-res and legacy events.
                if remap is None:
                    if not self.enabled():
                        remap = "pass"
                    elif self.right and not self.left:
                        remap = "click"
                    elif not self.right and self.caps_lock():
                        remap = "interact"
                    else:
                        remap = "pass"
                if remap != "pass":
                    if event.code == E.REL_WHEEL and (
                        remap == "interact" or not self.left
                    ):
                        if pending:
                            self.output.syn()
                            pending = False
                        target, key = (
                            (self.output, E.BTN_LEFT)
                            if remap == "click"
                            else (self.keyboard_output, E.KEY_E)
                        )
                        for _ in range(abs(event.value)):
                            target.write(E.EV_KEY, key, 1)
                            target.syn()
                            target.write(E.EV_KEY, key, 0)
                            target.syn()
                    continue
            self.output.write_event(event)
            pending = True
        if pending:
            self.output.syn()


def stop(_signum, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=SHORTCUT_HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--mouse",
        required=True,
        type=Path,
        help="physical mouse /dev/input/by-id/...-event-mouse",
    )
    parser.add_argument(
        "--led",
        required=True,
        type=Path,
        help="/sys/class/leds/...::scrolllock/brightness",
    )
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)

    def scroll_lock():
        return int(args.led.read_text().strip())

    # Use the Caps Lock LED of the same keyboard selected by the launcher.
    led_name = args.led.parent.name
    if not led_name.endswith("::scrolllock"):
        raise ValueError("--led must point to a ::scrolllock/brightness file")
    caps_led = args.led.parent.with_name(
        led_name.removesuffix("::scrolllock") + "::capslock"
    ) / args.led.name
    caps_warned = False

    def caps_lock():
        nonlocal caps_warned
        try:
            value = int(caps_led.read_text().strip())
            if value not in (0, 1):
                raise ValueError(f"unexpected LED value: {value}")
            caps_warned = False
            return value == 1
        except (OSError, ValueError) as exc:
            if not caps_warned:
                print(
                    f"Caps Lock unavailable; passing wheel through: {exc}",
                    file=sys.stderr,
                    flush=True,
                )
                caps_warned = True
            return False

    initial_led = scroll_lock()
    initial_caps = caps_lock()
    if initial_led not in (0, 1):
        raise ValueError(f"unexpected initial LED value: {initial_led}")
    with ExitStack() as stack:
        mouse = stack.enter_context(closing(InputDevice(str(args.mouse))))
        caps = mouse.capabilities()
        if not {E.BTN_LEFT, E.BTN_RIGHT}.issubset(caps.get(E.EV_KEY, [])) or not {
            E.REL_X,
            E.REL_Y,
            E.REL_WHEEL,
        }.issubset(caps.get(E.EV_REL, [])):
            raise ValueError(
                "Selected input device is not a compatible relative mouse with a legacy vertical wheel"
            )
        if mouse.active_keys():
            raise RuntimeError("Release all mouse buttons before starting")
        # Advertise a standard keyboard key range so udev/X11 recognizes it as a keyboard.
        # Only KEY_E is ever emitted; physical keyboard events are not intercepted.
        keyboard_output = stack.enter_context(
            UInput(
                {E.EV_KEY: list(range(E.KEY_ESC, E.KEY_SPACE + 1))},
                name="BL2 Virtual Keyboard",
            )
        )
        with UInput.from_device(
            mouse,
            name="BL2 Virtual Mouse",
            vendor=mouse.info.vendor,
            product=mouse.info.product,
            version=mouse.info.version,
            bustype=mouse.info.bustype,
            input_props=mouse.input_props(),
        ) as virtual:
            print(
                f"Mouse: {mouse.name}; Scroll Lock: {initial_led}; Caps Lock: {int(initial_caps)}; keep mouse still for 2 seconds",
                flush=True,
            )
            time.sleep(
                2
            )  # Allow udev and the graphical session to discover the virtual mouse.
            # Discard queued physical events from before the grab; X11 already received them.
            try:
                while True:
                    list(mouse.read())
            except BlockingIOError:
                pass
            if mouse.active_keys():
                raise RuntimeError("Release all mouse buttons before starting")
            with mouse.grab_context():
                if mouse.active_keys():
                    raise RuntimeError(
                        "Mouse button pressed during startup; restart with buttons released"
                    )
                print(f"\n{SHORTCUT_HELP}\n\nRemapper running.", flush=True)
                remapper = Remapper(virtual, scroll_lock, keyboard_output, caps_lock)
                frame = []
                for event in mouse.read_loop():
                    if event.type == E.EV_SYN and event.code == E.SYN_DROPPED:
                        raise RuntimeError(
                            "Input queue overflow; stopping to restore the physical mouse"
                        )
                    if event.type == E.EV_SYN and event.code == E.SYN_REPORT:
                        remapper.frame(frame)
                        frame.clear()
                    else:
                        frame.append(event)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Remapper stopped.", flush=True)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Remapper stopped: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
