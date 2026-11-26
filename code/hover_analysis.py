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

# 1. Hover thrust per motor
T_per = m * g / n
print(f"Hover thrust per motor  = {T_per:.4f} N")

# 2. Ansoft/MT formula for the coefficient (book Eq. 3.3)
#    T = Ct * rho * (N/60)^2 * Dp^4
N = 60.0 * math.sqrt(T_per / (Ct * rho * Dp**4))
print(f"Hover speed             = {N:.1f} RPM")

# 3. Torque
M = Cm * rho * (N / 60.0) ** 2 * Dp**5
print(f"Hover torque            = {M:.4f} N.m")

# 4. Motor current and voltage (book Eqs. 3.8-3.9)
Im = M * Kv * Um0 / (9.55 * (Um0 - Im0 * Rm)) + Im0
Um = ((M * Kv * Um0) / (9.55 * (Um0 - Im0 * Rm)) + Im0) * Rm + (Um0 - Im0 * Rm) / (
    Kv * Um0
) * N
print(f"Motor current           = {Im:.2f} A")
print(f"Motor voltage           = {Um:.2f} V")

# 5. ESC duty cycle and input current
sigma = (Um + Im * Re) / Ub
Ie = sigma * Im
print(f"Duty ratio (hover)      = {sigma * 100:.1f} %")
print(f"ESC input current       = {Ie:.2f} A")

# 6. Motor and ESC efficiency
P_mech = M * (N * 2 * math.pi / 60.0)
P_elec = Um * Im
P_in = Ub * Ie
print(f"Motor efficiency        = {P_mech / P_elec * 100:.1f} %")
print(f"ESC efficiency          = {P_elec / P_in * 100:.1f} %")

# 7. Battery current and endurance
Ib = n * Ie + I_av
print(f"Battery current         = {Ib:.2f} A")
Uh = ((M * Kv * Um0) / (9.55 * (Um0 - Im0 * Rm)) + Im0) * Rm
print(f"Hover endurance         = {Cb * (1 - C_min) / Ib * 60 / 1000:.2f} min")
