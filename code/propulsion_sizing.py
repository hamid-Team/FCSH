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

print("=" * 55)
print("PROPULSION SYSTEM SIZING")
print("=" * 55)

print(f"Air density rho = {rho:.4f} kg/m^3")
print(f"AUW = {m_kg * 1000:.0f} g")
print(f"Propeller Dp = {Dp_m:.4f} m ({Dp_m / 0.0254:.1f} in)")

# 7. HOVER CALCULATION
T_per = m_kg * g / n_rot
print(f"\nHover thrust per propeller = {T_per:.4f} N ({T_per / g * 1000:.1f} g)")

N_rpm = 60.0 * math.sqrt(T_per / (rho * Dp_m**4 * Ct))
print(f"Propeller speed N = {N_rpm:.1f} RPM")

M_Nm = Cm * rho * (N_rpm / 60.0) ** 2 * Dp_m**5
print(f"Torque M = {M_Nm:.6f} N.m")

Im = M_Nm * Kv0 * Um0 / (9.55 * (Um0 - Im0 * Rm)) + Im0
print(f"Motor current Im = {Im:.3f} A")

Um = ((M_Nm * Kv0 * Um0) / (9.55 * (Um0 - Im0 * Rm)) + Im0) * Rm + (Um0 - Im0 * Rm) / (
    Kv0 * Um0
) * N_rpm
print(f"Motor voltage Um = {Um:.3f} V")

sigma = (Um + Im * Re) / Ub_V
Ie = sigma * Im
print(f"ESC throttle sigma = {sigma:.4f} ({sigma * 100:.1f}%)")
print(f"ESC input current Ie = {Ie:.3f} A")

Ib = n_rot * Ie + I_other
print(f"Battery current Ib = {Ib:.3f} A")

Tb_min = (Cb_mAh - C_min_frac * Cb_mAh) / Ib * 60 / 1000
print(f"\nHover endurance (1 pack) = {Tb_min:.2f} min")
print(f"Hover endurance (2 packs) = {2 * Tb_min:.2f} min")

# 8. MAX THRUST ESTIMATE (full throttle)
Im_max = 20.0
M_max = (Im_max - Im0) * 9.55 * (Um0 - Im0 * Rm) / (Kv0 * Um0)
N_max = (Ub_V - Im_max * Rm - Im_max * Re) * Kv0
T_max_per = Ct * rho * (N_max / 60.0) ** 2 * Dp_m**4

print("\n" + "=" * 55)
print("FULL THROTTLE ESTIMATE")
print("=" * 55)
print(f"Max motor current Im_max = {Im_max:.1f} A")
print(f"Max propeller speed N_max = {N_max:.0f} RPM")
print(f"Max thrust per motor = {T_max_per:.3f} N ({T_max_per / g * 1000:.0f} g)")
print(f"Total max thrust = {4 * T_max_per:.3f} N ({4 * T_max_per / g * 1000:.0f} g)")
print(f"Thrust-to-weight ratio = {4 * T_max_per / (m_kg * g):.2f}")
print("=" * 55)
