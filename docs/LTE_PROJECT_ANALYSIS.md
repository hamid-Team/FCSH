# LTE-in-drone projects: systematic analysis for this aircraft

Analysis date: 2026-12-19. Every claim below was checked against the repository
contents (README, file tree, and — where it mattered — the source), not against
stars or reputation. Where a claim is an inference it says so.

## What this aircraft already has (the baseline the comparison is against)

Established and verified in this project before this analysis:

| Layer           | State                                                                                           |
| --------------- | ----------------------------------------------------------------------------------------------- |
| Cellular bearer | **PPP over the A7670 AT port**: `ppp0` = `10.177.205.82`, `curl` 200, public IP `24.114.97.213` |
| Modem AT        | `A7670SA-LASA`, `+CGATT:1`, `+CGACT:1,1`, `AT+HTTPACTION: 0,200,13`                             |
| Onboard router  | `mavlink-routerd` built on the Pi, enabled at boot, UART at 921600                              |
| Routing policy  | Wi-Fi is default; **only the ground address** goes via `ppp0`                                   |
| Overlay         | ZeroTier endpoint `10.173.249.142` configured, **tunnel does not re-form over LTE**             |
| Video           | **none** (camera not detected; `-121`, `cam1-reg` 0 mV)                                         |
| UART to FC      | **not proven** (0 bytes; cable/row/ground)                                                      |

So the honest gaps are: **video**, **overlay over the cellular path**, **link
supervision/failsafe on the cellular side**, and **modem lifecycle** (usb modes,
hang recovery).

## The projects

### 1. uavpal/disco4g — Parrot Disco 4G softmod

419 stars, shell, **no licence**, last push 2022-02-18.

_What it is._ A softmod that hijacks the Disco's Wi-Fi and carries it over a USB
LTE stick into a phone's hotspot, with the remote end joined by **ZeroTier**.
It ships a complete userspace for the drone: `pppd`, `chat`, `usb_modeswitch`,
`zerotier-one`, an `apn` file, a `chatscript`, and udev rules.

_Mechanism, from the source._ `uavpal_globalfunctions.sh::connect_stick` runs

```
pppd <ttyUSB> connect "chat -v -f conf/chatscript -T <apn>" \
     noipdefault defaultroute replacedefaultroute hide-password \
     noauth persist usepeerdns maxfail 0 \
     lcp-echo-failure 10 lcp-echo-interval 6 holdoff 5
```

and `uavpal_disco.sh` then starts `zerotier-one`, joins the network from
`conf/zt_networkid`, and (for the Hi-Link modem path) sets a full-cone NAT for
"better zerotier performance". The chat script **aborts on `+CGATT: 0`**, i.e.
it refuses to dial until packet service is attached.

_What it gives this project._ The most directly reusable ideas in the whole
list, despite the different hardware:

- `lcp-echo-failure 10` + `lcp-echo-interval 6` as a **dead-link detector**
  (our peer file has `persist` but no echo test — it cannot notice a silent link);
- the `ABORT "+CGATT: 0"` guard, which is exactly the attachment precondition
  measured with `AT+CGATT?` here;
- `usb_modeswitch` for modems that enumerate as mass storage first;
- the udev rule pattern for add/remove, which is how a modem hang should be
  handled automatically instead of by hand;
- **`replacedefaultroute` is used there and caused the fault we measured here**
  (DNS broken while LTE was default). Their aircraft has no other path; ours
  does. We should keep our design, not theirs, and say why.

_What it does not give._ No video beyond a hacked Wi-Fi tunnel, no MAVLink
awareness, no failsafe arming logic. ZeroTier version is 2019-era.

_Licence risk._ No licence file: legally "all rights reserved", so **read and
re-implement, do not copy files**.

### 2. danielbanar/MasinaV3 → beep-systems/quadrofleet-masina — FPV over 4G

61 + 23 stars, C++, **no licence**, 2025.

