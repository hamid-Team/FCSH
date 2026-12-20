#!/bin/sh
# Bring up LTE over PPP on the BK-7670 (SIMCOM A7670) and keep Wi-Fi as the
# DEFAULT route. Only the ground station address is sent through LTE.
#
# Why PPP and not RNDIS: this firmware (A7670SA-LASA V1.11.2) has no
# AT+USBNET / AT+GTRNDIS, so usb0 comes up with no gateway and carries nothing.
# PPP over the AT port works and gets the carrier address (10.177.205.82).
#
# Verified 2026-12-18:
#   AT+CPIN: READY ; AT+CSQ: 19,99 ; AT+CGATT: 1 ; AT+CGACT: 1,1
#   AT+HTTPACTION: 0,200,13   (the modem itself fetched a URL over LTE)
#   pppd -> local IP 10.177.205.82, curl --interface ppp0 -> 200
#
# Run: sudo ./lte_ppp_setup.sh [GROUND_IP]
set -e
GROUND_IP="${1:-10.173.249.142}"
APN="${APN:-ltemobile.apn}"

# The AT port is NOT always /dev/ttyUSB2. The A7670's interfaces are assigned in
# an order that changes between enumerations (one boot put AT on ttyUSB2, the
# next put a PPP data session there and AT on ttyUSB1). Hard-coding the port is
# what produced days of "Connect script failed" from a healthy modem, so the
# port is discovered by asking each one for its identity.
AT_DEV="${AT_DEV:-}"
if [ -z "$AT_DEV" ]; then
    AT_DEV=$(python3 "$(dirname "$0")/find_at_port.py" --quiet 2>/dev/null || true)
fi
if [ -z "$AT_DEV" ]; then
    echo "FAIL: no AT port answered among /dev/ttyUSB0..3." >&2
    echo "  The modem may need a power cycle, or another process holds it:" >&2
    echo "    sudo fuser -v /dev/ttyUSB*" >&2
    echo "  Diagnose with: sudo python3 $0/../find_at_port.py" >&2
    exit 1
fi
echo "AT port: $AT_DEV"

mkdir -p /etc/ppp/peers
cat > /etc/ppp/peers/a7670 <<PEER
$AT_DEV 115200
noauth
noipdefault
usepeerdns
persist
maxfail 0
holdoff 10
lcp-echo-failure 10
lcp-echo-interval 6
connect '/usr/sbin/chat -v -s -S -f /etc/ppp/a7670-chat'
PEER
# NOTE: no defaultroute / replacedefaultroute. With them, ppp0 becomes the
# default route and, when the carrier DNS is slow, every lookup on the Pi
# breaks (this happened with usb0 earlier the same day).
#
# lcp-echo-failure 10 / interval 6 is the dead-link detector taken from
# uavpal/disco4g (read, not copied: that project has no licence). It asks:
# after 10 unanswered echo requests 6 s apart, about 60 s of silence, pppd
# tears the link down and, with persist, redials. Without it a bearer that
# has gone quiet still looks connected, which is exactly the failure mode
# this project measured on the modem itself.

cat > /etc/ppp/a7670-chat <<CHAT
ABORT 'BUSY'
ABORT 'NO ANSWER'
ABORT 'ERROR'
ABORT 'NO CARRIER'
'' AT
OK ATE0
OK 'AT+CGDCONT=1,"IP","$APN"'
OK ATD*99#
CONNECT ''
CHAT
chmod 600 /etc/ppp/peers/a7670 /etc/ppp/a7670-chat

# Stop any previous session and WAIT for it to release the AT port. Dialling
# over a port that the old pppd has not released yet silently produces no
# interface; that is what made the first run of this script fail.
pkill pppd 2>/dev/null || true
i=0
while pgrep pppd >/dev/null 2>&1 && [ $i -lt 15 ]; do
    sleep 1; i=$((i+1))
done

/usr/sbin/pppd call a7670

# Wait for the interface to carry an address (not just to appear).
# `ip -br addr show ppp0` exits 0 even when the device is absent, so test for
# the address itself.
i=0
ADDR=""
while [ $i -lt 45 ]; do
    ADDR=$(ip -4 -br addr show ppp0 2>/dev/null | awk '{for (j=3; j<=NF; j++) if ($j ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/) {print $j; exit}}')
    [ -n "$ADDR" ] && break
    sleep 1; i=$((i+1))
done
if [ -z "$ADDR" ]; then
    echo "FAIL: ppp0 has no address after 45 s." >&2
    echo "  pppd may still be dialling; check: sudo journalctl --since -5min | grep pppd" >&2
    exit 1
fi

echo "ppp0 up:"
ip -4 -br addr show ppp0

# DO NOT pin the ground station address to ppp0.
#
# This script used to run
#     ip route replace $GROUND_IP via <peer> dev ppp0
# on the theory that the ground route should leave through the cellular
# interface. That was wrong, and it is what kept the link down: the ground
# station address is a ZeroTier address, and ZeroTier carries its own UDP path
# between peers. Forcing the address to one interface fights the overlay's own
# routing, so every ping through ppp0 failed while the overlay was healthy.
#
# Measured 2026-12-19, with the pin in place and then removed:
#     ping -I ppp0       10.173.249.142 -> 0/3         (pinned to ppp0)
#     ping -I ztxoodryfo 10.173.249.142 -> 3/3, 41 ms  (overlay's own path)
#     ping               10.173.249.142 -> 3/3, 23 ms  (pin removed)
#
# Any pin left by an older run is removed here, so re-running repairs a machine.
if ip route show exact "$GROUND_IP" 2>/dev/null | grep -q "dev ppp0"; then
    ip route del "$GROUND_IP" dev ppp0 2>/dev/null || true
    echo "removed a stale route that pinned $GROUND_IP to ppp0"
fi

echo "route to ground station (ZeroTier decides the path):"
ip route get "$GROUND_IP" 2>/dev/null || true

# The model: LTE provides the bearer, ZeroTier chooses the path. What this
# script must guarantee is that the bearer exists AND carries traffic.
printf 'bearer check (curl over ppp0): '
code=$(curl -s -o /dev/null -w "%{http_code}" --interface ppp0 -m 10 \
       https://api.ipify.org 2>/dev/null)
echo "${code:-timeout}"
if [ "${code:-000}" != "200" ]; then
    echo "WARNING: ppp0 did not reach the internet (HTTP ${code:-timeout})." >&2
    echo "         The interface is up but carrying nothing; the supervisor" >&2
    echo "         will report LOST. Do not describe the link as working." >&2
fi
