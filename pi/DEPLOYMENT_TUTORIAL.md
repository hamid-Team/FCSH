# Pi Zero 2W + Pixhawk 2.4.8 + BK-7670 — step-by-step deployment tutorial

This turns a Raspberry Pi Zero 2W into the **onboard companion** of the
aircraft: it reads MAVLink from the Pixhawk 2.4.8 on its UART and forwards it to
the ground station over the LTE/VPN link. The **BK-7670 is the LTE modem**
(AND Technologies breakout of the SIMCom A7670 Cat-1), not a camera: it
enumerates as /dev/ttyUSB0-2 plus a wireless interface, and it is what carries
the link. A **CSI Pi camera** provides video separately. Nothing here is
OpenRAN (see the last section for why).

Read the whole page before touching hardware. Every number (baud rate, port
number, GPIO pin) is chosen to match the project's existing configuration and
thesis chapters; where a value is _not yet verified on this bench_, it says so.

---

## What you need

| Item                                | Notes                                                                                                                                                                                       |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Raspberry Pi Zero 2W                | 512 MB / 1 GB, any variant                                                                                                                                                                  |
| microSD card                        | 16 GB+, Class 10. Use **Raspberry Pi OS Lite (64-bit, Bookworm)**. Do **not** write the project's existing 64-bit companion image over a fresh card — see the thesis Ch. 12 note about c11. |
| **External 5 V supply for the Pi**  | A **5 V / ≥ 2.5 A** regulated supply (or a good 5 V UBEC). **Do not** power the Pi from the Pixhawk's 5 V pin. This is a hard rule (see Power, below).                                      |
| Pixhawk 2.4.8                       | Runs ArduPilot / copter firmware, sysid 1                                                                                                                                                   |
| BK-7670 LTE module                  | AND Technologies board, SIMCom A7670 Cat-1; USB ID 1e0e:9011; needs a SIM data plan. This IS the LTE link.                                                                                    |
| 3× female-to-female Dupont wires    | for UART (TX, RX, GND)                                                                                                                                                                      |
| Optionally: a 4-wire JST-GH pigtail | better than jumper wires for anything that flies                                                                                                                                            |
| A USB LTE modem / HAT + SIM         | for the **telemetry-over-LTE** path. Not needed to do the first bench test.                                                                                                                 |
| A laptop on the same LAN as the Pi  | for the first check and for flashing                                                                                                                                                        |

> If you do not have an LTE modem yet, **do all of this on the bench first**
> over Wi-Fi. The router config does not change between Wi-Fi and LTE — only
> the destination IP does.

---

## Power: the Pi must have its own 5 V

The Pi Zero 2W draws peaks well over 0.5 A (up to ~0.7 A under load with Wi-Fi).
The Pixhawk's 5 V rail is meant for small servos and receivers; pulling a Pi
from it browns out the flight controller on current spikes and can make the
autopilot reset mid-flight. The project records this as a real failure mode.

**Connect:**

- External 5 V + → Pi **TP1** (or a 5 V pin on the 40-pin header, pin 2/4) **only if** you are sure the supply is clean. Safer: feed the Pi through its **PWR IN USB port** from a 5 V source.
- External 5 V − (GND) → Pi **GND** (pin 6 or 9/14/20/25/30/34/39).
- The external 5 V **GND and the Pixhawk GND must be connected together** — a single common ground — or the UART will not work.

**Never:**

- Do not feed 5 V into the Pi from the Pixhawk 5 V pin.
- Do not connect the Pi's +5 V to the Pixhawk's +5 V (back-feeding).
- Do not rely on GPIO 5 V pins to power the Pi _and_ the Pixhawk.

Verify with a multimeter before plugging the Pi in: Pi 5 V pin ≈ 5.0 V, Pi GND
and Pixhawk GND are electrically the same node (beep test).

---

## Wiring: Pi ↔ Pixhawk UART (SERIAL 4/5 connector, firmware SERIAL5)

The aircraft's port map was fixed on 2026-12-18:

| Connector | Firmware port | Carries | Setting |
|---|---|---|---|
| TELEM 1 | `SERIAL1` | TF-Luna lidar | rangefinder |
| TELEM 2 | `SERIAL2` | SiK 100 mW radio | MAVLink2 @ **57** (57600) |
| GPS | `SERIAL3` | GPS | GPS |
| SERIAL 4/5 | `SERIAL4` | Pico 2W | MAVLink2 @ **115** (115200) |
| SERIAL 4/5 | `SERIAL5` | **Pi Zero 2W** | MAVLink2 @ **921** (921600) |
| SERIAL 6 | `SERIAL6` | spare | disabled |

