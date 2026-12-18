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

mkdir -p /etc/ppp/peers
cat > /etc/ppp/peers/a7670 <<PEER
/dev/ttyUSB2 115200
noauth
noipdefault
usepeerdns
persist
maxfail 0
holdoff 10
connect '/usr/sbin/chat -v -s -S -f /etc/ppp/a7670-chat'
PEER
# NOTE: no defaultroute / replacedefaultroute. With them, ppp0 becomes the
# default route and, when the carrier DNS is slow, every lookup on the Pi
# breaks (this happened with usb0 earlier the same day).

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

pkill pppd 2>/dev/null || true
sleep 1
/usr/sbin/pppd call a7670

# Wait for the interface, then route ONLY the ground station through it.
i=0
while [ $i -lt 20 ]; do
    ip -4 addr show ppp0 >/dev/null 2>&1 && break
    sleep 1; i=$((i+1))
done
if ! ip -4 addr show ppp0 >/dev/null 2>&1; then
    echo "FAIL: ppp0 did not come up; see /var/log/syslog (pppd lines)" >&2
    exit 1
fi

PEER_IP=$(ip route show dev ppp0 | awk '/proto kernel/ {print $1; exit}')
ip route replace "$GROUND_IP" via "$PEER_IP" dev ppp0
echo "ppp0 up:"
ip -4 -br addr show ppp0
echo "route to ground station:"
ip route get "$GROUND_IP"

# KNOWN GAP (2026-12-18): the ground station address used by the thesis
# (10.173.249.142) is a ZeroTier address. The route above sends it out of
# ppp0, but the ZeroTier tunnel does not re-form over LTE on its own here, so
# ping to that address returns nothing. The LTE path itself is proven:
#   curl --interface ppp0 https://api.ipify.org  -> 200 (public 24.114.99.112)
# Closing that gap means letting ZeroTier use ppp0 for its own traffic, which
# is a VPN configuration change, not a router change.
