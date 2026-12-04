// actuation_guard.h -- the policy layer between the adaptive law and the ESC.
//
// Why this file exists. Chapter 29 lists four questions that must be answered
// before the Pico may command an actuator, and none of them is arithmetic:
//
//   1. What happens when the Pico stops sending?
//   2. Can the Pixhawk fall back, and how does it know to?
//   3. How do two control laws avoid fighting over one actuator?
//   4. What authority limit should an unflown law be given?
//
// They are answered here as a small, testable state machine rather than in
// the middle of a control loop. The adaptive law produces an unbounded
// effort `u`; this guard decides whether any of it leaves the board, how
// much, and what replaces it when the link fails.
//
// The guard knows nothing about MAVLink, FreeRTOS or hardware. It is a pure
// function of (time, link health, requested effort) and it is unit-tested in
// code/test_actuation_guard.cpp. The firmware is responsible only for
// calling it and for transmitting what it returns.
//
// Nothing here actuates. MRAC_SHADOW_MODE stays 1 until the four decisions
// above have been made with the aircraft on a bench and a transmitter bound.

#pragma once

#include <cstdint>

#include "flight_policy.h"

namespace actuation {

// ---- Policy constants -----------------------------------------------------
//
// These are the answers to questions 1 and 4, stated as numbers so that they
// can be argued about and changed in one place.

// How long the guard waits for a fresh input before declaring the link lost.
// Matches MAV_STALE_MS in main.cpp, so "stale for the controller" and "lost
// for the guard" cannot disagree.
constexpr uint32_t LINK_TIMEOUT_MS = policy::LINK_TIMEOUT_MS;

// How long the law may run before its own output is trusted at all. A gain
// that has just been re-initialised is not yet meaningful.
constexpr uint32_t WARMUP_MS = policy::WARMUP_MS;

// The authority limit: the largest rate increment the Pico may add to the
// Pixhawk's own command, in rad/s. This is deliberately small. The law is
// bounded and no longer ratchets, but it has never been validated in flight,
// and 0.05 rad/s is about 3 deg/s -- enough to be measurable in a log, too
// small to overpower the autopilot's own loop.
constexpr float MAX_AUTHORITY_RAD_S = policy::MAX_AUTHORITY_RAD_S;

// The rate at which authority is ramped in after the link becomes healthy.
// A step from 0 to full authority is itself a disturbance; ramping gives the
// Pixhawk's loop time to absorb it. Units: rad/s per second.
constexpr float RAMP_RAD_S_PER_S = policy::RAMP_RAD_S_PER_S;

// ---- Guard state ----------------------------------------------------------

enum class State : uint8_t {
  DISARMED, // no authority, output exactly 0
  WARMING,  // link healthy, law still settling: output 0
  ACTIVE,   // authority ramping or at limit: output is bounded
  FAILSAFE, // link lost: output 0, and a flag for the autopilot
};

struct Inputs {
  uint32_t now_ms;     // monotonic milliseconds
  uint32_t last_rx_ms; // timestamp of the most recent valid input
  float requested_u;   // the law's unbounded effort, rad/s
  float dt_s;          // loop step, for the ramp
  bool armed;          // operator has enabled actuation
};

struct Output {
  State state;
  float u;              // what may be transmitted, rad/s
  bool failsafe_active; // true while the link is lost
  float authority;      // current limit in force, rad/s
};

class Guard {
public:
  explicit Guard(float max_authority = MAX_AUTHORITY_RAD_S)
      : max_authority_(max_authority) {}

  Output step(const Inputs &in) {
    const bool link_ok = (in.now_ms - in.last_rx_ms) <= LINK_TIMEOUT_MS;

    // 1. Armed is the operator's switch. Without it nothing leaves.
    if (!in.armed) {
      state_ = State::DISARMED;
      authority_ = 0.0f;
      return {state_, 0.0f, false, 0.0f};
    }

    // 2. Link loss is the guard's own decision, not the operator's.
    //    It overrides arming: a command that cannot be supervised must
    //    not be sent, however recently the operator armed.
    if (!link_ok) {
      state_ = State::FAILSAFE;
      authority_ = 0.0f;
      warmup_ms_ = 0;
      return {state_, 0.0f, true, 0.0f};
    }

    // 3. Warm-up: the law needs a moment after arming before its output
    //    means anything.
    state_ = State::WARMING;
    warmup_ms_ += static_cast<uint32_t>(in.dt_s * 1000.0f + 0.5f);
    if (warmup_ms_ < WARMUP_MS) {
      authority_ = 0.0f;
      return {state_, 0.0f, false, 0.0f};
    }

    // 4. Active: ramp authority toward the limit rather than stepping.
    state_ = State::ACTIVE;
    authority_ += RAMP_RAD_S_PER_S * in.dt_s;
    if (authority_ > max_authority_) {
      authority_ = max_authority_;
    }

    // 5. Bound the law's own output. NaN is treated as zero: a law that
    //    produces NaN must not pass it to a mixer.
    float u = in.requested_u;
    if (!(u == u)) {
      u = 0.0f;
    }
    if (u > authority_)
      u = authority_;
    if (u < -authority_)
      u = -authority_;

    return {state_, u, false, authority_};
  }

  void reset() {
    state_ = State::DISARMED;
    authority_ = 0.0f;
    warmup_ms_ = 0;
  }

  State state() const { return state_; }

private:
  float max_authority_;
  State state_ = State::DISARMED;
  float authority_ = 0.0f;
  uint32_t warmup_ms_ = 0;
};

// Human-readable state, for the STATUSTEXT line and for the test output.
inline const char *state_name(State s) {
  switch (s) {
  case State::DISARMED:
    return "DISARMED";
  case State::WARMING:
    return "WARMING";
  case State::ACTIVE:
    return "ACTIVE";
  case State::FAILSAFE:
    return "FAILSAFE";
  }
  return "?";
}

} // namespace actuation