**SERIAL4 and SERIAL5 share one physical connector** ("SERIAL 4/5"). There is
no separate SERIAL5 socket: the Pi and the Pico both land on that connector,
each on its own pin set. That is why the Pi is moved here rather than to a
nonexistent port.

The connector pins (same layout as TELEM 2, keyed, pin 1 square):

| Pixhawk 2.4.8 pin (SERIAL 4/5) | Signal |
|---|---|
| 1 (top) | **TX** |
| 2 | **RX** |
| 3 | **CTS** (leave unconnected) |
| 4 | **RTS** (leave unconnected) |
| 5 | **GND** |
| 6 | **+5 V** (leave unconnected — do **not** power the Pi from here) |

**Cross the data lines** (`GPIO14→pin 2`, `GPIO15←pin 1`, `GND↔pin 5`):

| Pi | → | Pixhawk SERIAL 4/5 |
|---|---|---|
| GPIO14 (pin 8, TXD) | → | RX (pin 2) |
| GPIO15 (pin 10, RXD) | ← | TX (pin 1) |
| GND (pin 6) | ↔ | GND (pin 5) |

Notes:

- Do **not** connect the Pixhawk's +5 V to the Pi. The Pi has its own supply.
- Leave CTS/RTS unconnected. ArduPilot `SERIAL5` defaults to no flow control,
  which matches `mavlink-routerd`.
- 3.3 V logic on both sides; no level shifter. Common GND first.
- The device name on the Pi does not change: `/dev/serial0` is the Pi's own
  PL011 UART, whatever is on the other end of the wire.

---

## The BK-7670 LTE module

The BK-7670 is an **AND Technologies breakout of the SIMCom A7670 GT-Cat 1
module** (the product sheet lists it as "BK-7670 v1", LTE-FDD/GSM, GNSS,
USB/TTL, dual SIM). It is **not** a camera and has nothing to do with the CSI
port.

On the Pi it appears as:

| Interface | What it is | Used for |
|---|---|---|
| `/dev/ttyUSB0` | modem data | PPP / ECM if used |
| `/dev/ttyUSB1` | modem diagnostics | not used |
| `/dev/ttyUSB2` | **AT command port** | `AT+CSQ`, `AT+CGDCONT`, SIM check |
| `usb0` | RNDIS Ethernet (here 192.168.0.100) | **no gateway on this firmware — unusable as a path** |
| `ppp0` | **PPP over `/dev/ttyUSB2`** | **the working LTE path; bring it up with `pi/lte_ppp_setup.sh`** |

Two cautions learned on this aircraft's bench, both real:

- **`usb0` can become the default route** with a lower metric than Wi-Fi. When
  the modem had no data service that broke DNS and every download. Set
  `ipv4.never-default yes` on its NetworkManager profile, or give Wi-Fi the
  lower metric.
- The modem's DHCP may hand the Pi resolvers on `192.168.0.x`; if that network
  has no DNS, name resolution fails while the link otherwise "works".

## Wiring: CSI camera (video)

The video feed is a **CSI Pi camera** on the Zero 2W's camera port, exposed as
`/dev/video0` through libcamera, and `camera_stream.py` serves it as MJPEG.
Verify it with:

```bash
rpicam-hello --list-cameras      # must list the sensor, e.g. imx219
```

A 22-pin (Zero) to 15-pin (camera) FFC adapter must be a **CSI/CAM** adapter.
A **DSI/display** adapter looks identical and carries the wrong lanes; with it
the sensor never answers and the kernel logs
`imx219 10-0010: Error reading reg 0x0000: -121` while `cam1-reg` stays at
0 mV. That is a hardware mismatch, not a config error.

---

## Step 1 — Flash Raspberry Pi OS

1. Install Raspberry Pi Imager on the laptop.
2. Choose **Raspberry Pi OS Lite (64-bit, Bookworm)**.
3. In the Imager settings (gear icon): set hostname `drone-pi`, enable SSH, set
   username/password, and put it on your Wi-Fi (or leave Wi-Fi off and use a
   LAN cable/USB adapter later).
4. Write to the microSD, insert into the Pi, power from **your external 5 V**.
5. Find the Pi's IP (`arp -a` on the laptop, or `ping drone-pi.local`).

