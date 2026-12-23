#!/usr/bin/env bash
# Watch what the kernel sees when the Pixhawk is plugged in.
#
# Run this FIRST in its own terminal, then plug the flight controller's USB
# cable into the laptop. It prints every USB event with a timestamp, and every
# device node that appears, so the report afterwards can say exactly what
# happened rather than "it didn't work".
#
# Usage (it needs sudo to read the kernel log):
#     sudo bash scripts/usb_watch.sh

set -u
OUT="${1:-/tmp/opencode/usb_watch.log}"
mkdir -p "$(dirname "$OUT")"

if [ "$(id -u)" -ne 0 ]; then
    echo "needs root to read the kernel log:  sudo bash $0" >&2
    exit 1
fi

# Remember what is already on the bus, so only NEW devices are reported.
before="$(lsusb 2>/dev/null)"
echo "== write log: $OUT"
echo "== start $(date -Is). Existing ACM/USB serial nodes before plugging:"
ls /dev/ttyACM* /dev/serial/by-id/* 2>/dev/null | sed 's/^/     /' || echo "     (none)"

# -w follows, -t adds human timestamps. Filter to what a Pixhawk would produce:
# the usb core, the cdc_acm driver, and the tty layer.
dmesg -wT 2>/dev/null | while IFS= read -r line; do
    case "$line" in
        *usb*|*cdc_acm*|*ttyACM*|*Pixhawk*|*1209*|*5741*)
            printf '%s\n' "$line" | tee -a "$OUT"
            case "$line" in
                *ttyACM*)
                    after="$(lsusb 2>/dev/null)"
                    newdev="$(comm -13 <(printf '%s\n' "$before") <(printf '%s\n' "$after"))"
                    [ -n "$newdev" ] && printf '   NEW DEVICE: %s\n' "$newdev" | tee -a "$OUT"
                    ;;
            esac
            ;;
    esac
done
