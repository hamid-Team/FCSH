"""Near-surface thrust effect: the classical model, with its limits stated.

WHY THIS FILE EXISTS

This project's hover analysis assumes thrust in open air. Near the ground that
assumption fails, and the aircraft has already taken off and landed: the
ducted-fan CFD literature measures up to 20-26 % more thrust within four rotor
radii of the ground, and the effect is invisible in every telemetry field the
flight controller reports.

WHAT THIS IS

The Cheeseman-Bennett model, in its standard out-of-ground-effect ratio form:

    eta(z) = 1 / (1 - (R / (4 z))^2)        eta = T_in_ground_effect / T_open_air

where R is the rotor radius and z the rotor height above the surface. It is a
first-order result: it predicts an unbounded rise as z -> R/4, which is where its
own assumptions (an actuator disc, no viscosity, no wake recirculation) collapse.

WHAT THIS IS NOT

It is NOT a model of this aircraft. No measurement of this airframe's proximity
effect has been made. It is the theory the thesis was missing, recorded so that
(a) near-surface cases can be exercised in tests, and (b) the size of the effect
is known before anything is flown low. When bench data exists, it replaces the
prediction, and the difference between the two is the finding.

The 8x4 in propeller gives R = 4 in = 0.1016 m (thesis Ch. 4).
"""

from __future__ import annotations

from dataclasses import dataclass

# 8x4 in propeller: radius 4 in
ROTOR_RADIUS_M = 4 * 0.0254

# Below this ratio the model is outside its validity: the singularity at z/R=0.25
# is an artefact, not physics. Reported rather than clipped, so a caller cannot
# silently get a plausible number where the theory does not apply.
MIN_VALID_Z_OVER_R = 0.5

# Above this many radii the effect is under 1 %, which is the literature's own
# cut-off for "no longer in ground effect".
NEGLIGIBLE_Z_OVER_R = 4.0


@dataclass(frozen=True)
class Proximity:
    z_over_r: float
    eta: float
    valid: bool
    note: str


def eta_ground_effect(z_m: float, radius_m: float = ROTOR_RADIUS_M) -> Proximity:
    """Thrust multiplier for a rotor hovering `z_m` above a surface.

    Returns a Proximity, always: an invalid ratio returns eta=nan with the reason,
    because a caller that receives a number will use it.
    """
    if radius_m <= 0:
        raise ValueError(f"radius must be positive, got {radius_m}")
    if z_m < 0:
        raise ValueError(f"height must not be negative, got {z_m}")

    ratio = z_m / radius_m
    if ratio < MIN_VALID_Z_OVER_R:
        return Proximity(
            ratio,
            float("nan"),
            False,
            f"z/R {ratio:.2f} is below {MIN_VALID_Z_OVER_R}; "
            "the model is singular near the ground and predicts nothing",
        )
    # eta = 1 / (1 - (R/4z)^2), written with the ratio to avoid a unit mistake
    denom = 1.0 - (1.0 / (4.0 * ratio)) ** 2
    if denom <= 0:
        return Proximity(
            ratio, float("nan"), False, "denominator non-positive: outside the model's domain"
        )
    eta = 1.0 / denom
    note = ""
    if ratio > NEGLIGIBLE_Z_OVER_R:
        note = f"above {NEGLIGIBLE_Z_OVER_R} radii: effect under 1 %, negligible"
    return Proximity(ratio, eta, True, note)


def expected_thrust_n(
    thrust_open_air_n: float, z_m: float, radius_m: float = ROTOR_RADIUS_M
) -> float:
    """Thrust near a surface, from a known open-air thrust. nan when invalid."""
    p = eta_ground_effect(z_m, radius_m)
    if not p.valid:
        return float("nan")
    return thrust_open_air_n * p.eta


# The four heights the bench test would use, in rotor radii. Kept here so the
# test plan and the code cannot disagree about what is being measured.
BENCH_HEIGHTS_OVER_R = (0.5, 1.0, 2.0, 4.0)

# Acceptance bands for the bench measurement in docs/GROUND_EFFECT_BENCH.md:
# z/R -> (lowest eta, highest eta) that would count as consistent with theory.
# A measured eta outside its band is a finding, not a failed test. The 0.5 R band
# is deliberately wide because the model over-predicts near its own singularity.
ACCEPTANCE_BANDS = {
    0.5: (1.10, 1.40),
    1.0: (1.00, 1.10),
    2.0: (1.00, 1.03),
    4.0: (0.99, 1.01),
}


def table(radius_m: float = ROTOR_RADIUS_M):
    """The predicted table at the bench heights: [(z/R, z_m, eta), ...]."""
    out = []
    for r in BENCH_HEIGHTS_OVER_R:
        z = r * radius_m
        out.append((r, z, eta_ground_effect(z, radius_m).eta))
    return out


if __name__ == "__main__":
    print(f"rotor radius  : {ROTOR_RADIUS_M:.4f} m (8x4 in propeller)")
    print(f"{'z/R':>5} {'z (m)':>8} {'eta':>7}  thrust vs open air")
    for r, z, e in table():
        print(f"{r:5.1f} {z:8.4f} {e:7.3f}  +{(e - 1) * 100:5.1f} %")
