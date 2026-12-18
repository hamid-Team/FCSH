# Pi Zero 2W onboard companion

The onboard half of the MAVLink link described in the thesis (Ch. 12, Ch. 17,
Ch. 28). The Pi carries the flight controller's MAVLink to the ground station
over LTE/VPN.

> **Step-by-step deployment** (wiring, power, flashing, parameters, verification,
> camera): see [`DEPLOYMENT_TUTORIAL.md`](DEPLOYMENT_TUTORIAL.md).

## What this is, and what it is not

**Is:** a Raspberry Pi Zero 2W running `mavlink-routerd`, reading MAVLink from
the Pixhawk over its UART and forwarding it to the ground station over the
LTE/VPN interface. Plus an optional camera video feed

**Is not:** OpenRAN. A Pi is a client (UE), not a base station; it has no RIC,
no E2 interface, no xApp. The thesis states (App. C, sec:app:oran) that OpenRAN
was planned and not built, and why: a near-real-time RIC needs a RAN that
exposes E2, which an srsRAN eNodeB does not. Adding a Pi does not change that.

**Is not** a control link. LTE round trip is 34.7 ms (App. C); the control loop
is 2.5 ms. LTE carries telemetry and video only, never flight control.

**The BK-7670 is the LTE modem**, not a camera. It is an AND Technologies
breakout of the SIMCom A7670 Cat-1 module (USB ID 1e0e:9011): it enumerates on
the Pi as /dev/ttyUSB0-2 with a RNDIS/wireless interface (here usb0), which is
the interface the MAVLink-over-LTE path rides. The video feed is a separate
**CSI Pi camera** (`camera_stream.py`), and has nothing to do with the modem.

## Wiring

| Pi Zero 2W           | Pixhawk SERIAL 4/5 |
| -------------------- | ------------------ |
| GPIO14 (TXD, pin 8)  | RX                 |
| GPIO15 (RXD, pin 10) | TX                 |
| GND (pin 6)          | GND                |

TX and RX are **crossed**. `/dev/serial0` is the PL011 alias (requires
`enable_uart=1` and `dtoverlay=disable-bt`, which the setup script sets). The
Pixhawk `SERIAL5_BAUD` must match (921 = 921600). The SERIAL 4/5 connector
carries both SERIAL4 (Pico, 115) and SERIAL5 (this Pi, 921); it is the only
connector with a SERIAL5. The port map as a whole is written and verified by
`code/serial_port_map.py`.

## Install

```bash
sudo ./setup_pi_companion.sh [GROUND_IP]     # GROUND_IP = ground station LTE/VPN address
```

This enables the UART, builds and installs `mavlink-routerd`, writes
`/etc/mavlink-router/main.conf` from `router_pi.conf` with the ground IP, and
starts the service. Then reboot once so the UART overlay takes effect.

## Camera (optional, separate)

```bash
pip3 install opencv-python-headless
python3 camera_stream.py            # http://<pi-ip>:8080/
```

## Verify

On the Pi: `systemctl is-active mavlink-router`.
On the ground station: the `mavlink-anywhere` router (Ch. 28) should receive the
forwarded stream; a GCS connected to it sees the vehicle.

## The relay fallback

`code/mavlink_bridge_pi.py` is a minimal pymavlink UDP relay that predates this
package. `mavlink-routerd` is preferred (it is the same tool proven on the
ground side). The relay is kept for a machine that cannot build the router.
