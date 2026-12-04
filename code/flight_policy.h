// flight_policy.h -- the numbers the actuation guard is configured with, and
// where each one comes from.
//
// actaution_guard.h holds the state machine; this file holds the policy it is
// instantiated with, separated so that the choices can be argued about in one
// place and tested against the aircraft's real numbers rather than accepted.
//
// Every value below has a stated basis. None is a round number chosen for
// convenience.

#pragma once

#include <cstdint>

namespace policy {

// ---- The rate scale the authority is measured against ---------------------
//
// The bench stimulus in main.cpp sweeps a commanded roll rate of 0.6 rad/s
// (BENCH_CMD_AMP). That is the largest rate the controller is ever asked to
// track in this project, so it is the natural denominator for "how much
// authority is this?".
constexpr float COMMAND_SCALE_RAD_S = 0.6f;

// ---- Q4: the authority limit ----------------------------------------------
//
// 0.05 rad/s is 1/12 of the command scale: about 8.3 %, or 2.9 deg/s.
//
// Why a twelfth and not a half. The law has never actuated, the plant has
// never been identified (Chapter 29 section 2), and the reference model is
// faster than the airframe (section 3). The first flight with authority
// should produce a measurable contribution in the log and nothing more. A
// contribution of a few percent is visible against noise and cannot overpower
// the autopilot's own loop, which continues to close underneath.
constexpr float MAX_AUTHORITY_RAD_S = COMMAND_SCALE_RAD_S / 12.0f;

// ---- Q1: the link timeout ------------------------------------------------
//
// 250 ms matches MAV_STALE_MS in main.cpp. Using the same number in both
// places matters: the controller calls its inputs stale at the same instant
// the guard calls the link lost, so there is no window in which the law is
// integrating against dead data while the guard still believes it is
// supervised.
//
// At 400 Hz the loop runs 100 iterations in 250 ms. The guard is evaluated
// every iteration, so the expected detection latency is one loop period
// (~2.5 ms) and the worst case is 250 ms.
constexpr uint32_t LINK_TIMEOUT_MS = 250;

// ---- Q2/Q4: the warm-up and the ramp -------------------------------------
//
// The law is integrated; its gain a millisecond after arming is not the gain
// it will hold. One second is 400 loop iterations, which is long enough for
// the adaptation to settle past its initial transient and short enough that
// an operator does not think the switch is broken.
constexpr uint32_t WARMUP_MS = 1000;

// Authority ramps rather than steps. A step from zero to full authority is
// itself a disturbance to the loop underneath; the ramp spreads it over the
// time it takes to go from 0 to MAX_AUTHORITY at this rate -- one second at
// the defaults, which is also the warm-up. The two were chosen together on
// purpose: authority reaches its limit exactly as the law is considered
// settled.
constexpr float RAMP_RAD_S_PER_S = MAX_AUTHORITY_RAD_S; // one second to full

// ---- Bounds the policy must keep ----------------------------------------
//
// These are asserted in test_actuation_guard.cpp. They encode the judgement
// that made the numbers what they are, so that a later edit which breaks the
// judgement fails a test rather than passing review.

// The guard must never be configured to command more than a quarter of the
// largest rate the controller is asked to track.
constexpr float MAX_PERMITTED_FRACTION = 0.25f;

// The link timeout must be short enough that a stale law cannot integrate
// for a whole second of dead data.
constexpr uint32_t MAX_PERMITTED_TIMEOUT_MS = 1000;

} // namespace policy
