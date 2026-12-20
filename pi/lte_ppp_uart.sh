#!/bin/sh
# Establish LTE over the modem's CN101 UART (FTDI adapter), not USB/RNDIS.
#
# WHY THIS EXISTS. The A7670 breakout has a 7-pin header (CN101) with a 3.3 V
# TTL UART, and its manual requires VCC 5-10 V at 2 A. Fed from the Pi's USB
# port (500 mA) the module could not hold a session: it re-dialled constantly,
# refused ATD*99#, and its AT interpreter appeared to hang. With an external
# 5 V / 2 A supply on CN101 V and a plain UART, `ATD*99#` returns
# `CONNECT 115200` on the first attempt and PPP comes straight up.
#
# THE OTHER TRAP: a modem left in PPP data mode silently ignores AT commands.
# Every dial must first escape with `+++` (1 s guard either side) and `ATH`,
# otherwise chat gets no reply and pppd reports "Connect script failed".
#
# Measured 2026-12-20, after this change:
#   ppp0 = 10.187.146.177, curl --interface ppp0 -> 200,
#   public 24.114.93.181, RTT 39.5/43.3/49.7 ms.
#
# Usage: sudo ./lte_ppp_uart.sh [APN]
set -eu
APN="${APN:-${1:-ltemobile.apn}}"
DEV="${DEV:-/dev/ttyUSB0}"     # FTDI adapter; fix its name with udev at deploy
PEER=a7670-uart

if [ ! -e "$DEV" ]; then
    echo "FAIL: $DEV absent (is the USB-serial adapter plugged in?)" >&2
    exit 1
fi

cat > "/etc/ppp/peers/$PEER" <<PEEREOF
$DEV 115200
noauth
noipdefault
usepeerdns
persist
maxfail 0
holdoff 10
lcp-echo-failure 10
lcp-echo-interval 6
connect '/usr/sbin/chat -v -s -S -f /etc/ppp/$PEER-chat'
PEEREOF

cat > "/etc/ppp/$PEER-chat" <<CHATEOF
ABORT 'BUSY'
ABORT 'NO ANSWER'
ABORT 'ERROR'
ABORT 'NO CARRIER'
'' AT
OK ATE0
OK 'AT+CGDCONT=1,"IP","$APN"'
OK ATD*99#
CONNECT ''
CHATEOF
chmod 600 "/etc/ppp/peers/$PEER" "/etc/ppp/$PEER-chat"

pkill pppd 2>/dev/null || true
sleep 2

# Leave any previous data session, or every AT command below is swallowed.
python3 - "$DEV" <<'PY'
import os, sys, termios, time
dev = sys.argv[1]
fd = os.open(dev, os.O_RDWR | os.O_NOCTTY)
a = termios.tcgetattr(fd); a[0]=a[1]=0
a[2] = termios.CREAD | termios.CLOCAL | termios.CS8; a[3]=0
a[4]=a[5]=termios.B115200; a[6][termios.VMIN]=0; a[6][termios.VTIME]=10
termios.tcsetattr(fd, termios.TCSANOW, a); termios.tcflush(fd, termios.TCIOFLUSH)
time.sleep(1.1); os.write(fd, b"+++"); time.sleep(1.1)
os.write(fd, b"ATH\r"); time.sleep(0.6)
os.write(fd, b"AT\r"); time.sleep(0.6)
try:
    reply = os.read(fd, 200)
    if b"OK" not in reply:
        print("WARNING: modem did not answer AT after escape", file=sys.stderr)
except OSError:
    pass
os.close(fd)
PY

/usr/sbin/pppd call "$PEER"

i=0; A=""
while [ $i -lt 40 ]; do
    A=$(ip -4 -br addr show ppp0 2>/dev/null | awk '{for(j=3;j<=NF;j++) if ($j ~ /^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+/) {print $j; exit}}')
    [ -n "$A" ] && break
    sleep 1; i=$((i+1))
done

if [ -z "$A" ]; then
    echo "FAIL: ppp0 has no address after 40 s." >&2
    echo "  journalctl --since -2min | grep pppd" >&2
    exit 1
fi

echo "ppp0 address: $A"
printf 'bearer check (curl over ppp0): '
code=$(curl -s -o /dev/null -w '%{http_code}' --interface ppp0 -m 10 https://api.ipify.org 2>/dev/null || true)
echo "${code:-timeout}"
if [ "${code:-000}" != "200" ]; then
    echo "WARNING: ppp0 is up but carries nothing (HTTP ${code:-timeout})." >&2
fi