Log in:

```bash
ssh pi@drone-pi.local
```

---

## Step 2 — Update and enable the UART

```bash
sudo apt update && sudo apt full-upgrade -y
sudo raspi-config
```

In `raspi-config`:

- **Interface Options → Serial Port**
  - "Would you like a login shell to be accessible over serial?" → **No**
  - "Would you like the serial port hardware to be enabled?" → **Yes**
- **Interface Options → Camera** → **Yes** (only if you use a CSI camera)
- **Performance Options → GPU Memory → 128** (only if using a camera)

Exit and reboot.

The reliable PL011 UART must be freed from Bluetooth so that `/dev/serial0`
points at it:

```bash
echo 'enable_uart=1'       | sudo tee -a /boot/firmware/config.txt
echo 'dtoverlay=disable-bt' | sudo tee -a /boot/firmware/config.txt
sudo systemctl disable --now hciuart
sudo reboot
```

After reboot verify:

```bash
ls -l /dev/serial0        # -> /dev/ttyAMA0  (PL011, stable)
ls -l /dev/ttyAMA0 /dev/ttyS0
```

Expected: `/dev/serial0` is a symlink to `/dev/ttyAMA0`. If it points to
`/dev/ttyS0`, the overlay did not take effect — re-check `config.txt`.

> Why this matters: `ttyS0` is the **mini-UART**, whose baud rate is derived
> from the CPU core clock. Under dynamic frequency scaling the baud rate
> drifts. `ttyAMA0` is the PL011, driven by the crystal — stable at 921600.
> This is thesis Ch. 12, §On the Pi Zero 2W UART.

---

## Step 3 — Set the Pixhawk parameters, in the right order

Do this from the laptop, over the current radio link. The script
`code/serial_port_map.py` writes the map and then **reads every value back**;
`PARAM_SET` must be INT32 because this firmware silently ignores REAL32 writes
(thesis Ch. 17). Run it from the repo with the SiK on the laptop's USB:

```bash
.venv/bin/python code/serial_port_map.py            # read only: show today's map
.venv/bin/python code/serial_port_map.py --apply    # write, then read back
```

It sets:

```
SERIAL2_PROTOCOL = 2      # TELEM 2: MAVLink2 (SiK)
SERIAL2_BAUD     = 57     # TELEM 2: 57600 baud (SiK)
SERIAL4_PROTOCOL = 2      # SERIAL 4/5: MAVLink2 (Pico)
SERIAL4_BAUD     = 115    # SERIAL 4/5: 115200 baud (Pico)
SERIAL5_PROTOCOL = 2      # SERIAL 4/5: MAVLink2 (Pi)
SERIAL5_BAUD     = 921    # SERIAL 4/5: 921600 baud (Pi)
```

`SERIAL3` (GPS) is printed but never written: it works, and a wrong GPS value
would break it.

**The migration order matters.** The SiK radio is on the laptop's USB today and
its other end is not on the Pixhawk at all.

1. Run `--apply`. It writes `SERIAL2 = 57` while the **Pi** still sits on TELEM
   2; the radio is not on that port yet, so no live link is lost mid-write.
2. Unplug the Pi from **TELEM 2** and plug the **SiK** into TELEM 2.
3. Plug the Pi into the **SERIAL 4/5** connector (SERIAL5 is already set).
4. Reconnect the laptop to the aircraft **through the SiK**, and run the script
   again without `--apply`. It must print `ALL AS INTENDED`; anything else is a
   failure to fix before wiring is trusted.
5. On the Pi, run the verifier (Step 5). That is the link proof.

Boot-time confirmation, in MAVProxy over the SiK:

```
param show SERIAL2_BAUD       # 57
param show SERIAL5_PROTOCOL   # 2
param show SERIAL5_BAUD       # 921
```

---

## Step 4 — Install the companion software on the Pi

This step has two variants. Use **4A** if the card was prepared on the laptop
(the card is already installed as the image); use **4B** if the Pi is already
booted and online.

### 4A — Prepare the card on the laptop (no Pi needed)

The card is inserted in the laptop, so its boot and root partitions are plain
directories under `/media/<you>/`. The project ships a script that makes the
changes inside the card's root filesystem without booting the Pi or reflashing.
Find the mount points first:

