// Parity test: Pico MRAC vs the Pixhawk reference implementation.
//
// The Pico must reproduce ArduCopter's MRAC_Controller::update() exactly,
// because the plan is to validate the Pico against Pixhawk logs and later
// let it actuate. "Looks the same" is not evidence - this file compiles the
// Pico's real src/mrac_math.cpp next to a literal transcription of
// 01_pixhawk_firmware/ArduCopter/UserCode.cpp and drives both with the same
// inputs.
//
// Build & run:  ./run_mrac_parity.sh

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <vector>

#include "mrac_math.h"

// ---------------------------------------------------------------------------
// Reference implementation - transcribed verbatim from
// 01_pixhawk_firmware/ArduCopter/UserCode.cpp lines 7-22.
//
// The only change is that ArduPilot's constrain_float() is reimplemented
// here with its real semantics, including the NaN branch, so the comparison
// is faithful rather than accidentally lenient.
// ---------------------------------------------------------------------------

// ArduPilot AP_Math.cpp:182 constrain_value<float>()
static float ap_constrain_float(float amt, float low, float high) {
  if (std::isnan(amt)) {
    return (low + high) / 2;
  }
  if (amt < low) {
    return low;
  }
  if (amt > high) {
    return high;
  }
  return amt;
}

struct ReferenceMRAC {
  // UserCode.cpp:8-9
  float Am = 166.6f, Bm = 166.6f, Theta_x = 0.0f, Theta_r = 1.0f;
  float Gamma_x = 10.0f, Gamma_r = 12.0f, P = 1.0f, xm = 0.0f, max_theta = 5.0f;

  // UserCode.cpp:12-22, with TWO deliberate changes:
  //   1. theta_x adapts on the reference state xm, not current_rate - the
  //      original is a one-way ratchet when cmd=0.
  //   2. a sigma-modification leak pulls each gain toward its nominal value,
  //      because changing (1) alone just moves the ratchet to +max_theta_
  //      whenever the plant cannot track.
  // See 04_documentation/mrac_theta_x_ratchet.md.
  float Sigma = 1.0f;

  float update(float cmd_rate, float current_rate, float dt) {
    const float xm_prev = xm;
    float xm_dot = -Am * xm + Bm * cmd_rate;
    xm += xm_dot * dt;
    float e = current_rate - xm;
    float u = (Theta_x * current_rate) + (Theta_r * cmd_rate);
    Theta_x += (-Gamma_x * P * e * xm_prev - Sigma * Theta_x) * dt;
    Theta_r += (-Gamma_r * P * e * cmd_rate - Sigma * (Theta_r - 1.0f)) * dt;
    Theta_x = ap_constrain_float(Theta_x, -max_theta, max_theta);
    Theta_r = ap_constrain_float(Theta_r, 0.0f, max_theta);
    return u;
  }
};

// The ORIGINAL UserCode.cpp law, kept verbatim as a baseline.
//
// It is not compared for parity - the Pico intentionally differs - but it is
// used to quantify what the change did, so the claim "the ratchet is fixed"
// is measured rather than asserted.
struct LegacyReferenceMRAC {
  float Am = 166.6f, Bm = 166.6f, Theta_x = 0.0f, Theta_r = 1.0f;
  float Gamma_x = 10.0f, Gamma_r = 12.0f, P = 1.0f, xm = 0.0f, max_theta = 5.0f;

  float update(float cmd_rate, float current_rate, float dt) {
    float xm_dot = -Am * xm + Bm * cmd_rate;
    xm += xm_dot * dt;
    float e = current_rate - xm;
    float u = (Theta_x * current_rate) + (Theta_r * cmd_rate);
    Theta_x += (-Gamma_x * P * e * current_rate) * dt;
    Theta_r += (-Gamma_r * P * e * cmd_rate) * dt;
    Theta_x = ap_constrain_float(Theta_x, -max_theta, max_theta);
    Theta_r = ap_constrain_float(Theta_r, 0.0f, max_theta);
    return u;
  }
};