_What it is._ A PC-side and Pi-side pair. UDP sockets carry **CRSF**
control/telemetry both ways; the PC turns gamepad sticks into CRSF frames, the
Pi re-encodes them for the FC on a serial port. Video is streamed with an OSD
overlay; GPS goes to a Traccar server; SMS is a backup tracking channel. The
README reports **20 km and 13 km flights** and latencies under ~100 ms.
`client/at_command.cpp` queries the modem with `AT+QENG="servingcell"` for
serving-cell radio data.

_What it gives this project._ Three concrete things:

- **`AT+QENG="servingcell"`** — the real cellular channel state (band, cell id,
  signal) that our `at_query.py` does not report. This is the correct source for
  the "LTE link quality" display and for the thesis measurement.
- **A loss policy with numbers**: ">250 ms lost → stabilise; >10 s → land or
  RTH". Our aircraft has **no cellular-loss policy at all**; this is the shape
  to adopt (with our own values, and via MAVLink, not CRSF).
- **OpenIPC camera** (in the quadrofleet README) as the video platform, carried
  over **WireGuard**, which is a different overlay choice from our ZeroTier.

_What it does not give._ It replaces the RC link with LTE (gamepad→CRSF), which
this project explicitly forbids: our control loop is 400 Hz on a local RC link
and LTE round trip is 34.7 ms. Also CRSF, not MAVLink.

_Licence risk._ No licence: re-implement only.

### 3. Vinylether/aquila — QUIC video + C2 proxy

2 stars, Rust, **GPL-3.0**, 2025 (very new).

_What it is._ An implementation of a _cross-layer_ congestion-control idea over
QUIC (`quiche`): reliable streams for command-and-control, **unreliable QUIC
datagrams** (RFC 9221) for video, with **BBR, SCReAM and a "SCReAM-FPV" variant**,
priority scheduling that prefers C2 over video, 0-RTT resumption and
**connection migration** (relevant to cellular handover), and pacing to mimic
real-time video.

_What it gives this project._ The single most interesting idea in the list for
the _video over cellular_ problem, because LTE is the worst case for TCP: loss
and bufferbloat. Options:

- as a **design reference** for splitting telemetry (reliable) from video
  (unreliable) on one path — exactly the priority policy our design needs;
- as a **tested binary** on the ground station + Pi if we accept GPL-3.0.

_What it does not give._ It is a video proxy, not a MAVLink transport; using it
for control would contradict the measured 34.7 ms argument. Maturity is low
(2 stars, days old at analysis time): read the code, do not depend on it.

_Licence._ GPL-3.0: usable as a separate program, but linking it into our code
would force GPL. Prefer it as a standalone component or as a reference.

### 4. uavpal/beboptwo4g — Parrot Bebop 2 4G softmod

84 stars, shell, **no licence**, last push 2021-06-11.

_What it is._ The same architecture as disco4g for a different airframe. Almost
all files are identical in intent; the differences are airframe-specific paths
and the Bebop's video pipeline.

_What it gives this project._ Little beyond disco4g. Its value here is
**corroboration**: two independent airframes converged on PPP + ZeroTier +
`persist` + LCP echo, which is evidence that the pattern is the right one.

_Licence._ None: read only.

### 5. rc-bellergy/pxpi — Pixhawk + Pi + 4G

65 stars, Python, **MIT**, last push 2022-04-10.

_What it is._ **The closest architecture in the list to this aircraft**: a
Pixhawk plus a Raspberry Pi Zero, `mavlink-router` fanning MAVLink over UDP to
the ground station, **Glympse** for independent GPS tracking, a **low-bandwidth
JPEG streamer** (`jpeg-stream/sender2.py`) that captures with `picamera`,
encodes at **quality 15, 352×256 at 4 fps**, and sends over a socket — and an RC
switch to start/stop the stream. It also includes `offboard/rtl-altitude.py`
(setting RTL altitude from terrain) and a `pushbullet` notifier.

_What it gives this project._ The most directly useful pieces with a clean
**MIT** licence:

- **`sender2.py`** — the right size and shape for video over a cellular link,
  including an `SO_BINDTODEVICE` line hinting at binding to the tunnel;
