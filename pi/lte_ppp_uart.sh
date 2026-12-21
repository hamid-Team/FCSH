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
# Wait for pppd to actually exit: `pkill` returns before the port is released,
# and capturing the cell against a port still held by pppd yields an empty reply
# (the first attempt produced only csq_rssi for exactly this reason).
i=0
while pgrep pppd >/dev/null 2>&1 && [ $i -lt 20 ]; do
    sleep 1; i=$((i+1))
done
sleep 1

# Record the serving-cell state NOW, while the AT port is still free. Once pppd
# owns the UART no AT query can run (one reader per port), so radio quality has
# to be captured before the dial. This is the only moment it is obtainable.
echo "--- capturing radio state before the dial ---"
python3 - "$DEV" <<'CELL' || true
import json, os, re, subprocess, sys, time
dev = sys.argv[1]
out = {}

def q(cmd):
    script = (
        f"stty -F {dev} 115200 raw -echo 2>/dev/null; "
        f"printf '{cmd}\\r' > {dev}; "
        f"timeout 3 dd if={dev} bs=1 count=400 2>/dev/null"
    )
    try:
        return subprocess.run(["sh", "-c", script], capture_output=True,
                              text=True, timeout=8).stdout
    except Exception:
        return ""
# AT+QENG="servingcell" returns ERROR on this firmware (A7670SA-LASA V1.11.2),
# so band/cell/RSRP are not obtainable. Capture what the module does answer:
# registration, the operator with its access technology, and the signal level.
qeng = q('AT+QENG="servingcell"')
csq = q("AT+CSQ")
creg = q("AT+CREG?")
cops = q("AT+COPS?")
def field(pat, text):
    m = re.search(pat, text)
    return m.group(1) if m else None
out["t"] = time.strftime("%Y-%m-%dT%H:%M:%S")
out["csq_rssi"] = field(r"\+CSQ:\s*(\d+)", csq)
out["creg"] = field(r"\+CREG:\s*([0-9,]+)", creg)
cops_m = re.search(r'\+COPS:\s*0,2,"(\d+)",(\d+)', cops)
if cops_m:
    out["operator"] = cops_m.group(1)
    rat = cops_m.group(2)
    out["rat"] = {"0": "GSM", "2": "WCDMA", "7": "LTE"}.get(rat, rat)
# Only parse if the module actually answered with a +QENG line. This command
# returns ERROR on this firmware, and the first version crashed with IndexError
# by indexing a split of the empty string.
parts = []
line = next((l for l in qeng.splitlines() if l.startswith("+QENG:")), "")
if ":" in line:
    parts = [p.strip().strip('"') for p in line.split(":", 1)[1].split(",")]
if parts:
    rat = next((i for i, p in enumerate(parts) if p.upper() in ("LTE", "WCDMA", "GSM")), None)
    if rat is not None:
        def at(k):
            j = rat + k
            v = parts[j] if j < len(parts) else ""
            return v if v not in ("", "-") else None
        out.update({"rat": parts[rat], "band": at(7), "cell_id": at(4),
                    "pcid": at(5), "rsrp": at(11), "rsrq": at(12), "rssi": at(13)})
path = "/var/lib/lte_cell.json"
os.makedirs("/var/lib", exist_ok=True)
try:
    with open(path, "w") as f:
        json.dump({k: v for k, v in out.items() if v is not None}, f)
    print("saved:", json.dumps(out))
except OSError as e:
    print("could not save:", e, file=sys.stderr)
CELL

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