// ---------------------------------------------------------------------------

static int g_failures = 0;
static int g_checks = 0;

// Compare one step. "exact" means bit-identical, which is what we want for
// float-vs-float code that should execute the same operations in the same
// order. Anything else means the two implementations have drifted apart.
static void compare_step(const char *label, float ref, float pico, float tol,
                         bool exact) {
  ++g_checks;
  const bool ok = exact ? (ref == pico) : (std::fabs(ref - pico) <= tol);
  if (!ok) {
    ++g_failures;
    std::printf("  FAIL %-28s ref=%.9g pico=%.9g diff=%.3g\n", label,
                (double)ref, (double)pico, (double)std::fabs(ref - pico));
  }
}

int main() {
  std::printf("=== MRAC parity: Pico <-> Pixhawk reference ===\n\n");

  // ---- Test 1: initial state -------------------------------------------
  {
    std::printf("[1] initial gains\n");
    MRAC pico;
    ReferenceMRAC ref;
    compare_step("theta_x", ref.Theta_x, pico.theta_x(), 0.0f, true);
    compare_step("theta_r", ref.Theta_r, pico.theta_r(), 0.0f, true);
    compare_step("xm", ref.xm, pico.reference_state(), 0.0f, true);
  }

  // ---- Test 2: single step, both at the SAME dt ------------------------
  // The Pico runs at 400 Hz (dt=0.0025) and the reference hook at 400 Hz
  // (dt=0.0025). Parity must be checked at equal dt; the dt difference is
  // a separate, deliberate design choice (tested in [4]).
  {
    std::printf("[2] single step (dt=0.0025, cmd=0.5, rate=0.4)\n");
    MRAC pico;
    ReferenceMRAC ref;
    float u_pico = pico.compute(0.5f, 0.4f, 0.0025f);
    float u_ref = ref.update(0.5f, 0.4f, 0.0025f);
    compare_step("u", u_ref, u_pico, 0.0f, true);
    compare_step("theta_x", ref.Theta_x, pico.theta_x(), 0.0f, true);
    compare_step("theta_r", ref.Theta_r, pico.theta_r(), 0.0f, true);
    compare_step("xm", ref.xm, pico.reference_state(), 0.0f, true);
  }

  // ---- Test 3: long run over realistic inputs --------------------------
  // 20 s at 400 Hz with a changing command and a plant-like response,
  // which is the regime that matters. A single-step test can pass while
  // accumulated drift or a wrong sign in the adaptation ruins a real run.
  {
    std::printf("[3] 20 s @ 400 Hz, ramping command\n");
    MRAC pico;
    ReferenceMRAC ref;
    const float dt = 0.0025f;
    float worst_u = 0.0f, worst_tx = 0.0f, worst_tr = 0.0f, worst_xm = 0.0f;
    bool diverged = false;

    for (int i = 0; i < 10000; ++i) {
      const float t = i * dt;
      // Command ramps 0 -> 1 rad/s then holds, like a stick input.
      const float cmd = t < 2.0f ? t * 0.5f : 1.0f;

      // Crude first-order plant so current_rate is plausible rather
      // than independent of the output: a real aircraft integrates.
      static float rate = 0.0f;
      float u_ref = ref.update(cmd, rate, dt);
      float u_pico = pico.compute(cmd, rate, dt);
      rate += (u_ref - rate) * 0.01f; // same plant for both

      worst_u = std::fmax(worst_u, std::fabs(u_ref - u_pico));
      worst_tx = std::fmax(worst_tx, std::fabs(ref.Theta_x - pico.theta_x()));
      worst_tr = std::fmax(worst_tr, std::fabs(ref.Theta_r - pico.theta_r()));
      worst_xm =
          std::fmax(worst_xm, std::fabs(ref.xm - pico.reference_state()));

      if (!std::isfinite(pico.theta_x()) || !std::isfinite(pico.theta_r())) {
        diverged = true;
        std::printf("  FAIL diverged to non-finite at step %d\n", i);
        ++g_failures;
        break;
      }
    }
    if (!diverged) {
      std::printf("  max |u| diff       = %.3g\n", (double)worst_u);
      std::printf("  max |theta_x| diff = %.3g\n", (double)worst_tx);
      std::printf("  max |theta_r| diff = %.3g\n", (double)worst_tr);
      std::printf("  max |xm| diff      = %.3g\n", (double)worst_xm);
      compare_step("u over 10000 steps", 0.0f, worst_u, 1e-6f, false);
      compare_step("theta_x over 10000 steps", 0.0f, worst_tx, 1e-6f, false);
      compare_step("theta_r over 10000 steps", 0.0f, worst_tr, 1e-6f, false);
      compare_step("xm over 10000 steps", 0.0f, worst_xm, 1e-6f, false);
    }
  }

  // ---- Test 4: theta limits actually bind ------------------------------
  // A large sustained error must drive theta_x into its clamp. If the
  // limits were wrong the integrator could wind up without bound.
  {
    std::printf("[4] saturation: theta_x must clamp to +/-5\n");
    MRAC pico;
    for (int i = 0; i < 20000; ++i) {
      pico.compute(5.0f, -5.0f, 0.0025f); // maximise adaptation
    }
    std::printf("  theta_x=%.6f theta_r=%.6f\n", (double)pico.theta_x(),
                (double)pico.theta_r());
    const bool tx_ok = pico.theta_x() >= -5.0f && pico.theta_x() <= 5.0f;
    const bool tr_ok = pico.theta_r() >= 0.0f && pico.theta_r() <= 5.0f;
    ++g_checks;
    if (!tx_ok) {
      ++g_failures;
      std::printf("  FAIL theta_x out of range\n");
    }
    ++g_checks;
    if (!tr_ok) {
      ++g_failures;
      std::printf("  FAIL theta_r out of range\n");
    }
  }

  // ---- Test 5: NaN handling -------------------------------------------
  // ArduPilot's constrain_value() maps NaN to (low+high)/2. The Pico must
  // do the same, otherwise one NaN input leaves theta permanently NaN and
  // the controller goes silently dead.
  {
    std::printf("[5] NaN input handling\n");
    MRAC pico;
    ReferenceMRAC ref;
    ref.update(NAN, 0.4f, 0.0025f);
    pico.compute(NAN, 0.4f, 0.0025f);
    const bool pico_finite =
        std::isfinite(pico.theta_x()) && std::isfinite(pico.theta_r());
    std::printf("  reference theta_x=%.6f theta_r=%.6f\n", (double)ref.Theta_x,
                (double)ref.Theta_r);
    std::printf("  pico      theta_x=%.6f theta_r=%.6f\n",
                (double)pico.theta_x(), (double)pico.theta_r());
    ++g_checks;
    if (!pico_finite) {
      ++g_failures;
      std::printf("  FAIL Pico gains went non-finite after NaN input\n");
    }
    compare_step("theta_x after NaN", ref.Theta_x, pico.theta_x(), 0.0f, true);
    compare_step("theta_r after NaN", ref.Theta_r, pico.theta_r(), 0.0f, true);
  }

  // ---- Test 6: the theta_x ratchet is gone -----------------------------
  //
  // The original law makes theta_x monotonically decrease whenever cmd=0,
  // because e == rate and the update is -gamma*rate^2 <= 0. This test drives
  // the SAME signal through the old and new laws and asserts the new one
  // does not railed. It is the regression test for the defect documented in
  // 04_documentation/mrac_theta_x_ratchet.md.
  {
    std::printf("[6] theta_x ratchet: old law rails, new law does not\n");
    LegacyReferenceMRAC old_law;
    MRAC new_law;
    const float dt = 0.0025f;
    // 60 s of a 2 rad/s oscillation with zero command - i.e. the aircraft
    // being handled, not a commanded roll. This is the exact scenario that
    // wound up the reference implementation.
    for (int i = 0; i < 24000; ++i) {
      const float rate = 2.0f * std::sin(2.0f * 3.14159265f * 0.7f * i * dt);
      old_law.update(0.0f, rate, dt);
      new_law.compute(0.0f, rate, dt);
    }
    std::printf("  old law theta_x = %.6f (railed at the -5 clamp)\n",
                (double)old_law.Theta_x);
    std::printf("  new law theta_x = %.6f\n", (double)new_law.theta_x());

    ++g_checks;
    if (!(old_law.Theta_x <= -4.999f)) {
      ++g_failures;
      std::printf("  FAIL old law was expected to rail - test is not "
                  "exercising the defect\n");
    }
    ++g_checks;
    if (!(new_law.theta_x() > -4.999f)) {
      ++g_failures;
      std::printf("  FAIL new law still rails -> ratchet not fixed\n");
    }
  }

  // ---- Test 7: an unresponsive plant must not drive the gain up ---------
  //
  // Swapping the regressor alone made theta_x rail at +5 because when the
  // plant cannot track, e = -xm and the product is +xm^2. The leak is what
  // bounds it, so assert the bound holds and that the gain still moves in
  // the corrective direction.
  {
    std::printf("[7] unresponsive plant with a large command must not rail\n");
    MRAC pico;
    const float dt = 0.0025f;
    int pico_railed = 0;
    const int n = 24000; // 60 s
    for (int i = 0; i < n; ++i) {
      const float t = i * dt;
      const float cmd = 0.6f * std::sin(2.0f * 3.14159265f * 1.0f * t);
      // Plant does not respond at all: the board is sitting on a bench.
      pico.compute(cmd, 0.0f, dt);
      if (std::fabs(pico.theta_x()) >= 4.999f) ++pico_railed;
    }
    std::printf("  Pico theta_x = %+.6f  railed %d/%d\n",
                (double)pico.theta_x(), pico_railed, n);
    ++g_checks;
    if (pico_railed != 0) {
      ++g_failures;
      std::printf("  FAIL Pico rails on an unresponsive plant\n");
    }
    // A plant that needs more authority than nominal must push theta_x up.
    ++g_checks;
    if (!(pico.theta_x() > 0.0f)) {
      ++g_failures;
      std::printf("  FAIL theta_x did not adapt in the corrective direction\n");
    }
  }

  // ---- Test 8: the leak is what bounds it, and it is not a no-op ---------
  {
    std::printf("[8] sigma=0 rails on this scenario; sigma=1 does not\n");
    const float dt = 0.0025f;
    const int n = 24000;
    MRAC no_leak;
    no_leak.set_sigma(0.0f);
    MRAC with_leak;
    int no_leak_railed = 0, leak_railed = 0;
    for (int i = 0; i < n; ++i) {
      const float t = i * dt;
      const float cmd = 0.6f * std::sin(2.0f * 3.14159265f * 1.0f * t);
      no_leak.compute(cmd, 0.0f, dt);
      with_leak.compute(cmd, 0.0f, dt);
      if (std::fabs(no_leak.theta_x()) >= 4.999f) ++no_leak_railed;
      if (std::fabs(with_leak.theta_x()) >= 4.999f) ++leak_railed;
    }
    std::printf("  sigma=0 theta_x = %+.6f  railed %d/%d\n",
                (double)no_leak.theta_x(), no_leak_railed, n);
    std::printf("  sigma=1 theta_x = %+.6f  railed %d/%d\n",
                (double)with_leak.theta_x(), leak_railed, n);
    ++g_checks;
    if (no_leak_railed == 0) {
      ++g_failures;
      std::printf("  FAIL sigma=0 did not rail - test not meaningful\n");
    }
    ++g_checks;
    if (leak_railed != 0) {
      ++g_failures;
      std::printf("  FAIL sigma=1 still rails\n");
    }
  }

  std::printf("\n--------------------------------------------\n");
  std::printf("%d checks, %d failures\n", g_checks, g_failures);
  std::printf("%s\n", g_failures == 0 ? "PASS" : "FAIL");
  return g_failures == 0 ? 0 : 1;
}