```bash
findmnt -no TARGET /dev/mmcblk0p1   # boot partition, e.g. /media/mohammed/bootfs
findmnt -no TARGET /dev/mmcblk0p2   # root partition, e.g. /media/mohammed/rootfs
```

Then, as root, point the script at those two directories:

```bash
cd ~/drone_repos_final
sudo cp pi/pi_card_boot/mavlink-router.conf /media/mohammed/bootfs/
sudo CARD_BOOT=/media/mohammed/bootfs \
     CARD_ROOT=/media/mohammed/rootfs \
     python3 pi/os_configure_pi_card.sh
```

(The host never runs card software; the script only reads and writes files
inside the two directories. So the host's Python and Debian version do not
matter.)

Equivalent, if you prefer a container on a systemd host with `systemd-nspawn`
installed:

```bash
sudo systemd-nspawn --directory=/media/mohammed/rootfs \
    --bind=/media/mohammed/bootfs:/boot/firmware --bind=$PWD:/repo \
    python3 /repo/pi/os_configure_pi_card.sh
```

Either way the script writes the same files.

What it changes (each one printed as ADD / REPLACE / REMOVE, each file backed up
with suffix `.bak-2026-12-18`):

1. removes `lte-telemetry.service` and its `start_lte.sh` (the A7670/MQTT path;
   this project uses `mavlink-routerd`);
2. installs `/etc/mavlink-router/install.conf` from the boot file, plus a
   one-shot `pi-mavlink-router-install.service` enabled for the first boot;
3. edits `config.txt`: `camera_auto_detect=0` → `1` and removes the hard-coded
   `dtoverlay=imx219`, so the Zero 2W probes its own camera;
4. checks `cmdline.txt` has no serial console on the Pixhawk's UART;
5. copies `code/verify_serial2_pi.py` to `/home/pi/`.

Then eject the card and boot the Pi. On the first boot the one-shot installer
builds `mavlink-routerd` from source (native build, so the installed unit has
Debian paths), writes `/etc/mavlink-router/main.conf`, enables and starts the
service, and removes itself. Watch it:

```bash
sudo journalctl -u pi-mavlink-router-install -n 30
sudo tail -f /var/log/pi-mavlink-router-install.log
```

If the installer could not reach the network on first boot, run it by hand
after the Pi is online:

```bash
sudo sh /boot/firmware/pi-mavlink-router-install.sh
```

> The ground IP the router forwards to is written from
> `pi/pi_card_boot/mavlink-router.conf` (default: the bench address
> `10.173.249.142`). Change it in that file before copying, or edit
> `/etc/mavlink-router/main.conf` on the Pi afterwards (Step 6).

### 4B — Install on a running Pi

If the Pi is already booted and on the LAN, replace the two cards with a normal
setup and run the setup script. The Pi must have a **Debian/Bookworm** image.
The script builds `mavlink-routerd` from source on the Pi, so the
installed unit is the Debian one.

```bash
sudo apt install -y git python3-venv python3-pip
git clone <your-fork-url> ~/drone_repos_final
cd ~/drone_repos_final/pi
sudo ./setup_pi_companion.sh 10.173.249.142
sudo reboot
```

On the Pi:

```bash
systemctl status mavlink-router
journalctl -u mavlink-router -n 30
```

Expected: `active (running)`, and a line opening `/dev/serial0 @ 921600`.

---

## Step 5 — Prove the Pixhawk ↔ Pi link (before any LTE claim)

This is the step that you can truly verify on the bench. Install pymavlink on the
Pi and run the project's verifier — **busy/offline state is printed as SKIP,
never as PASS**:

```bash
python3 -m venv ~/pymavlink-venv
~/pymavlink-venv/bin/pip install pymavlink
sudo systemctl stop mavlink-router          # free the UART while testing
~/pymavlink-venv/bin/python ~/drone_repos_final/code/verify_serial2_pi.py /dev/serial0 --baud 921600
```

It checks four things and exits 0 only if all pass:

1. **RX** — the Pixhawk's HEARTBEAT arrives;
2. **Identity** — the sender is sysid 1, type `MAV_TYPE_QUADROTOR` (the Pixhawk,
   not the Pico at 250);
3. **Stream rates** — telemetry is regular, consistent with 921600;
4. **TX round trip** — a `PARAM_REQUEST_READ` is answered, proving our frames
   are parsed.

If it reports **SKIP / "no heartbeat"**, the link is **not** verified — check
the TX/RX crossing, the common GND, and `SERIAL5_BAUD`.

