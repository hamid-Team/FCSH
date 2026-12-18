#!/bin/sh
# firstrun.sh -- first-boot Wi-Fi setup for Raspberry Pi OS Bookworm (64-bit).
#
# WHY THIS EXISTS: Bookworm uses NetworkManager. The old pre-Imager method of
# dropping wpa_supplicant.conf on the boot partition is IGNORED by Bookworm's
# first-boot, so a card prepared that way boots but never joins the network.
# This script is run by systemd (via systemd.run= in cmdline.txt) on the first
# boot, writes a NetworkManager connection, and removes itself.
#
# The SECRETS ARE NOT IN THIS FILE. They are read from wifi.secret next to it
# on the boot partition, which you fill in with an editor and which nobody
# commits. Format (two lines, no quotes):
#
#     WIFI_SSID=my network name
#     WIFI_PSK=my password
#
# If wifi.secret is missing or empty this script leaves the card untouched and
# says so on the console, rather than creating a broken connection.
set -e
# chown on a FAT or already-root-owned path may be refused; the mode below is
# the one NetworkManager insists on, and the service runs as root anyway.
exec </dev/console >/dev/console 2>&1
echo "=== pi firstrun: configuring Wi-Fi for NetworkManager ==="

BOOT="${BOOT:-/boot/firmware}"
SECRET="$BOOT/wifi.secret"

finish() {
    # Make the first-boot hook not run again, whatever happened.
    rm -f "$BOOT/firstrun.sh"
    if [ -f "$BOOT/cmdline.txt" ]; then
        sed -i 's| systemd.run=[^ ]*||; s| systemd.run_success_action=reboot||; s| systemd.unit=kernel-command-line.target||' "$BOOT/cmdline.txt"
    fi
    systemctl reboot || true
}

if [ ! -s "$SECRET" ]; then
    echo "=== pi firstrun: no $SECRET -- Wi-Fi NOT configured, card left as is ==="
    finish
    exit 0
fi

. "$SECRET"
if [ -z "${WIFI_SSID:-}" ] || [ -z "${WIFI_PSK:-}" ]; then
    echo "=== pi firstrun: $SECRET lacks WIFI_SSID or WIFI_PSK -- nothing done ==="
    finish
    exit 0
fi

# Quote-insensitive write: the values go in as-is, PSK is not echoed.
DIR=/etc/NetworkManager/system-connections
mkdir -p "$DIR"
CON="preconfigured.nmconnection"
cat > "$DIR/$CON" <<NM
[connection]
id=preconfigured
type=wifi
autoconnect=true
autoconnect-retries=0

[wifi]
mode=infrastructure
ssid=$WIFI_SSID

[wifi-security]
key-mgmt=wpa-psk
psk=$WIFI_PSK

[ipv4]
method=auto

[ipv6]
method=auto
NM
# NetworkManager requires root-only permissions on a profile holding a PSK.
chown root:root "$DIR/$CON" 2>/dev/null || true
chmod 600 "$DIR/$CON"

systemctl enable NetworkManager
systemctl restart NetworkManager || true

# Keep the secret off the boot partition once it has been used.
rm -f "$SECRET"

echo "=== pi firstrun: profile written; rebooting to join '$WIFI_SSID' ==="
finish
