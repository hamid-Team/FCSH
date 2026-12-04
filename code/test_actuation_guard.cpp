// test_actuation_guard.cpp -- the four safety questions, as assertions.
//
// Chapter 29 says a controller must not be given authority until four things
// are decided. This file is those decisions, executable. It needs no
// hardware and no MAVLink: the guard is pure.
//
//   ./test_actuation_guard            # run
//   make test                          # run from the repository root
//
// Exit code 0 only if every check passes.

#include "../code/actuation_guard.h"
#include "../code/flight_policy.h"

#include <cmath>
#include <cstdio>
#include <cstring>

using namespace actuation;

static int g_pass = 0;
static int g_fail = 0;

static void check(bool ok, const char *what) {
  if (ok) {
    ++g_pass;
  } else {
    ++g_fail;
    std::printf("  FAIL  %s\n", what);
  }
}

static Inputs make(uint32_t now, uint32_t last_rx, float u, bool armed,
                   float dt = 0.0025f) {
  Inputs in{};
  in.now_ms = now;
  in.last_rx_ms = last_rx;
  in.requested_u = u;
  in.dt_s = dt;
  in.armed = armed;
  return in;
}

// Advance a guard through warm-up so a test can reach ACTIVE quickly.
static Output run_to_active(Guard &g, uint32_t *t, uint32_t rx_lag = 0) {
  Output out{};
  for (int i = 0; i < 500; ++i) { // 500 * 2.5 ms = 1.25 s
    *t += 3;
    out = g.step(make(*t, *t - rx_lag, 0.0f, true));
  }
  return out;
}

// ---------------------------------------------------------------------------
// Question 1: what happens when the Pico stops sending?
// ---------------------------------------------------------------------------

static void q1_link_loss() {
  Guard g;
  uint32_t t = 1000;

  Output out = run_to_active(g, &t);
  check(out.state == State::ACTIVE, "reaches ACTIVE while the link is fresh");

  // The Pixhawk goes quiet. One tick past the timeout the guard must have
  // dropped authority to exactly zero and raised the failsafe flag.
  out = g.step(make(t + LINK_TIMEOUT_MS + 1, t, 0.4f, true));
  check(out.state == State::FAILSAFE, "link loss enters FAILSAFE");
  check(out.u == 0.0f, "failsafe output is exactly zero");
  check(out.failsafe_active, "failsafe flag is raised");
  check(out.authority == 0.0f, "authority is zero in failsafe");

  // A huge requested effort during failsafe must still be zero.
  out = g.step(make(t + LINK_TIMEOUT_MS + 2, t, 99.0f, true));
  check(out.u == 0.0f, "failsafe cannot be overridden by a large u");

  // The link returns. Authority must ramp, not jump to full.
  out = g.step(
      make(t + LINK_TIMEOUT_MS + 3, t + LINK_TIMEOUT_MS + 3, 0.4f, true));
  check(out.state == State::WARMING || out.state == State::ACTIVE,
        "recovery leaves failsafe");
  check(std::fabs(out.u) <= MAX_AUTHORITY_RAD_S, "recovery is bounded");
}

// ---------------------------------------------------------------------------
// Question 2: can the autopilot fall back? The guard's half of that answer is
// that it asks for nothing while it is not in control.
// ---------------------------------------------------------------------------

static void q2_fallback() {
  Guard g;
  uint32_t t = 1000;

  // Before arming, the guard must request exactly nothing.
  Output out = g.step(make(t, t, 1.0f, false));
  check(out.state == State::DISARMED, "disarmed state before arming");
  check(out.u == 0.0f, "disarmed requests no authority");

  // After arming, during warm-up, still nothing.
  out = g.step(make(t + 5, t + 5, 1.0f, true));
  check(out.state == State::WARMING, "armed enters WARMING first");
  check(out.u == 0.0f, "warm-up requests no authority");

  // The autopilot keeps its own loop throughout: the guard never returns a
  // value that would be mistaken for a full rate command.
  out = run_to_active(g, &t);
  check(std::fabs(out.u) <= MAX_AUTHORITY_RAD_S,
        "even when ACTIVE the output cannot exceed the authority limit");
}

// ---------------------------------------------------------------------------
// Question 3: how do two laws avoid fighting over one actuator?
// The guard's answer is that it expresses authority as a bounded increment on
// top of the autopilot's command, never as a replacement for it.
// ---------------------------------------------------------------------------

static void q3_no_fighting() {
  Guard g;
  uint32_t t = 1000;
  run_to_active(g, &t);

  // An enormous request is clamped, not passed through.
  Output out = g.step(make(t + 3, t + 3, 1000.0f, true));
  check(std::fabs(out.u) <= MAX_AUTHORITY_RAD_S,
        "a runaway law is clamped to the authority limit");
  check(out.u <= MAX_AUTHORITY_RAD_S + 1e-6f, "clamp is symmetric (positive)");

  out = g.step(make(t + 6, t + 6, -1000.0f, true));
  check(out.u >= -MAX_AUTHORITY_RAD_S - 1e-6f, "clamp is symmetric (negative)");

  // A NaN must become zero, not propagate to a mixer.
  out = g.step(make(t + 9, t + 9, std::nanf(""), true));
  check(out.u == 0.0f, "NaN output becomes zero");
}

