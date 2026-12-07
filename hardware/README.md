# Hardware tests: one file per component

`tests/` is organised by _module_ — one file per Python file. This directory is
organised by _component_ — one file per part fitted to the aircraft.

The difference is practical. At the bench the question is "is the TF-Luna
working", not "does `mavlink_uart.cpp` parse frame type 30". Both are real
questions; they belong in different places.

---

## The rule this directory follows

Every test is one of three things, and says which:

| Kind                                                                                               | Runs                              | Marker      |
| -------------------------------------------------------------------------------------------------- | --------------------------------- | ----------- |
| A property verifiable **with no part attached** — wiring, a parameter rule, a protocol, arithmetic | always                            | none        |
| An interaction that **needs the part present**                                                     | only with `HW=1`                  | `hardware`  |
| Something that **cannot be established on this bench at all**                                      | never; prints SKIP and the reason | none, skips |

No test fakes a part to pass. The fakes in `tests/conftest.py` replace a
_binding_ — `machine`, `serial` — so that the logic behind it can be checked.
That distinction is the same one the thesis applies to its own claims.

---

## Running

```bash
make hw-tests           # only what works with nothing attached (28 checks)
make hw-tests HW=1      # include the tests that need the part (38 + 7 skips)
pytest hardware/ -m hardware -v      # just the hardware ones
```

`make test` and CI run `tests/` only, and `addopts` in `pyproject.toml`
deselects `-m hardware`, so a board is never required for a green build.

---

## The inventory

`hardware/__init__.py` holds the table, and two tests keep it honest: every
part appears once with a documenting chapter, and every entry has a file.

| Part             | Interface     | Reached through      | Documented in                |
| ---------------- | ------------- | -------------------- | ---------------------------- |
| Pixhawk 2.4.8    | USB CDC       | direct               | Ch 9, 12, 33                 |
| Pico 2W          | USB CDC       | direct               | Ch 23, 24, 26                |
| Pi Zero 2W       | gadget / UART | the Pi               | Ch 20, 28                    |
| STM32F303        | USB / UART    | the Zephyr workspace | Ch 32                        |
| GPS              | UART + I2C    | the autopilot        | Ch 11, 12                    |
| Compass          | I2C           | the autopilot        | Ch 12, c26                   |
| IMU              | SPI           | the autopilot        | Ch 11, 24                    |
| Barometer        | I2C           | the autopilot        | Ch 11                        |
| TF-Luna          | I2C + UART    | the autopilot        | Ch 7                         |
| Battery / INA219 | I2C / ADC     | the autopilot        | Ch 12, c3, c4                |
| ESCs             | PWM           | the autopilot        | Ch 1, `code/motor_mixing.py` |
| A2212 motors     | 3-phase       | none — modelled      | Ch 4                         |
| BEC              | power         | none                 | `docs/BENCH.md`              |
| RC transmitter   | PPM/SBUS      | the autopilot        | `docs/ARMING.md`, c26        |
| SiK 433 MHz      | UART          | the autopilot        | Ch 27                        |
| A7670 LTE        | PPP over USB  | `ppp0`               | Ch 34, App F                 |
| HackRF One       | USB           | direct               | Ch 34, App C.14              |
| RTL-SDR          | USB           | direct               | Ch 34                        |
| DX-LR02 LoRa     | UART          | the module           | `zephyr-drone-apps`          |

---

## What a run looks like

With the Pixhawk attached and the Pico off:

```
38 passed, 7 skipped, 1 failed
SKIPPED  no HackRF attached
SKIPPED  no ppp interface -- LTE context not up
SKIPPED  no Pico enumerating on USB (2e8a)
SKIPPED  the Pi Zero SERIAL2 link was never proved end to end
SKIPPED  no RTL-SDR attached
SKIPPED  the STM32 ... has no USB interface this repository can drive
FAILED   BATT_MONITOR is 0 -- no battery object exists (Ch 9)
```

The failure is the point. `BATT_MONITOR = 0` is an open defect the thesis
records (Chapter 9), and a hardware suite that passed while the aircraft had no
battery monitor would be lying. When the monitor is configured this test starts
passing without being touched.

---

## Two things the suite found on its first run

**The Pico's heartbeat is indistinguishable from the autopilot's by sysid.**
Both arrive as sysid 1, so a test reading "the first HEARTBEAT" sometimes read
the Pico (MAV_TYPE 18, `ONBOARD_CONTROLLER`) and reported the wrong vehicle.
The detector now requires a QUADROTOR (2) heartbeat, which is the only field
that distinguishes them.

**Several "failures" were checks needing a part.** They were written as
assertions; they are now skips with a reason. A test that cannot run must say
so, not fail — the distinction matters because a wall of red hides the one
real fault.