- **Glympse** as a tracking channel independent of telemetry, which we do not
  have and which is exactly the "recover the aircraft" argument;
- the confirmation that `mavlink-router` on a Pi Zero at 921600 is a proven
  approach (ours is the same and now measured);
- an RC-gated video switch, which is a small, honest UX feature.

_What it does not give._ No failsafe policy on link loss; the streamer is
`picamera`-era (deprecated on Bookworm, needs `picamera2`); no overlay.

_Licence._ MIT: usable with attribution.

### 6. supertigim/droneController — LTE-controlled drone (2016)

11 stars, Python, **no licence**, last push 2025-01-04.

_What it is._ A Python/PyQt ground program on **DroneKit** that flew a Pixhawk
over a commercial LTE/WiBro connection with **no RF receiver at all**, with
`mavproxy.py --udpout 127.0.0.1:14550 --tcpout 127.0.0.1:14550` on the Pi.

_What it gives this project._ Historical value only. It demonstrates the
"no RF at all" design, which this thesis rejects on measured grounds (LTE RTT
34.7 ms vs 2.5 ms loop) and which its own 2016 latency could not contradict.
DroneKit is unmaintained, which is exactly why the in-house GCS in this project
was written on pymavlink instead.

_What it does not give._ No video, no failsafe, no routing layer, dead
dependency. Do not adopt.

_Licence._ None.

### 7. LeeMyungwoon/LTE-Drone-Communication

0 stars, C++, **no licence**, 2024.

_What it is._ A server (`server.cpp`, ~22 kB) plus a Pi-side client: MAVLink
over LTE with a **master/slave GCS** model. Each GCS attaches as master or
slave; only the master may change modes or upload missions; **if the master
disconnects, a slave is promoted automatically**. Non-blocking single-threaded
epoll/kqueue server.

_What it gives this project._ One idea that is genuinely missing from ours:
**role arbitration between two ground stations**. Today two GCS clients
attaching to `mavlink-router`'s TCP 5760 are equal, and two operators could
command the same aircraft. A master/slave guard with promotion-on-loss is the
right shape. The rest (Korean-language docs, 0 stars, one author) is not a
foundation.

_Licence._ None: read the idea, write our own.

## Comparison against this aircraft's needs

Legend: ● directly usable, ◐ needs rework, ○ not relevant.

| Need                              | disco4g                    | MasinaV3/QF              | aquila          | beboptwo4g | pxpi                       | droneController | Lee |
| --------------------------------- | -------------------------- | ------------------------ | --------------- | ---------- | -------------------------- | --------------- | --- |
| Modem bring-up (PPP)              | ●                          | ○ (uses USB/RNDIS)       | ○               | ●          | ◐                          | ○               | ○   |
| Modem lifecycle / hang            | ● (`usb_modeswitch`, udev) | ○                        | ○               | ●          | ○                          | ○               | ○   |
| Dead-link detection               | ● (LCP echo 10×6 s)        | ◐ (250 ms / 10 s policy) | ◐               | ●          | ○                          | ○               | ○   |
| Overlay over cellular             | ● (ZeroTier)               | ● (WireGuard)            | ○               | ●          | ○                          | ○               | ○   |
| Cellular radio metrics            | ○                          | ● (`AT+QENG`)            | ○               | ○          | ○                          | ○               | ○   |
| Video over LTE                    | ○                          | ◐ (OpenIPC)              | ● (QUIC/SCReAM) | ○          | ● (JPEG 15%/352×256/4 fps) | ○               | ○   |
| Priority: C2 over video           | ○                          | ◐                        | ●               | ○          | ○                          | ○               | ○   |
| Failsafe on link loss             | ○                          | ● (policy shape)         | ○               | ○          | ○                          | ○               | ◐   |
| Multiple GCS arbitration          | ○                          | ○                        | ○               | ○          | ○                          | ○               | ●   |
| Tracking independent of telemetry | ● (Glympse)                | ● (Traccar + SMS)        | ○               | ●          | ● (Glympse)                | ○               | ○   |
| Licence permits reuse             | ✗                          | ✗                        | GPL             | ✗          | **MIT**                    | ✗               | ✗   |

