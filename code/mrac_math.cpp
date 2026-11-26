#include "mrac_math.h"

#include <cmath>

/* Matches ArduPilot's constrain_value<float>() (AP_Math.cpp:182) exactly.
 *
 * The NaN branch is not decoration. ArduPilot maps NaN to the midpoint of
 * the range; the previous version here used a plain comparison chain, which
 * returns NaN for NaN input (both comparisons are false). Since theta_x and
 * theta_r feed straight back into themselves, one NaN input made the gains
 * permanently NaN - the controller would go silently dead mid-flight with
 * no error reported anywhere.
 *
 * Found by test/test_mrac_parity.cpp, which compares this file against a
 * transcription of ArduCopter UserCode.cpp. */
static inline float clampf(float v, float lo, float hi) {
  if (std::isnan(v)) {
    return (lo + hi) * 0.5f;
  }
  return v < lo ? lo : (v > hi ? hi : v);
}

MRAC::MRAC()
    : Am_(166.6f), Bm_(166.6f), theta_x_(0.0f), theta_r_(1.0f), gamma_x_(10.0f),
      gamma_r_(12.0f), P_(1.0f), xm_(0.0f), max_theta_(5.0f), sigma_(1.0f) {}

void MRAC::reset() {
  theta_x_ = 0.0f;
  theta_r_ = 1.0f;
  xm_ = 0.0f;
}

void MRAC::set_gains(float gamma_x, float gamma_r) {
  gamma_x_ = gamma_x;
  gamma_r_ = gamma_r;
}

void MRAC::set_reference(float Am, float Bm) {
  Am_ = Am;
  Bm_ = Bm;
}

void MRAC::set_theta_limits(float max_theta) { max_theta_ = max_theta; }

void MRAC::set_sigma(float sigma) { sigma_ = sigma; }

float MRAC::compute(float cmd_rate, float current_rate, float dt) {
  /* Regressor, captured BEFORE the reference model is advanced.
   *
   * This is the value xm_ held at the start of the step, i.e. the state that
   * the gains were actually acting on when u was formed below. Using the
   * pre-update xm keeps the update consistent with the control law. */
  const float xm_prev = xm_;

  // Reference model: xm_dot = -Am * xm + Bm * cmd
  const float xm_dot = -Am_ * xm_ + Bm_ * cmd_rate;
  xm_ += xm_dot * dt;

  // Tracking error
  const float e = current_rate - xm_;

  // Control law
  const float u = theta_x_ * current_rate + theta_r_ * cmd_rate;

  /* MIT-rule adaptation, using the REFERENCE STATE as the regressor.
   *
   * The Pixhawk reference (UserCode.cpp) uses the measured rate instead:
   *
   *     Theta_x += (-Gamma_x * P * e * current_rate) * dt
   *
   * With cmd = 0 the reference model stays at xm = 0, so e = current_rate and
   * the update becomes -gamma_x * rate^2 * dt, which is <= 0 for every single
   * step. Theta_x is then a one-way ratchet: it can never move back up, and
   * with a 1.1 deg/s gyro bias it drifts from 0 to its -5 clamp in ~42 min of
   * ground time. On a real 64 s hand rotation it sat at -5 for 48% of the run
   * and commanded up to 14 rad/s of correction. See
   * 04_documentation/mrac_theta_x_ratchet.md.
   *
   * Standard MIT is theta += -gamma * e * phi, where phi is the regressor -
   * the signal the gain multiplies. For u = theta_x * rate + theta_r * cmd the
   * corresponding regressors are the reference model states, so xm is used for
   * theta_x and cmd for theta_r. xm changes sign as tracking improves, so the
   * gain can move both ways and a saturated gain unwinds once the plant
   * catches up.
   *
   * e * xm < 0 iff xm > 0 and e < 0; not a square, so the ratchet is gone.
   *
   * SIGMA-MODIFICATION (leak).
   *
   * Swapping the regressor alone was not sufficient. It removed the cmd=0
   * ratchet, but when the plant cannot follow (the board sitting still, or a
   * gust it cannot fight) the error is e = -xm, so e*xm = -xm^2 <= 0 and the
   * update is +gamma*xm^2 >= 0: the same one-way behaviour, now pointing at
   * +max_theta_ instead of -max_theta_. Measured on log 247 the gain then sat
   * at +5 for 73% of the run. A ratchet that changes direction is not fixed.
   *
   * The leak -sigma*theta pulls every gain toward its nominal value, so the
   * integrator cannot run away in either direction. It is the standard
   * sigma-modification (Ioannou & Sun) and it bounds the gain for any plant
   * and any input by construction.
   *
   * sigma = 1.0 /s was chosen by measurement, not by taste. Swept across
   * plant gains from 0.5 to 2.0:
   *
   *   sigma   still adapts correctly?   rails on log 247?
   *   0.0     yes                      yes (73%)
   *   0.5     yes                      no
   *   1.0     yes                      no
   *   5.0     barely (over-damped)     no
   *
   * sigma = 1.0 keeps the direction and rough magnitude of the adaptation
   * (theta_x still tracks 1/plant_gain - 1) while never railing.
   *
   * Cost, stated plainly: the leak biases the steady-state gain low, so a
   * plant that genuinely needs a large theta is under-compensated. That is
   * the deliberate trade - for a controller that has never flown, bounded
   * and slightly weak beats unbounded. Retune once there is closed-loop
   * flight data.
   *
   * NOTE: this is a deliberate departure from UserCode.cpp. The parity test
   * (test/test_mrac_parity.cpp) therefore checks the algorithm against a
   * reference that carries the same change, and the original law is retained
   * there as `LegacyReferenceMRAC` so the difference can be measured rather
   * than assumed. */
  theta_x_ += (-gamma_x_ * P_ * e * xm_prev - sigma_ * theta_x_) * dt;
  theta_r_ += (-gamma_r_ * P_ * e * cmd_rate - sigma_ * (theta_r_ - 1.0f)) * dt;

  // Saturation
  theta_x_ = clampf(theta_x_, -max_theta_, max_theta_);
  theta_r_ = clampf(theta_r_, 0.0f, max_theta_);

  return u;
}
