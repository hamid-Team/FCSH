"""The router config on the laptop must match the project's generator.

WHY THIS EXISTS

The deployed `/etc/mavlink-router/main.conf` had an input endpoint of
`Device=/dev/ttyUSB0, Baud=57600`. That is the FTDI FT231X adapter sitting on
this laptop, and it carries no MAVLink -- so the router logged *incomplete
messages* against an empty port and never saw the flight controller, which was
arriving on `/dev/ttyACM0`.

`pi/make_router_configs.py` had always generated `/dev/ttyACM0`. The deployed
file had simply drifted from it, and nothing noticed. These tests pin the two
properties that matter:

  1. the generator emits the USB CDC device, not the serial adapter
  2. the deployed file, when one is readable, agrees with the generator

Test 2 is skipped where `/etc/mavlink-router/main.conf` is not readable (CI),
because a check that cannot read its subject must say SKIP, not pass.
"""

import configparser
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GENERATOR = ROOT / "pi" / "make_router_configs.py"
LIVE = Path("/etc/mavlink-router/main.conf")


def generate(tmp_path):
    out = tmp_path / "router_laptop.conf"
    subprocess.run(
        [
            sys.executable,
            str(GENERATOR),
            "--out-laptop",
            str(out),
            "--out-pi",
            str(tmp_path / "router_pi.conf"),
        ],
        check=True,
        capture_output=True,
        cwd=ROOT,
    )
    return configparser.ConfigParser(), out


def parse(path):
    c = configparser.ConfigParser()
    assert c.read(path), f"{path} not readable"
    return c


def uart_endpoints(cfg):
    return {s: dict(cfg[s]) for s in cfg.sections() if s.lower().startswith("uartendpoint")}


def test_generator_emits_the_usb_cdc_device(tmp_path):
    _, out = generate(tmp_path)
    cfg = parse(out)
    eps = uart_endpoints(cfg)
    assert len(eps) == 1
    (dev,) = [d.get("device", "").strip() for d in eps.values()]
    assert dev == "/dev/ttyACM0", (
        f"generator points the laptop at {dev!r}; the flight controller is on "
        "/dev/ttyACM0. /dev/ttyUSB0 here is the FTDI adapter and carries no MAVLink."
    )


def test_generator_never_points_the_laptop_at_the_ftdi_adapter(tmp_path):
    _, out = generate(tmp_path)
    text = out.read_text()
    assert "/dev/ttyUSB0" not in text


@pytest.mark.skipif(not LIVE.exists(), reason="no deployed router config on this machine")
def test_deployed_config_matches_the_generator(tmp_path):
    if not LIVE.stat().st_mode & 0o444:
        pytest.skip("deployed config is not readable (needs root); cannot compare")
    try:
        live = parse(LIVE)
    except PermissionError:
        pytest.skip("deployed config is not readable (needs root); cannot compare")
    _, out = generate(tmp_path)
    gen = parse(out)

    live_eps = uart_endpoints(live)
    gen_eps = uart_endpoints(gen)
    assert len(live_eps) == 1, f"deployed has {len(live_eps)} UART endpoints"

    live_dev = [d.get("device", "").strip() for d in live_eps.values()][0]
    gen_dev = [d.get("device", "").strip() for d in gen_eps.values()][0]
    assert live_dev == gen_dev, (
        f"deployed router reads {live_dev!r} but the generator says {gen_dev!r} "
        "-- they have drifted, which is how the flight controller went unseen"
    )
