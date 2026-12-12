#!/usr/bin/env bash

set -euo pipefail
shopt -s nullglob

# Automatically detect physical mouse event devices.
MICE=()
for device in /dev/input/event*; do
    [[ -c "$device" ]] || continue
    sys_path="$(readlink -f "/sys/class/input/${device##*/}")" || continue
    [[ "$sys_path" != /sys/devices/virtual/input/* ]] || continue
    properties="$(udevadm info --query=property --name="$device")" || continue
    grep -Fxq 'ID_INPUT_MOUSE=1' <<< "$properties" || continue
    if grep -Fxq 'ID_INPUT_TOUCHPAD=1' <<< "$properties" || grep -Fxq 'ID_INPUT_POINTINGSTICK=1' <<< "$properties"; then
        continue
    fi
    MICE+=("$device")
done

if (( ${#MICE[@]} != 1 )); then
    echo "Error: expected exactly one physical mouse, found ${#MICE[@]}." >&2
    if (( ${#MICE[@]} > 0 )); then
        printf '  %s\n' "${MICE[@]}" >&2
    fi
    exit 1
fi
MOUSE="${MICE[0]}"

# Automatically detect the Scroll Lock LED.
LEDS=(/sys/class/leds/*::scrolllock/brightness)
if (( ${#LEDS[@]} != 1 )); then
    echo "Error: expected exactly one Scroll Lock LED, found ${#LEDS[@]}." >&2
    exit 1
fi
LED="${LEDS[0]}"

# Determine the absolute directory containing this script.
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"

# Start the mouse remapping script.
exec python3 "$SCRIPT_DIR/bl2-mouse-remap.py" --mouse "$MOUSE" --led "$LED"
