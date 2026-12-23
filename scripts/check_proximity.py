#!/usr/bin/env python3
"""Gate for the near-surface thrust model.

WHAT THIS CHECKS, AND WHY EACH ONE

`code/proximity_effect.py` predicts how much more thrust a rotor makes close to a
surface. A wrong number there is silent: the flight controller never reports
'ground effect', so the only defence is a check that the model behaves the way
the theory says it must.

  1. MONOTONICITY   eta must decrease as height increases. If it ever rises with
                    height, the ratio has been inverted somewhere.
  2. BOUNDS         eta must be >= 1 (a surface never reduces thrust in this
                    model) and finite wherever the model claims validity.
  3. LIMIT          at large height eta -> 1 from above; far from a surface the
                    correction must vanish, not drift.
  4. SINGULARITY    inside the model's domain of validity the result is a number;
                    outside it the result is nan WITH a reason. A caller that
                    receives a plausible number where the model does not apply
                    is the failure this prevents.
  5. REFERENCE      two values checked against the closed form computed
                    independently, so a typo in the constant cannot pass.
  6. BENCH HEIGHTS  the four heights the bench test plans to measure exist and
                    are ordered, so code and test plan cannot disagree.

Exit status is non-zero on any failure. Prints PASS/FAIL per check, in the style
of scripts/verify.sh.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

import proximity_effect as pe  # noqa: E402

fails = 0


def check(ok: bool, name: str, detail: str = "") -> None:
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" -- {detail}" if detail else ""))
    if not ok:
        fails += 1


def main() -> int:
    R = pe.ROTOR_RADIUS_M
    print(f"proximity model: R = {R:.4f} m")

    # 1. monotonicity across a dense sweep inside the valid range
    zs = [R * (0.5 + 0.02 * i) for i in range(int((8.0 - 0.5) / 0.02))]
    etas = [pe.eta_ground_effect(z, R).eta for z in zs]
    monotonic = all(b <= a + 1e-12 for a, b in zip(etas, etas[1:], strict=False))
    check(
        monotonic, "eta decreases as height increases", f"{len(etas)} samples from 0.5 to 8 radii"
    )

    # 2. bounds
    check(all(e >= 1.0 for e in etas), "eta is never below 1", f"min {min(etas):.4f}")
    check(all(math.isfinite(e) for e in etas), "eta is finite in the valid range")

    # 2b. the model must not have a hidden ceiling: near the edge of its own
    #     validity (denominator small) it must stay the closed form, not be
    #     clamped or substituted. A mutant that substitutes a large constant
    #     below some denominator passed every other check because it only
    #     differs where the denominator is small.
    for ratio in (0.5001, 0.51, 0.55, 0.6, 0.7, 0.9):
        z = ratio * R
        expect = 1.0 / (1.0 - (R / (4.0 * z)) ** 2)
        got = pe.eta_ground_effect(z, R).eta
        check(
            abs(got - expect) < 1e-9,
            f"no clamp at z/R = {ratio} (largest eta {expect:.3f})",
        )

    # 3. limit to unity at height
    far = pe.eta_ground_effect(50 * R, R)
    check(
        far.valid and abs(far.eta - 1.0) < 1e-3,
        "eta -> 1 far from the surface",
        f"eta(50R) = {far.eta:.5f}",
    )

    # 4. invalidity is reported, not guessed -- across the WHOLE unsupported
    #    band, not one sample. A mutant that only refuses below zero still
    #    produced nan at 0.2R by accident while returning 3.27 at 0.3R, and a
    #    single sample missed it.
    band = [0.05 + 0.01 * i for i in range(int((pe.MIN_VALID_Z_OVER_R - 0.05) / 0.01))]
    refused = [pe.eta_ground_effect(r * R, R) for r in band]
    bad = [
        (r, p.eta) for r, p in zip(band, refused, strict=False) if p.valid or not math.isnan(p.eta)
    ]
    check(
        not bad,
        f"every height below {pe.MIN_VALID_Z_OVER_R}R returns nan",
        f"{len(band)} samples"
        if not bad
        else f"{len(bad)} accepted, e.g. z/R={bad[0][0]:.2f} -> {bad[0][1]:.3f}",
    )
    check(all(p.note for p in refused), "every refusal carries a reason")

    # the boundary itself: at exactly MIN_VALID the model must answer
    edge = pe.eta_ground_effect(pe.MIN_VALID_Z_OVER_R * R, R)
    check(
        edge.valid and math.isfinite(edge.eta),
        "the model answers at its own boundary",
        f"eta({pe.MIN_VALID_Z_OVER_R}R) = {edge.eta:.4f}",
    )

    # 5. reference values against the closed form, computed here independently
    for ratio in (0.5, 1.0, 2.0):
        z = ratio * R
        expect = 1.0 / (1.0 - (R / (4.0 * z)) ** 2)
        got = pe.eta_ground_effect(z, R).eta
        check(abs(got - expect) < 1e-9, f"matches closed form at z/R = {ratio}", f"{got:.6f}")

    # 6. the bench heights exist and are ordered
    hs = pe.BENCH_HEIGHTS_OVER_R
    check(list(hs) == sorted(hs) and hs[0] > 0, "bench heights present and ascending", str(hs))

    # 6b. the prediction must lie inside the acceptance bands the bench document
    #     promises. If a constant drifts, the document and the code disagree and
    #     the bench result would be judged against the wrong range.
    for ratio, (lo, hi) in pe.ACCEPTANCE_BANDS.items():
        pred = pe.eta_ground_effect(ratio * R, R).eta
        check(
            lo <= pred <= hi,
            f"prediction at z/R = {ratio} lies inside its band",
            f"pred {pred:.3f} vs [{lo}, {hi}]",
        )

    # 7. thrust helper agrees with eta, and refuses where eta refuses
    t_open = 5.0
    t_near = pe.expected_thrust_n(t_open, 0.5 * R, R)
    check(
        abs(t_near - t_open * pe.eta_ground_effect(0.5 * R, R).eta) < 1e-12,
        "thrust helper agrees with eta",
    )
    check(
        math.isnan(pe.expected_thrust_n(t_open, 0.1 * R, R)),
        "thrust helper refuses in the invalid range too",
    )

    print()
    if fails:
        print(f"FAIL: {fails} proximity check(s) failed")
        return 1
    print(
        f"PASS  proximity model: {len(etas)}-point sweep, monotone, bounded, "
        "and invalid where the theory is invalid"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
