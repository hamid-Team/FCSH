// Replay a real Pixhawk GYR2 capture through the Pico MRAC and the Pixhawk
// reference side by side.
//
// Why this exists: test_mrac_parity.cpp proves the two implementations agree
// on synthetic inputs. That is necessary but not sufficient - it says nothing
// about how the controller behaves on the noise, dropouts and axis coupling of
// a real gyro. This harness replays log 247's actual rotation window at the
// MRAC rate and checks:
//
//   1. Pico and reference stay bit-identical on REAL data (the validation
//      gate: if they diverge here, the Pico must not actuate).
//   2. The gains stay finite and inside the clamp.
//   3. What theta_x / theta_r actually do when a human waves the aircraft.
//
// Input: a text file, one "t_seconds gx_rad_s" per line, produced by
// replay_prepare.py from the .BIN log after resampling to 400 Hz.
//
// The command is the same swept sinusoid the Pico uses in bench mode, so the
// reference model and the command-adaptation path are exercised too. The
// aircraft cannot satisfy the command while someone waves it about, which is
// exactly the condition theta_r railed under on a stationary bench - so this
// also shows whether that was a bench artefact.

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

#include "mrac_math.h"

// ---------------------------------------------------------------------------
// Reference: transcribed verbatim from
// 01_pixhawk_firmware/ArduCopter/UserCode.cpp lines 7-22, with
// constrain_float() reimplemented exactly (AP_Math.cpp:182).
// ---------------------------------------------------------------------------
static float ap_constrain_float(float amt, float low, float high) {
  if (std::isnan(amt))
    return (low + high) / 2;
  if (amt < low)
    return low;
  if (amt > high)
    return high;
  return amt;
}

struct ReferenceMRAC {
  float Am = 166.6f, Bm = 166.6f, Theta_x = 0.0f, Theta_r = 1.0f;
  float Gamma_x = 10.0f, Gamma_r = 12.0f, P = 1.0f, xm = 0.0f, max_theta = 5.0f;
  float Sigma = 1.0f;

  float update(float cmd_rate, float current_rate, float dt) {
    const float xm_prev = xm;
    float xm_dot = -Am * xm + Bm * cmd_rate;
    xm += xm_dot * dt;
    float e = current_rate - xm;
    float u = (Theta_x * current_rate) + (Theta_r * cmd_rate);
    // theta_x uses the reference state as regressor, not current_rate, and
    // both gains carry a sigma-modification leak.
    // See 04_documentation/mrac_theta_x_ratchet.md.
    Theta_x += (-Gamma_x * P * e * xm_prev - Sigma * Theta_x) * dt;
    Theta_r += (-Gamma_r * P * e * cmd_rate - Sigma * (Theta_r - 1.0f)) * dt;
    Theta_x = ap_constrain_float(Theta_x, -max_theta, max_theta);
    Theta_r = ap_constrain_float(Theta_r, 0.0f, max_theta);
    return u;
  }
};

// --- bench-mode stimulus, identical to src/main.cpp -------------------------
#define BENCH_CMD_AMP 0.6f
#define BENCH_SWEEP_F0 0.2f
#define BENCH_SWEEP_F1 4.0f
#define BENCH_SWEEP_S 20.0f
#define MRAC_LOOP_HZ 400
#define MRAC_DT (1.0f / (float)MRAC_LOOP_HZ)

static float bench_cmd(float t_s) {
  const float T = BENCH_SWEEP_S;
  const float tt = std::fmod(t_s, T);
  const float phase = 2.0f * 3.14159265f *
                      (BENCH_SWEEP_F0 * tt + (BENCH_SWEEP_F1 - BENCH_SWEEP_F0) *
                                                 tt * tt / (2.0f * T));
  return BENCH_CMD_AMP * std::sin(phase);
}

