"""Per-component hardware tests: one file per part fitted to the aircraft.

Why this directory exists, next to `tests/`.

`tests/` is organised by *module*: one file per Python file, testing the code.
That is the right shape for regressions, but it is not how anyone debugging a
bench fault thinks. At the bench the question is "is the TF-Luna working", not
"does mavlink_uart.cpp parse frame type 30".

So this directory is organised by *component*: one file per part, and each test
states which of three things it is:

  1. a property verifiable with no hardware attached -- the wiring, the
     parameter, the protocol, the arithmetic. These always run.
  2. an interaction that needs the part present, marked `hardware`, which
     pytest deselects by default and CI therefore never runs.
  3. something that cannot be established on this bench at all. Those print
     SKIP with the reason; they never pass vacuously.

Run it as:

    make hw-tests                 # only what works with nothing attached
    make hw-tests HW=1            # include tests that need the part connected
    pytest hardware/ -v -m hardware   # just the hardware ones

The inventory below is not aspirational. Every entry is a part this thesis names
in its parts list, its schematics or its chapters, with the chapter that
documents it. A part that is not in the table has no test because it is not in
the aircraft.
"""

import pytest

# Part, the interface it presents, and where the thesis documents it.
#
# `needs` is what must be attached for the interaction tests to run at all.
# `port` is how that part appears to this host when it is attached, or None
# when it is reached only through the autopilot.

INVENTORY = [
    # ---- flight controller and companion computers -------------------------
    dict(
        part="pixhawk",
        name="Pixhawk 2.4.8 (FMUv2, ArduCopter 3.6.12)",
        iface="USB CDC",
        needs="USB",
        port=r"/dev/ttyACM",
        doc="ch:params, ch:panel, ch:hw:pixhawk",
    ),
    dict(
        part="pico",
        name="Raspberry Pi Pico 2W (RP2350)",
        iface="USB CDC",
        needs="USB",
        port=r"/dev/ttyACM",
        doc="ch:pico, ch:picosrc, ch:rate",
    ),
    dict(
        part="pizero",
        name="Raspberry Pi Zero 2W",
        iface="USB gadget / UART",
        needs="Pi",
        port=None,
        doc="ch:pi, ch:pizerolink",
    ),
    dict(
        part="stm32",
        name="STM32F303 (Zephyr)",
        iface="USB / UART",
        needs="board",
        port=None,
        doc="ch:hw:stm32",
    ),
    # ---- sensors reachable only through the autopilot ----------------------
    dict(
        part="gps",
        name="u-blox GPS + compass",
        iface="UART + I2C",
        needs="autopilot",
        port=None,
        doc="ch:ekf, ch:panel",
    ),
    dict(
        part="compass",
        name="internal + external magnetometer",
        iface="I2C",
        needs="autopilot",
        port=None,
        doc="ch:panel, c26",
    ),
    dict(
        part="imu",
        name="ICM/MPU inertial sensors",
        iface="SPI",
        needs="autopilot",
        port=None,
        doc="ch:ekf, ch:rate",
    ),
    dict(
        part="baro",
        name="MS5611 barometer",
        iface="I2C",
        needs="autopilot",
        port=None,
        doc="ch:ekf",
    ),
    dict(
        part="rangefinder",
        name="TF-Luna LiDAR",
        iface="I2C + UART",
        needs="autopilot",
        port=None,
        doc="ch:lidar, ch:theory-tof",
    ),
    dict(
        part="battery",
        name="INA219 / pack monitor (HRB 3S 1300 mAh)",
        iface="I2C / ADC",
        needs="autopilot",
        port=None,
        doc="ch:panel, c3, c4",
    ),
    # ---- actuation and power ---------------------------------------------
    dict(
        part="esc",
        name="four BLHeli-style ESCs",
        iface="PWM",
        needs="autopilot",
        port=None,
        doc="ch:theory-foundations, code/motor_mixing.py",
    ),
    dict(
        part="motor",
        name="A2212/5T 2450 KV",
        iface="3-phase",
        needs=None,
        port=None,
        doc="ch:propulsion, ch:theory-momentum2",
    ),
    dict(
        part="bec",
        name="5 V BEC to the Pixhawk and Pico",
        iface="power",
        needs=None,
        port=None,
        doc="docs/ARMING.md",
    ),
    # ---- radio ------------------------------------------------------------
    dict(
        part="rc",
        name="6-channel RC transmitter + receiver",
        iface="PPM/SBUS",
        needs="autopilot",
        port=None,
        doc="docs/ARMING.md, c26",
    ),
    dict(
        part="sik",
        name="SiK 433 MHz telemetry",
        iface="UART",
        needs="autopilot",
        port=None,
        doc="ch:theory-link",
    ),
    dict(
        part="lte",
        name="A7670 LTE modem + Open5GS/srsRAN",
        iface="PPP over USB",
        needs="modem",
        port=r"ppp",
        doc="ch:hw:links, app:lte",
    ),
    dict(
        part="hackrf",
        name="HackRF One",
        iface="USB",
        needs="SDR",
        port=None,
        doc="ch:hw:links, app:sdr",
    ),
    dict(
        part="rtlsdr",
        name="RTL-SDR (R820T)",
        iface="USB",
        needs="SDR",
        port=None,
        doc="ch:hw:links",
    ),
    dict(
        part="lora",
        name="DX-LR02 LoRa module",
        iface="UART",
        needs="module",
        port=r"/dev/ttyUSB|ttyACM",
        doc="zephyr-drone-apps/scripts",
    ),
]


def test_inventory_is_complete_and_unique():
    """Every part this aircraft carries appears once, with a chapter."""
    names = [p["part"] for p in INVENTORY]
    assert len(names) == len(set(names)), "duplicate part in the inventory"
    assert len(INVENTORY) >= 18, "the inventory has lost entries"
    for p in INVENTORY:
        assert p["doc"], f"{p['part']} has no documenting chapter"


def test_every_part_has_a_test_file():
    """The inventory is the index; each entry must have its file.

    A part listed here with no test file would be a component that silently
    goes unchecked after someone reorganises the directory.
    """
    from pathlib import Path

    here = Path(__file__).resolve().parent
    missing = []
    for p in INVENTORY:
        if not (here / f"test_{p['part']}.py").exists():
            missing.append(f"test_{p['part']}.py")
    assert not missing, f"inventory entries with no test file: {missing}"
