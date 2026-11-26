#!/bin/bash
# One-shot installer put on the boot partition by the laptop.
# Installs and enables the SERIAL2 link check, then removes itself.
set -e
install -m 644 /boot/firmware/serial2-link-check.service \
        /etc/systemd/system/serial2-link-check.service
systemctl daemon-reload
systemctl enable serial2-link-check.service
# Run it now so the result is visible immediately.
systemctl start serial2-link-check.service || true
journalctl -u serial2-link-check.service -n 40 --no-pager || true
# Clean up so this does not run again.
rm -f /boot/firmware/install_serial2_check.sh /boot/firmware/serial2-link-check.service