int main(int argc, char **argv) {
  const char *path = (argc > 1) ? argv[1] : "gyr2_replay_400hz.txt";
  const bool cmd_from_rc =
      (argc > 2 && std::strcmp(argv[2], "--zero-cmd") == 0);

  FILE *f = std::fopen(path, "r");
  if (!f) {
    std::perror(path);
    return 2;
  }

  std::vector<float> rates;
  float t_prev = 0.0f;
  char line[256];
  while (std::fgets(line, sizeof(line), f)) {
    if (line[0] == '#')
      continue;
    float t = 0.0f, gx = 0.0f;
    if (std::sscanf(line, "%f %f", &t, &gx) == 2)
      rates.push_back(gx);
  }
  std::fclose(f);
  (void)t_prev;

  if (rates.empty()) {
    std::fprintf(stderr, "no samples in %s\n", path);
    return 2;
  }

  MRAC pico;
  ReferenceMRAC ref;

  double max_u_diff = 0, max_tx_diff = 0, max_tr_diff = 0, max_xm_diff = 0;
  float tx_min = 1e9f, tx_max = -1e9f, tr_min = 1e9f, tr_max = -1e9f;
  float u_min = 1e9f, u_max = -1e9f;
  int nonfinite = 0;
  int tx_railed = 0, tr_railed = 0;

  const int n = (int)rates.size();
  for (int i = 0; i < n; ++i) {
    const float t = (float)i * MRAC_DT;
    const float rate = rates[i];
    const float cmd = cmd_from_rc ? 0.0f : bench_cmd(t);

    const float u_pico = pico.compute(cmd, rate, MRAC_DT);
    const float u_ref = ref.update(cmd, rate, MRAC_DT);

    if (!std::isfinite(u_pico) || !std::isfinite(pico.theta_x()) ||
        !std::isfinite(pico.theta_r())) {
      ++nonfinite;
    }

    auto d = [](float a, float b) { return std::fabs((double)a - (double)b); };
    max_u_diff = std::fmax(max_u_diff, d(u_pico, u_ref));
    max_tx_diff = std::fmax(max_tx_diff, d(pico.theta_x(), ref.Theta_x));
    max_tr_diff = std::fmax(max_tr_diff, d(pico.theta_r(), ref.Theta_r));
    max_xm_diff = std::fmax(max_xm_diff, d(pico.reference_state(), ref.xm));

    tx_min = std::fmin(tx_min, pico.theta_x());
    tx_max = std::fmax(tx_max, pico.theta_x());
    tr_min = std::fmin(tr_min, pico.theta_r());
    tr_max = std::fmax(tr_max, pico.theta_r());
    u_min = std::fmin(u_min, u_pico);
    u_max = std::fmax(u_max, u_pico);
    if (std::fabs(pico.theta_x()) >= 4.999f)
      ++tx_railed;
    if (pico.theta_r() >= 4.999f)
      ++tr_railed;
  }

  std::printf("=== MRAC replay on real GYR2 data ===\n");
  std::printf("input     : %s\n", path);
  std::printf("samples   : %d  (%.2f s at %d Hz)\n", n, n * MRAC_DT,
              MRAC_LOOP_HZ);
  std::printf("command   : %s\n",
              cmd_from_rc ? "zero (--zero-cmd)" : "bench swept sinusoid");
  std::printf("\n-- Pico vs reference (must all be 0) --\n");
  std::printf("  max |u|        diff = %.9g\n", max_u_diff);
  std::printf("  max |theta_x|  diff = %.9g\n", max_tx_diff);
  std::printf("  max |theta_r|  diff = %.9g\n", max_tr_diff);
  std::printf("  max |xm|       diff = %.9g\n", max_xm_diff);

  std::printf("\n-- controller behaviour on real motion --\n");
  std::printf("  theta_x range : %+.4f .. %+.4f\n", (double)tx_min,
              (double)tx_max);
  std::printf("  theta_r range : %+.4f .. %+.4f\n", (double)tr_min,
              (double)tr_max);
  std::printf("  u range       : %+.4f .. %+.4f\n", (double)u_min,
              (double)u_max);
  std::printf("  theta_x railed: %d / %d samples\n", tx_railed, n);
  std::printf("  theta_r railed: %d / %d samples\n", tr_railed, n);
  std::printf("  non-finite    : %d\n", nonfinite);

  int fails = 0;
  auto check = [&](bool ok, const char *what) {
    std::printf("  [%s] %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok)
      ++fails;
  };
  std::printf("\n-- verdict --\n");
  check(max_u_diff == 0.0, "u bit-identical to reference");
  check(max_tx_diff == 0.0, "theta_x bit-identical to reference");
  check(max_tr_diff == 0.0, "theta_r bit-identical to reference");
  check(max_xm_diff == 0.0, "xm bit-identical to reference");
  check(nonfinite == 0, "no non-finite state on real data");
  check(tx_max <= 5.0f && tx_min >= -5.0f, "theta_x within clamp");
  check(tr_max <= 5.0f && tr_min >= 0.0f, "theta_r within clamp");

  std::printf("\n%d checks, %d failures  %s\n", 7, fails,
              fails ? "FAIL" : "PASS");
  return fails ? 1 : 0;
}
