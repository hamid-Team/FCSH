# Motor mixing and ESC output on a Raspberry Pi Pico H.
# 50 Hz PWM (20 ms period), 1000-2000 us pulse width.

import machine
import time

ESC_PINS = [2, 3, 14, 15]  # GP2, GP3, GP14, GP15
escs = [machine.PWM(machine.Pin(p)) for p in ESC_PINS]
for e in escs:
    e.freq(50)  # 50 Hz = 20 ms period


def set_us(esc, us):
    """Set ESC pulse width in microseconds (1000-2000)."""
    esc.duty_u16(int(us * 65535 / 20000))


def mix_and_output(f, tx, ty, tz, armed):
    """
    f      : total thrust (0.0 to 1.0)
    tx     : roll moment  (-1.0 to 1.0)
    ty     : pitch moment (-1.0 to 1.0)
    tz     : yaw moment   (-1.0 to 1.0)
    armed  : bool
    """
    if not armed:
        for e in escs:
            set_us(e, 1000)
        return

    # Base throttle + differential mixing
    base = 1000 + f * 1000  # 1000..2000
    m1 = base - 300 * tx + 300 * ty + 300 * tz
    m2 = base + 300 * tx - 300 * ty + 300 * tz
    m3 = base + 300 * tx + 300 * ty - 300 * tz
    m4 = base - 300 * tx - 300 * ty - 300 * tz

    for esc, us in zip(escs, [m1, m2, m3, m4]):
        us = max(1000, min(2000, us))
        set_us(esc, us)
