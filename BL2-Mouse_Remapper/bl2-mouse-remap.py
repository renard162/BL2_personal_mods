#!/usr/bin/env python3
"""Map vertical wheel detents to left clicks while Scroll Lock and RMB are on."""

import argparse
import signal
import sys
import time
from contextlib import closing
from pathlib import Path

from evdev import InputDevice, UInput
from evdev import ecodes as E

WHEEL_CODES = {E.REL_WHEEL, E.REL_WHEEL_HI_RES}


class Remapper:
    def __init__(self, output, scroll_lock):
        self.output = output
        self.scroll_lock = scroll_lock
        self.right = False
        self.left = False
        self.warned = False

    def enabled(self):
        if not self.right or self.left:
            return False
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
                    remap = self.enabled()
                if remap:
                    if event.code == E.REL_WHEEL and not self.left:
                        if pending:
                            self.output.syn()
                            pending = False
                        for _ in range(abs(event.value)):
                            self.output.write(E.EV_KEY, E.BTN_LEFT, 1)
                            self.output.syn()
                            self.output.write(E.EV_KEY, E.BTN_LEFT, 0)
                            self.output.syn()
                    continue
            self.output.write_event(event)
            pending = True
        if pending:
            self.output.syn()


def stop(_signum, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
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

    initial_led = scroll_lock()
    if initial_led not in (0, 1):
        raise ValueError(f"unexpected initial LED value: {initial_led}")
    with closing(InputDevice(str(args.mouse))) as mouse:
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
                f"Mouse: {mouse.name}; Scroll Lock: {initial_led}; keep mouse still for 2 seconds",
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
                print("Remapper running; Ctrl+C stops it.", flush=True)
                remapper = Remapper(virtual, scroll_lock)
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
