#!/bin/sh
# install-mavlink-router.sh -- first-boot installer (one-shot).
#
# Runs once on the Pi after the rootfs becomes writable. Builds mavlink-routerd
# from source (native build, so the installed unit has Debian paths), installs
# the configuration the laptop wrote to the boot partition, and enables the
# service. Idempotent: re-running does the same thing.
set -eu
LOG=/var/log/pi-mavlink-router-install.log
echo "== install started $(date -u) ==" >>"$LOG"

apt-get update >>"$LOG" 2>&1 || { echo "APT UPDATE FAILED" >>"$LOG"; exit 1; }
apt-get install -y --no-install-recommends git meson ninja-build pkg-config \
    gcc g++ libsystemd-dev python3-venv >>"$LOG" 2>&1 || {
    echo "APT INSTALL FAILED" >>"$LOG"; exit 1; }

rm -rf /usr/local/src/mavlink-router
git clone --depth 1 https://github.com/mavlink-router/mavlink-router.git \
    /usr/local/src/mavlink-router >>"$LOG" 2>&1
cd /usr/local/src/mavlink-router
git submodule update --init --recursive >>"$LOG" 2>&1
meson setup build . -Dsystemdsystemunitdir=/usr/lib/systemd/system >>"$LOG" 2>&1
ninja -C build >>"$LOG" 2>&1
ninja -C build install >>"$LOG" 2>&1

mkdir -p /etc/mavlink-router
cp /boot/firmware/mavlink-router.conf /etc/mavlink-router/main.conf

systemctl daemon-reload
systemctl enable mavlink-router.service >>"$LOG" 2>&1
systemctl restart mavlink-router.service >>"$LOG" 2>&1 || true

echo "== install finished $(date -u) ==" >>"$LOG"
systemctl disable pi-mavlink-router-install.service >>"$LOG" 2>&1 || true
rm -f /etc/systemd/system/pi-mavlink-router-install.service
rm -f /boot/firmware/pi-mavlink-router-install.sh
