# =============================================================
# quadcopter_sim.py
# Full 6-DOF simulation of a QUAD/X multicopter.
# Physics from Chapter 6 of
#   Quan, Dai, Wang -- Multicopter Design and Control Practice
#   Springer 2020.
# =============================================================

import numpy as np
import matplotlib.pyplot as plt
from dataclasses import dataclass
from scipy.integrate import solve_ivp

# ------------------------------------------------------------
# 1. Atmosphere (Eqs. 6.1-6.2)
# ------------------------------------------------------------
P_0 = 101325.0  # Pa, sea-level pressure
RHO_0 = 1.293  # kg/m^3, reference density
T_0 = 273.0  # K
LAPSE = 0.0065  # K/m
EXPON = 5.2561


def air_density(h_m=0.0, T_c=25.0):
    """Air density [kg/m^3] at altitude h_m and temperature T_c."""
    ratio = 1.0 - LAPSE * h_m / (T_0 + T_c)
    Pa = P_0 * ratio**EXPON
    return T_0 * Pa / (P_0 * (T_0 + T_c)) * RHO_0


# ------------------------------------------------------------
# 2. Component models
# ------------------------------------------------------------
@dataclass
class Propeller:
    Dp: float = 0.2032  # 8 in -> m
    Ct: float = 0.0984
    Cm: float = 0.0068


@dataclass
class MotorESC:
    Kv: float = 2450.0  # RPM/V
    Ub: float = 11.1  # V, nominal battery
    T_m: float = 0.05  # s, motor + prop time constant
    dead: float = 0.10  # ESC deadband

    @property
    def C_R(self):
        """Throttle -> steady-state speed slope [rad/s]."""
        w_full = self.Kv * self.Ub * 2.0 * np.pi / 60.0
        return w_full / (1.0 - self.dead)

    @property
    def w_b(self):
        """Zero-throttle intercept [rad/s]."""
        return -self.C_R * self.dead

    def w_steady(self, sigma):
        """Steady-state angular speed at throttle sigma in [0,1]."""
        return self.C_R * sigma + self.w_b


# ------------------------------------------------------------
# 3. Quadcopter model (Eq. 6.46, quaternion form)
# ------------------------------------------------------------
G = 9.81


def skew(v):
    """Skew-symmetric matrix for cross-product."""
    return np.array([[0.0, -v[2], v[1]], [v[2], 0.0, -v[0]], [-v[1], v[0], 0.0]])


def quat_to_rot(q):
    """Rotation matrix from body to earth (Hamilton convention)."""
    q = q / np.linalg.norm(q)
    q0, q1, q2, q3 = q
    return np.array(
        [
            [
                1 - 2 * (q2 * q2 + q3 * q3),
                2 * (q1 * q2 - q0 * q3),
                2 * (q1 * q3 + q0 * q2),
            ],
            [
                2 * (q1 * q2 + q0 * q3),
                1 - 2 * (q1 * q1 + q3 * q3),
                2 * (q2 * q3 - q0 * q1),
            ],
            [
                2 * (q1 * q3 - q0 * q2),
                2 * (q2 * q3 + q0 * q1),
                1 - 2 * (q1 * q1 + q2 * q2),
            ],
        ]
    )


