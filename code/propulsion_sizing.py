import math

# 1. BATTERY: HRB 1300 mAh 11.1 V 90 C
Cb_mAh = 1300.0
Ub_V = 11.1
Rb_Ohm = 0.008
C_min_frac = 0.15

# 2. PROPELLER: 8x4
Dp_m = 8 * 0.0254
Ct = 0.0984
Cm = 0.0068

# 3. MOTOR: A2212/5T 2450 KV
Kv0 = 2450.0
Rm = 0.065
Im0 = 0.7
Um0 = 10.0

# 4. ESC: FLIER 30A
Re = 0.005
Ie_max = 30.0

# 5. VEHICLE
m_kg = 0.6
g = 9.81
n_rot = 4
I_other = 0.5

# 6. ATMOSPHERE
Tt_C = 25.0
h_m = 0.0

Pa = 101325.0 * (1 - 0.0065 * h_m / (273 + Tt_C)) ** 5.2561
rho = 273 * Pa / (101325.0 * (273 + Tt_C)) * 1.293

def hover_state():
    """Return the hover quantities as a dict. Pure: no printing, no I/O."""
    T_per = m_kg * g / n_rot
    N_rpm = 60.0 * math.sqrt(T_per / (rho * Dp_m**4 * Ct))
    M_Nm = Cm * rho * (N_rpm / 60.0) ** 2 * Dp_m**5
    Im = M_Nm * Kv0 * Um0 / (9.55 * (Um0 - Im0 * Rm)) + Im0
    Um = ((M_Nm * Kv0 * Um0) / (9.55 * (Um0 - Im0 * Rm)) + Im0) * Rm + (
        Um0 - Im0 * Rm) / (Kv0 * Um0) * N_rpm
    sigma = (Um + Im * Re) / Ub_V
    Ie = sigma * Im
    Ib = n_rot * Ie + I_other
    Tb_min = (Cb_mAh - C_min_frac * Cb_mAh) / Ib * 60 / 1000
    return dict(rho=rho, T_per=T_per, N_rpm=N_rpm, M_Nm=M_Nm, Im=Im, Um=Um,
                sigma=sigma, Ie=Ie, Ib=Ib, Tb_min=Tb_min)


def max_thrust():
    """Return the full-throttle quantities as a dict."""
    Im_max = 20.0
    M_max = (Im_max - Im0) * 9.55 * (Um0 - Im0 * Rm) / (Kv0 * Um0)
    N_max = (Ub_V - Im_max * Rm - Im_max * Re) * Kv0
    T_max_per = Ct * rho * (N_max / 60.0) ** 2 * Dp_m**4
    return dict(Im_max=Im_max, M_max=M_max, N_max=N_max,
                T_max_per=T_max_per, twr=4 * T_max_per / (m_kg * g))


def report():
    """Print the report the thesis quotes. Called from __main__ only."""
    h = hover_state()
    x = max_thrust()
    print("=" * 55)
    print("PROPULSION SYSTEM SIZING")
    print("=" * 55)
    print(f"Air density rho = {h['rho']:.4f} kg/m^3")
    print(f"AUW = {m_kg * 1000:.0f} g")
    print(f"Propeller Dp = {Dp_m:.4f} m ({Dp_m / 0.0254:.1f} in)")
    print(f"\nHover thrust per propeller = {h['T_per']:.4f} N "
          f"({h['T_per'] / g * 1000:.1f} g)")
    print(f"Propeller speed N = {h['N_rpm']:.1f} RPM")
    print(f"Torque M = {h['M_Nm']:.6f} N.m")
    print(f"Motor current Im = {h['Im']:.3f} A")
    print(f"Motor voltage Um = {h['Um']:.3f} V")
    print(f"ESC throttle sigma = {h['sigma']:.4f} ({h['sigma'] * 100:.1f}%)")
    print(f"ESC input current Ie = {h['Ie']:.3f} A")
    print(f"Battery current Ib = {h['Ib']:.3f} A")
    print(f"\nHover endurance (1 pack) = {h['Tb_min']:.2f} min")
    print(f"Hover endurance (2 packs) = {2 * h['Tb_min']:.2f} min")
    print("\n" + "=" * 55)
    print("FULL THROTTLE ESTIMATE")
    print("=" * 55)
    print(f"Max motor current Im_max = {x['Im_max']:.1f} A")
    print(f"Max propeller speed N_max = {x['N_max']:.0f} RPM")
    print(f"Max thrust per motor = {x['T_max_per']:.3f} N "
          f"({x['T_max_per'] / g * 1000:.0f} g)")
    print(f"Total max thrust = {4 * x['T_max_per']:.3f} N "
          f"({4 * x['T_max_per'] / g * 1000:.0f} g)")
    print(f"Thrust-to-weight ratio = {x['twr']:.2f}")
    print("=" * 55)


if __name__ == "__main__":
    report()
