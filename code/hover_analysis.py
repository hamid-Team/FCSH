"""Hover model: thrust, motor operating point, efficiency and endurance.

The model is the same one the thesis quotes in Chapter 4. It is written as
functions returning a dict rather than as a top-level script so that every
quantity can be checked by a test; running the file still prints the report,
unchanged.
"""

import math

# Given data
rho = 1.1231  # kg/m^3  (sea level, 30 C)
Dp = 8 * 0.0254  # m, 8-inch propeller
Ct = 0.0984
Cm = 0.0068
np_ = 2  # number of blades (not used in the thrust formula below)
Nb = 2
Kv = 2450.0  # RPM/V
Rm = 0.065  # ohm
Im0 = 0.7  # A, no-load current
Um0 = 10.0  # V, nominal no-load voltage
Re = 0.005  # ohm, ESC on-resistance
Ub = 11.1  # V, 3S pack nominal
Cb = 1300.0  # mAh
C_min = 0.15  # usable fraction
m = 0.6  # kg, all-up weight
g = 9.81  # m/s^2
n = 4  # motors
I_av = 0.5  # A, avionics + gimbal

SECONDS_PER_MINUTE = 60.0
RPM_PER_RAD_S = 60.0 / (2 * math.pi)
K_COUPLING = 9.55  # N.m <-> V*RPM coupling used in the book's Eqs. 3.8-3.9


def hover_thrust_per_motor(mass_kg=None):
    """Thrust each of the `n` motors must make to hold `mass_kg` up, in N."""
    mass_kg = m if mass_kg is None else mass_kg
    return mass_kg * g / n


def rpm_for_thrust(thrust_n, radius_m=Dp / 2, ct=Ct, air_density=rho):
    """Propeller RPM needed to make `thrust_n`, from T = Ct rho (N/60)^2 D^4."""
    return SECONDS_PER_MINUTE * math.sqrt(
        thrust_n / (ct * air_density * (2 * radius_m) ** 4)
    )


def thrust_from_rpm(rpm, radius_m=Dp / 2, ct=Ct, air_density=rho):
    """Inverse of rpm_for_thrust: the thrust a propeller makes at `rpm`."""
    return ct * air_density * (rpm / SECONDS_PER_MINUTE) ** 2 * (2 * radius_m) ** 4


def hover_velocity(mass_kg, radius_m, air_density=rho):
    """Induced velocity in hover (momentum theory), in m/s.

    v = sqrt(W / (2 rho A)); zero mass gives zero velocity.
    """
    if mass_kg <= 0:
        return 0.0
    area = math.pi * radius_m**2
    return math.sqrt(mass_kg * g / (2 * air_density * area))


def motor_efficiency():
    """Shaft power over electrical input power, at the hover point, 0..1."""
    s = hover_state()
    return s["P_mech"] / s["P_elec"]


def esc_efficiency():
    """Electrical input over battery power at the hover point, 0..1."""
    s = hover_state()
    return s["P_elec"] / s["P_in"]


def hover_endurance_min(pack_mah=None, usable=C_min, battery_current=None):
    """Minutes of hover from `pack_mah` at 100% DoD, then scaled by `usable`."""
    pack_mah = Cb if pack_mah is None else pack_mah
    ib = hover_state()["Ib"] if battery_current is None else battery_current
    return pack_mah * (1 - usable) / ib * SECONDS_PER_MINUTE / 1000.0


def hover_state(mass_kg=None):
    """Every hover quantity the report prints, as a dict."""
    mass_kg = m if mass_kg is None else mass_kg

    T_per = hover_thrust_per_motor(mass_kg)
    N = rpm_for_thrust(T_per)
    M = Cm * rho * (N / SECONDS_PER_MINUTE) ** 2 * Dp**5

    Im = M * Kv * Um0 / (K_COUPLING * (Um0 - Im0 * Rm)) + Im0
    Um = ((M * Kv * Um0) / (K_COUPLING * (Um0 - Im0 * Rm)) + Im0) * Rm + (
        Um0 - Im0 * Rm
    ) / (Kv * Um0) * N

    sigma = (Um + Im * Re) / Ub
    Ie = sigma * Im

    P_mech = M * (N * 2 * math.pi / SECONDS_PER_MINUTE)
    P_elec = Um * Im
    P_in = Ub * Ie

    Ib = n * Ie + I_av
    Uh = ((M * Kv * Um0) / (K_COUPLING * (Um0 - Im0 * Rm)) + Im0) * Rm

    return {
        "mass_kg": mass_kg,
        "T_per": T_per,
        "N": N,
        "M": M,
        "Im": Im,
        "Um": Um,
        "sigma": sigma,
        "Ie": Ie,
        "P_mech": P_mech,
        "P_elec": P_elec,
        "P_in": P_in,
        "Ib": Ib,
        "Uh": Uh,
        "endurance_min": Cb * (1 - C_min) / Ib * SECONDS_PER_MINUTE / 1000.0,
    }


def report():
    """Print the report the thesis quotes. Identical to the original output."""
    s = hover_state()
    print(f"Hover thrust per motor  = {s['T_per']:.4f} N")
    print(f"Hover speed             = {s['N']:.1f} RPM")
    print(f"Hover torque            = {s['M']:.4f} N.m")
    print(f"Motor current           = {s['Im']:.2f} A")
    print(f"Motor voltage           = {s['Um']:.2f} V")
    print(f"Duty ratio (hover)      = {s['sigma'] * 100:.1f} %")
    print(f"ESC input current       = {s['Ie']:.2f} A")
    print(f"Motor efficiency        = {s['P_mech'] / s['P_elec'] * 100:.1f} %")
    print(f"ESC efficiency          = {s['P_elec'] / s['P_in'] * 100:.1f} %")
    print(f"Battery current         = {s['Ib']:.2f} A")
    print(f"Hover endurance         = {s['endurance_min']:.2f} min")


if __name__ == "__main__":
    report()