class Quadcopter:
    """
    State vector (17 elements):
        [0:3]   p_e     position in earth frame           [m]
        [3:6]   v_e     velocity in earth frame           [m/s]
        [6:10]  q       quaternion, body -> earth
        [10:13] omega_b angular velocity in body frame    [rad/s]
        [13:17] w_rot   propeller angular speeds          [rad/s]
    """

    def __init__(
        self,
        m: float = 0.9,
        J: tuple = (0.01356, 0.01408, 0.02353),
        d: float = 0.225,
        cT: float = 5.026e-6,
        cM: float = 7.06e-8,
        C_d: float = 0.20,
        prop: Propeller = None,
        motor: MotorESC = None,
        rho: float = 1.184,
    ):
        self.m = m
        self.J = np.diag(J)
        self.d = d
        self.cT = cT
        self.cM = cM
        self.C_d = C_d
        self.prop = prop or Propeller()
        self.motor = motor or MotorESC()
        self.rho = rho

        # Control effectiveness matrix (Eq. 6.55)
        s = np.sqrt(2) / 2.0
        self.M4 = np.array(
            [
                [cT, cT, cT, cT],
                [-s * d * cT, s * d * cT, s * d * cT, -s * d * cT],
                [s * d * cT, -s * d * cT, s * d * cT, -s * d * cT],
                [cM, cM, -cM, -cM],
            ]
        )

    def derivative(self, t, y, sigma):
        """State derivative for scipy.integrate.solve_ivp."""
        p_e = y[0:3]
        v_e = y[3:6]
        q = y[6:10]
        omega = y[10:13]
        w_rot = y[13:17]

        # propeller first-order lag
        w_ss = np.array([self.motor.w_steady(s) for s in sigma])
        w_dot = (w_ss - w_rot) / self.motor.T_m

        # total thrust and body moments from control effectiveness
        w2 = w_rot**2
        f = self.cT * w2.sum()
        tau_b = self.M4[1:4, :] @ w2

        # rotation matrix
        R = quat_to_rot(q)

        # aerodynamic drag in body frame, opposite to velocity
        v_b = R.T @ v_e
        F_d_b = -self.C_d * v_b * np.abs(v_b)

        # thrust in body (-z) and gravity in earth (-z)
        F_T_b = np.array([0.0, 0.0, -f])
        F_g_e = np.array([0.0, 0.0, -self.m * G])

        # translational dynamics (earth frame)
        p_dot = v_e
        v_dot = (F_g_e + R @ (F_T_b + F_d_b)) / self.m

        # attitude kinematics (quaternion propagation)
        q0, qv = q[0], q[1:4]
        q_dot = np.empty(4)
        q_dot[0] = -0.5 * (qv @ omega)
        q_dot[1:] = 0.5 * (q0 * np.eye(3) + skew(qv)) @ omega

        # angular dynamics (Euler equation)
        Jw = self.J @ omega
        omega_dot = np.linalg.solve(self.J, -np.cross(omega, Jw) + tau_b)

        return np.concatenate([p_dot, v_dot, q_dot, omega_dot, w_dot])


# ------------------------------------------------------------
# 4. Driver: hover throttle, integration, plots
# ------------------------------------------------------------
def hover_sigma(drone):
    """Find sigma so that 4 * cT * w^2 = m * g."""
    w_hover = np.sqrt(drone.m * G / (4.0 * drone.cT))
    return (w_hover - drone.motor.w_b) / drone.motor.C_R


def run_hover(T_end=5.0, dt_plot=0.01, save=True):
    """Simulate a 5-second hover at 10 m and produce diagnostic plots."""
    drone = Quadcopter()
    sigma_hover = hover_sigma(drone)
    print(f"Hover throttle sigma = {sigma_hover:.4f} ({sigma_hover * 100:.2f} %)")

    # initial state: 10 m altitude (NED: z = -10) at rest
    y0 = np.zeros(17)
    y0[2] = -10.0  # z = -10 m
    y0[6] = 1.0  # identity quaternion
    y0[13:17] = np.sqrt(drone.m * G / (4.0 * drone.cT))

    sigma = np.array([sigma_hover] * 4)

    sol = solve_ivp(
        fun=lambda t, y: drone.derivative(t, y, sigma),
        t_span=(0.0, T_end),
        y0=y0,
        method="RK45",
        rtol=1e-6,
        atol=1e-9,
        dense_output=True,
    )

    # sample
    t = np.arange(0.0, T_end, dt_plot)
    y = sol.sol(t)

    # ---- plots ----
    fig, ax = plt.subplots(4, 1, figsize=(10, 11), sharex=True)

    ax[0].plot(t, -y[2], "tab:blue", lw=2)
    ax[0].set_ylabel("altitude [m]")
    ax[0].grid(True)
    ax[0].set_title("Hover simulation")

    for i in range(4):
        ax[1].plot(t, y[13 + i], lw=1.6, label=f"motor {i + 1}")
    ax[1].set_ylabel("prop speed [rad/s]")
    ax[1].grid(True)
    ax[1].legend(ncol=4, fontsize=8)

    ax[2].plot(t, np.degrees(y[10]), label="roll rate")
    ax[2].plot(t, np.degrees(y[11]), label="pitch rate")
    ax[2].plot(t, np.degrees(y[12]), label="yaw rate")
    ax[2].set_ylabel("body rate [deg/s]")
    ax[2].grid(True)
    ax[2].legend(ncol=3, fontsize=8)

    ax[3].plot(t, y[3], label="vx")
    ax[3].plot(t, y[4], label="vy")
    ax[3].plot(t, -y[5], label="vz (up)")
    ax[3].set_ylabel("velocity [m/s]")
    ax[3].set_xlabel("time [s]")
    ax[3].grid(True)
    ax[3].legend(ncol=3, fontsize=8)

    fig.tight_layout()

    if save:
        fig.savefig("hover_simulation.png", dpi=140)
        print("Saved hover_simulation.png")
    plt.show()
    return drone, sol, t


if __name__ == "__main__":
    run_hover()