After it passes, restart the router:

```bash
sudo systemctl start mavlink-router
```

(If you do not disable the service first you will see "resource busy" — the
router holds the same UART.)

---

## Step 6 — Point the router at the ground station

Edit the generated config only if the ground IP changed:

```bash
sudo nano /etc/mavlink-router/main.conf
```

The `[UdpEndpoint ground_lte]` block must contain your ground station's
LTE/VPN address, e.g.:

```
[UdpEndpoint ground_lte]
Mode = normal
Address = 10.173.249.142
Port = 14550
```

Apply:

```bash
sudo systemctl restart mavlink-router
```

On the **ground station** (the machine running `mavlink-anywhere`, thesis
Ch. 28), confirm the Pi's stream arrives:

```bash
# on the ground station
sudo journalctl -u mavlink-router | tail
# or with mavproxy:
mavproxy.py --master=udp:0.0.0.0:14550 --console
```

The GCS should show the vehicle (sysid 1). If not, the link is **down** — do
not claim it works; use Step 5's verifier on the Pi and check the ground IP.

---

## Step 7 — Camera (optional, over the same link)

Install OpenCV and run the streamer on the Pi:

```bash
sudo apt install -y python3-opencv
python3 ~/drone_repos_final/pi/camera_stream.py       # http://<pi-ip>:8080/
```

On the ground station, open `http://<pi-lte-ip>:8080/` in a browser. This is
**video**, not MAVLink, and it shares the LTE/VPN interface but not the port
(14550 is the router; 8080 is HTTP).

If `camera_stream.py` reports "camera did not open", check
`rpicam-hello --list-cameras` first: if no sensor is listed, the CSI connector
or the 22-to-15 adapter is the fault (see the camera section). The BK-7670
plays no part here.

---

## What this is, and is not

- **Is** the onboard MAVLink companion for the LTE/VPN telemetry path; the
  router config, setup script, and verifier are the real project code.
- **Is not** OpenRAN. A Pi is a client (UE), not a base station; it has no RIC,
  no E2 interface, no xApp. The thesis appendix (sec:app:oran) records that
  OpenRAN was planned and not built, and why.
- **Is not** a control link. LTE round-trip time is 34.7 ms; the control loop is
  2.5 ms. LTE carries telemetry and video only, never flight control.
- **The BK-7670 is the LTE modem** (SIMCom A7670 Cat-1), and it is the link.
  Video is a separate CSI camera.

---

## Troubleshooting quick table

| Symptom                           | Likely cause                        | Check                                              |
| --------------------------------- | ----------------------------------- | -------------------------------------------------- |
| `/dev/serial0` points at `ttyS0`  | `disable-bt` overlay missing        | `cat /boot/firmware/config.txt`                    |
| Verifier: no heartbeat            | TX/RX not crossed, or no common GND | multimeter; swap TX/RX                             |
| Heartbeat at wrong rate / garbage | baud mismatch                       | `SERIAL5_BAUD` on FC = 921; Pi `--baud 921600`     |
| "resource busy" on UART           | `mavlink-router` still running      | `sudo systemctl stop mavlink-router` during verify |
| Router runs, GCS sees nothing     | wrong ground IP in `main.conf`      | Step 6; check routing on the Pi                    |
| Camera "did not open"             | CSI/adapter fault, not the modem    | `rpicam-hello --list-cameras`; use a **CSI** adapter |
| LTE: no internet through usb0     | modem route outranks Wi-Fi          | `ipv4.never-default yes` on its profile            |
| Pi reboots under load             | powered from Pixhawk 5 V            | use external 5 V ≥ 2.5 A                           |

---

## See also

- Thesis Ch. 12 "The Raspberry Pi Zero 2W companion computer" — UART choice,
  `ttyS0` vs `ttyAMA0`, c11, c12.
- Thesis Ch. 17 "The Pi Zero serial link" — `SERIAL2_BAUD=921` (the value that
  chapter measured; the port moved to SERIAL5 on 2026-12-18, same baud), the INT32
  parameter quirk, the boot-time verifier.
- Thesis Ch. 28 "The MAVLink router configuration" — the ground half.
- `code/verify_serial2_pi.py` — the bench verifier.
- `pi/router_pi.conf`, `pi/setup_pi_companion.sh`, `pi/camera_stream.py`,
  `pi/os_configure_pi_card.sh` (laptop card preparation), `pi/pi_card_boot/`.
