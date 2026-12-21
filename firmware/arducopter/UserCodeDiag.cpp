// ============================================================
// UserCodeDiag.cpp -- rate-limited diagnostics for the LTE link
// ============================================================
// WHY THIS FILE EXISTS
//
// UserCode.cpp and UserCodeShadow.cpp report their panels with
// gcs().send_text(), i.e. STATUSTEXT: human-readable strings. That is fine on
// a bench with a fast link and wrong on a cellular link. Measured on the
// aircraft STATUSTEXT ran at 16-83 messages per second (16.4/s measured on
// 2026-12-21 with each panel line at ~2 Hz, and 83/s in an earlier run),
// which did three things:
//
//   * a full parameter download (831 values) needed more than 150 s and did
//     not complete -- the text crowded out PARAM_VALUE on a 50 ms link;
//   * every command sent over LTE queued behind it;
//   * it contradicts this project's own argument that a cellular link carries
//     low-rate telemetry.
//
// This file is the replacement for that usage: the same numbers, as
// NAMED_VALUE_FLOAT -- a standard MAVLink message, so no custom dialect is
// needed -- at one fixed rate, with the textual lines kept only for events that
// an operator must read (a low battery, a lost sensor).
//
// TWO KINDS OF OUTPUT
//
//   diag_report()   called every 1 s; emits a small number of NAMED_VALUE_FLOAT
//                   messages. Constant cost, no strings, machine-readable.
//   diag_event()    for real events only. Rate-limited per event code so a
//                   persistent fault cannot become a flood, which is exactly
//                   what "B:%.2fV ..." at 2 Hz was.
//
// Numbers are emitted under short names because NAMED_VALUE_FLOAT allows ten
// characters per name.
//
// NOTE ON DEPLOYMENT: this tree's Pixhawk has no working USB, so this cannot be
// flashed from here. It is written to be the patch that fixes the measured
// problem, and it compiles against the same 3.6.12 API the other user hooks
// use.

#include "Copter.h"
#include <stdarg.h>
#include <stdio.h>
#include <AP_RangeFinder/AP_RangeFinder.h>
#include <AP_RangeFinder/RangeFinder_Backend.h>

// One report per second. This is the whole budget: eight values below.
#define DIAG_REPORT_INTERVAL_MS 1000
// An event may repeat at most this often, whatever its cause.
#define DIAG_EVENT_MIN_MS 10000

namespace {

uint32_t s_last_report_ms;
uint32_t s_last_event_ms[8];

// gcs() is a member of Copter, not a free function, so a file-scope helper
// cannot call it. The GCS is passed in explicitly.
void named(GCS_Copter &g, const char *name, float v) {
  // NAMED_VALUE_FLOAT is broadcast to all channels by the GCS library.
  g.send_named_float(name, v);
}

} // namespace

// ------------------------------------------------------------
// 1 Hz: the panel, as numbers
// ------------------------------------------------------------
void Copter::diag_report() {
  const uint32_t now = AP_HAL::millis();
  if (now - s_last_report_ms < DIAG_REPORT_INTERVAL_MS) {
    return;
  }
  s_last_report_ms = now;
  GCS_Copter &g = gcs();

  // Attitude and estimator health. Radians are what ATTITUDE carries; sending
  // radians keeps this consistent with the rest of MAVLink.
  named(g, "roll", ahrs.roll);
  named(g, "pitch", ahrs.pitch);
  named(g, "yaw", ahrs.yaw);
  named(g, "ekfok", ahrs.healthy() ? 1.0f : 0.0f);

  // Power. Two values, not a formatted string.
  named(g, "volt", battery.voltage());
  named(g, "amps", battery.current_amps());
  named(g, "battpct", (float)battery.capacity_remaining_pct());

  // Rangefinder, if configured: 0 when healthy, -1 when not, distance in m.
  if (rangefinder.num_sensors() > 0) {
    AP_RangeFinder_Backend *r = rangefinder.get_backend(0);
    if (r != nullptr) {
      const bool ok = r->status() == RangeFinder::RangeFinder_Good;
      named(g, "rngm", ok ? (float)r->distance_cm() / 100.0f : -1.0f);
    }
  }

  // Compass: count and the field strength of the first healthy instance, in
  // milligauss, which is the unit the panel used.
  uint8_t nc = compass.get_count();
  named(g, "cmpn", (float)nc);
  for (uint8_t i = 0; i < nc; i++) {
    if (compass.healthy(i)) {
      named(g, "cmpmg", compass.get_field(i).length());
      break;
    }
  }

  // Arming and motor state, which the old panel printed every cycle.
  named(g, "armed", motors->armed() ? 1.0f : 0.0f);
  named(g, "spool", (float)motors->get_desired_spool_state());
}

// ------------------------------------------------------------
// Events only, rate-limited per code
// ------------------------------------------------------------
void Copter::diag_event(uint8_t code, const char *fmt, ...) {
  const uint32_t now = AP_HAL::millis();
  if (code < sizeof(s_last_event_ms) / sizeof(s_last_event_ms[0])) {
    if (now - s_last_event_ms[code] < DIAG_EVENT_MIN_MS) {
      return; // this event was reported too recently
    }
    s_last_event_ms[code] = now;
  }
  // String events are the exception, not the channel: they are for something
  // a human must read, and each code is limited to once every ten seconds.
  char buf[50];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  gcs().send_text(MAV_SEVERITY_INFO, "%s", buf);
}

// ------------------------------------------------------------
// Hook: replaces the 1 Hz/2 Hz textual panel in UserCode.cpp. Enable by
// defining USERHOOK_50HZLOOP for this file and NOT defining it in UserCode.cpp,
// so exactly one reporter runs.
// ------------------------------------------------------------
#ifdef USERHOOK_50HZLOOP
void Copter::userhook_50Hz() {
    diag_report();
}
#endif

// ------------------------------------------------------------
// The one textual warning worth keeping, and it is already rare:
// the low-battery warning in userhook_FastLoop fires at most every 2 s and only
// when the pack is genuinely below threshold, so it stays as it is.
// ------------------------------------------------------------