// ---------------------------------------------------------------------------
// Question 4: what authority should an unflown law get?
// The answer is in the ramp: authority is granted gradually, and is small.
// ---------------------------------------------------------------------------

static void q4_authority_ramp() {
  Guard g;
  uint32_t t = 1000;

  // Step to ACTIVE and capture the authority at the first active tick.
  Output out{};
  for (int i = 0; i < 2000; ++i) {
    t += 3;
    out = g.step(make(t, t, 0.0f, true));
    if (out.state == State::ACTIVE)
      break;
  }
  check(out.state == State::ACTIVE, "reaches ACTIVE after warm-up");
  const float first = out.authority;

  // Authority grows while the link is healthy...
  Output later{};
  for (int i = 0; i < 100; ++i) {
    t += 3;
    later = g.step(make(t, t, 0.0f, true));
  }
  check(later.authority > first, "authority ramps up while active");

  // ...and stops at the limit rather than continuing.
  for (int i = 0; i < 20000; ++i) {
    t += 3;
    later = g.step(make(t, t, 0.0f, true));
  }
  check(std::fabs(later.authority - MAX_AUTHORITY_RAD_S) < 1e-6f,
        "authority stops at the configured limit");

  // The limit itself must be small: a guard that permits a full rate
  // command is not a guard.
  check(MAX_AUTHORITY_RAD_S <= 0.10f,
        "the authority limit is a small fraction of a rate command");
}

// ---------------------------------------------------------------------------
// Reset
// ---------------------------------------------------------------------------

static void reset_behaviour() {
  Guard g;
  uint32_t t = 1000;
  run_to_active(g, &t);
  g.reset();
  Output out = g.step(make(t + 3, t + 3, 0.5f, true));
  check(out.state == State::WARMING || out.state == State::DISARMED,
        "reset returns to a non-actuating state");
  check(out.u == 0.0f, "reset clears authority");
}

// ---------------------------------------------------------------------------
// The policy itself. These are the judgements behind the four numbers, stated
// so that an edit which quietly breaks them fails here rather than in flight.
// ---------------------------------------------------------------------------

static void policy_is_sane() {
    namespace P = policy;

    // Q4: the authority is a small fraction of the largest command the
    // controller is ever asked to track.
    const float fraction = P::MAX_AUTHORITY_RAD_S / P::COMMAND_SCALE_RAD_S;
    check(fraction <= P::MAX_PERMITTED_FRACTION,
          "authority stays a small fraction of the command scale");
    check(fraction > 0.0f, "authority is non-zero");

    // A contribution of a few percent is visible in a log; below 1% it would
    // not be distinguishable from gyro noise, above 25% it stops being a
    // contribution and starts being a takeover.
    check(fraction >= 0.01f, "authority is large enough to be measurable");
    check(fraction <= 0.25f, "authority is far below a takeover");

    // Q1: the timeout is short enough that a stale law cannot integrate
    // against dead data for long.
    check(P::LINK_TIMEOUT_MS <= P::MAX_PERMITTED_TIMEOUT_MS,
          "link timeout is bounded");
    check(P::LINK_TIMEOUT_MS >= 50u,
          "link timeout is not so short it trips on jitter");

    // Q4: the ramp reaches full authority in a time of the same order as the
    // warm-up, so the two are understood together.
    const float ramp_s = P::MAX_AUTHORITY_RAD_S / P::RAMP_RAD_S_PER_S;
    const float warm_s = (float)P::WARMUP_MS / 1000.0f;
    check(ramp_s >= 0.5f * warm_s && ramp_s <= 2.0f * warm_s,
          "ramp time and warm-up are of the same order");

    // The guard's own default must agree with the policy, or the firmware
    // would be built with a different limit than the one tested.
    check(std::fabs(MAX_AUTHORITY_RAD_S - P::MAX_AUTHORITY_RAD_S) < 1e-6f,
          "actuation_guard default matches the policy");
    check(LINK_TIMEOUT_MS == P::LINK_TIMEOUT_MS,
          "actuation_guard timeout matches the policy");
    check(WARMUP_MS == P::WARMUP_MS,
          "actuation_guard warm-up matches the policy");
}

int main() {
  std::printf("actuation guard: the four questions of Chapter 29\n\n");

  std::printf("Q1  what happens when the Pico stops sending?\n");
  q1_link_loss();

  std::printf("Q2  can the autopilot fall back?\n");
  q2_fallback();

  std::printf("Q3  how do two laws avoid fighting over one actuator?\n");
  q3_no_fighting();

  std::printf("Q4  what authority should an unflown law get?\n");
  q4_authority_ramp();

  std::printf("reset\n");
  reset_behaviour();

  std::printf("policy\n");
  policy_is_sane();

  std::printf("\n%d checks, %d failures\n", g_pass + g_fail, g_fail);
  return g_fail == 0 ? 0 : 1;
}