## What this aircraft should adopt, in order

The ranking is by **value per unit of risk**, given what is already proven.

**Rank 1 — dead-link detection and a cellular loss policy.** No project in the
list has it _and_ an honest measurement behind it; disco4g has the mechanism
(LCP echo) and MasinaV3 has the policy shape. Ours can state the numbers.
Adopt: `lcp-echo-failure 10 lcp-echo-interval 6` in our peer file, and a policy:
"`ppp0` silent for _N_ s → switch the route back to Wi-Fi if present, log, and
never arm on the cellular path". This also closes the open ZeroTier-over-LTE
gap, because a tunnel that does not re-form is exactly what a supervisor must
notice and report.

**Rank 2 — cellular radio metrics in the thesis and on the GCS.** Adopt
`AT+QENG="servingcell"` (MasinaV3's approach) into `pi/at_query.py`. This turns
"the modem has signal" into "the aircraft was on band _B_, cell _ID_, RSRP _x_",
which is a measurement, and it feeds the GCS deep-dive tab that already shows
protocol rates.

**Rank 3 — video, on the pxpi pattern.** Only if the camera is fixed. `pxpi` is
MIT, uses the same Pi, and its sizing (352×256, q15, 4 fps) is chosen for a
narrow link rather than for a LAN. Adopt its parameters and its RC-gated start;
re-implement against `picamera2` because `picamera` is gone on Bookworm. Treat
`aquila` as the reference for _why_ unreliable datagrams and C2 priority matter,
not as a dependency.

**Rank 4 — modem lifecycle automation.** Adopt disco4g's udev-on-remove pattern:
a rule that restarts PPP when the modem re-enumerates, and a `usb_modeswitch`
step for any modem that starts as mass storage. This directly addresses the hang
we hit (34 min session, then silence on all three ports) with a policy instead of
a power cycle.

**Rank 5 — GCS role arbitration.** Adopt Lee's idea (master/slave with
promotion), implemented on our own router: only one client may issue commands.
This is a safety feature, not a feature feature.

**Rank 6 — independent tracking.** Glympse (disco4g, pxpi) or Traccar
(MasinaV3). A cellular-side position feed that does not depend on the telemetry
link is the single cheapest "recover the aircraft" capability. It costs an API
key and no flight risk.

**Not adopted, with reasons.**

- **RC-over-LTE** (MasinaV3, droneController): contradicts the measured
  34.7 ms vs 2.5 ms argument and this thesis's rule that LTE never carries
  control.
- **`replacedefaultroute`** (disco4g): measured here to break DNS on a host
  with a second path. Our aircraft has Wi-Fi and LTE; the modem must carry one
  route, not the default.
- **DroneKit** (droneController): unmaintained dependency; the in-house GCS
  exists because of this.
- **Aquila as a component**: GPL-3.0 plus 2-star maturity. Idea only.

## Licence summary — what may be copied

| Project                                                          | Licence | May we copy code?                                |
| ---------------------------------------------------------------- | ------- | ------------------------------------------------ |
| pxpi                                                             | MIT     | **Yes**, with attribution                        |
| aquila                                                           | GPL-3.0 | Only as a separate program; not linked into ours |
| disco4g, beboptwo4g, MasinaV3, quadrofleet, Lee, droneController | none    | **No** — read and re-implement                   |

This matters for the thesis: any borrowed parameter or policy must be cited as
an idea, and any copied file must come from pxpi or be written here.

## The honest conclusion

No project in this list is a drop-in for this aircraft, and none should be
ported wholesale. What they collectively establish is that the architecture this
project already built — PPP on the companion, a MAVLink router, an overlay, one
route for the ground station — is the same architecture several working drones
converged on independently, up to **20 km** of range in the MasinaV3 reports.
What they add that we lack is precisely: **dead-link detection, a loss policy,
cellular metrics, video sizing, modem lifecycle automation, and multi-GCS
arbitration**. Those six, taken as ideas and implemented against our own
measurements, are worth more than any single repository.
