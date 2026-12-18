#!/usr/bin/env bash
# setup_pi_companion.sh -- turn a Raspberry Pi Zero 2W into the onboard MAVLink
# companion described in the thesis (Ch. 12, Ch. 17) and Ch. 28.
#
#   Pi UART (GPIO14/15, /dev/serial0)  <-crossed TX/RX->  Pixhawk SERIAL5 @921600 (SERIAL 4/5 connector)
#   Pi runs mavlink-routerd, reading the UART and forwarding MAVLink to the
#   ground station over the LTE/VPN interface (pi/router_pi.conf).
#
# This does NOT enable OpenRAN or a RIC: a Pi is a client, not a base station.
# LTE here carries telemetry, never the 400 Hz control loop (thesis App. C: a
# 34.7 ms round trip cannot carry a 2.5 ms loop).
#
# Run ON the Pi, as a user with sudo:
#   sudo ./setup_pi_companion.sh [GROUND_IP]
#
# GROUND_IP defaults to the bench ZeroTier ground host; set it to the real
# ground station's LTE/VPN address at deployment.
set -euo pipefail

GROUND_IP="${1:-10.173.249.142}"
PIXHAWK_BAUD="${PIXHAWK_BAUD:-921600}"

echo "== 1. Enable the reliable PL011 UART on GPIO14/15"
if ! grep -q '^enable_uart=1' /boot/firmware/config.txt 2>/dev/null; then
    echo 'enable_uart=1' | sudo tee -a /boot/firmware/config.txt
fi
# Free the PL011 from Bluetooth so /dev/serial0 is the reliable port.
if ! grep -q 'dtoverlay=disable-bt' /boot/firmware/config.txt 2>/dev/null; then
    echo 'dtoverlay=disable-bt' | sudo tee -a /boot/firmware/config.txt
fi
sudo systemctl disable --now hciuart 2>/dev/null || true

echo "== 1b. Disable the A7670/MQTT lte-telemetry path (this project uses mavlink-routerd)"
sudo systemctl disable --now lte-telemetry.service 2>/dev/null || true

echo "== 2. Install build dependencies and build mavlink-routerd"
sudo apt-get update
sudo apt-get install -y git meson ninja-build pkg-config gcc g++ systemd \
    libsystemd-dev python3-venv
if ! command -v mavlink-routerd >/dev/null; then
    ( cd /tmp && rm -rf mavlink-router && \
      git clone --depth 1 https://github.com/mavlink-router/mavlink-router.git && \
      cd mavlink-router && git submodule update --init --recursive && \
      meson setup build . -Dsystemdsystemunitdir=/usr/lib/systemd/system && \
      ninja -C build && sudo ninja -C build install )
fi

echo "== 3. Write the router configuration (forward to ${GROUND_IP})"
sudo mkdir -p /etc/mavlink-router
sed "s/^Address = .*/Address = ${GROUND_IP}/; s/^Baud = .*/Baud = ${PIXHAWK_BAUD}/" \
    "$(dirname "$0")/router_pi.conf" | sudo tee /etc/mavlink-router/main.conf >/dev/null

echo "== 4. Install and start the service"
# Debian/Bookworm: the unit is installed by the native build above, and it
# reads /etc/mavlink-router/main.conf. No unit file needs copying.
if [ ! -f /usr/lib/systemd/system/mavlink-router.service ] && \
   [ ! -f /lib/systemd/system/mavlink-router.service ]; then
    echo "ERROR: mavlink-router.service was not installed by the build." >&2
    echo "       The build log is the place to look; stop here." >&2
    exit 1
fi
sudo systemctl daemon-reload
sudo systemctl enable --now mavlink-router.service
sudo systemctl restart mavlink-router.service

echo "== 5. Verify"
sleep 2
systemctl is-active mavlink-router && echo "   router active"
echo "   UART:    /dev/serial0 @ ${PIXHAWK_BAUD} (crossed TX/RX, common GND to Pixhawk SERIAL 4/5)"
echo "   forward: MAVLink -> ${GROUND_IP}:14550 over LTE/VPN"
echo "   check on the ground station: it should see MAVLink from the Pi"
echo
echo "NOTE: the BK-7670 camera is a separate video path and is NOT part of this"
echo "      link. See pi/camera_stream.py. OpenRAN/RIC is not enabled here."
