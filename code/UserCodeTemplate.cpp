// ===========================================================
// UserCode.cpp -- Vehicle API Template
// Target: ArduCopter V3.6.12 on Pixhawk 2.4.8 (FMUv2)
// ===========================================================
// Read-only. Does NOT command any actuators. Safe on
// bench and safe in flight.
// ===========================================================

#include "Copter.h"

static const char *gps_status_str(AP_GPS::GPS_Status s) {
  switch (s) {
  case AP_GPS::NO_GPS:
    return "NO_GPS";
  case AP_GPS::NO_FIX:
    return "NO_FIX";
  case AP_GPS::GPS_OK_FIX_2D:
    return "2D";
  case AP_GPS::GPS_OK_FIX_3D:
    return "3D";
  case AP_GPS::GPS_OK_FIX_3D_DGPS:
    return "3D_DGPS";
  case AP_GPS::GPS_OK_FIX_3D_RTK:
    return "3D_RTK";
  default:
    return "?";
  }
}

#define BATT_LOW_FAST_VOLT 10.5f

#ifdef USERHOOK_FASTLOOP
void Copter::userhook_FastLoop() {
  static uint32_t last_warn = 0;
  if (AP_HAL::millis() - last_warn > 2000) {
    float v = battery.voltage();
    if (v > 0.1f && v < BATT_LOW_FAST_VOLT) {
      last_warn = AP_HAL::millis();
      gcs().send_text(MAV_SEVERITY_WARNING, "BATT LOW: %.2fV", (double)v);
    }
  }
}
#endif

#ifdef USERHOOK_50HZ
void Copter::userhook_50Hz() {
  static uint32_t last_report = 0;
  if (AP_HAL::millis() - last_report < 1000)
    return;
  last_report = AP_HAL::millis();

  gcs().send_text(MAV_SEVERITY_INFO, "A: R=%.2f P=%.2f Y=%.2f",
                  (double)ahrs.roll, (double)ahrs.pitch, (double)ahrs.yaw);

  Vector3f p = ahrs.get_position();
  gcs().send_text(MAV_SEVERITY_INFO, "P: %.1f %.1f %.1f EKF=%d", (double)p.x,
                  (double)p.y, (double)p.z, (int)ahrs.healthy());

  gcs().send_text(MAV_SEVERITY_INFO, "G: %s sats=%d",
                  gps_status_str(gps.status()), (int)gps.num_sats());

  const Location &loc = gps.location();
  gcs().send_text(MAV_SEVERITY_INFO, "G pos: %.7f %.7f",
                  (double)(loc.lat * 1.0e-7f), (double)(loc.lng * 1.0e-7f));

  gcs().send_text(MAV_SEVERITY_INFO, "G alt: %.1fm spd=%.1f",
                  (double)(loc.alt * 0.01f), (double)gps.ground_speed());

  gcs().send_text(MAV_SEVERITY_INFO, "M: armed=%d spool=%d thr=%.2f",
                  (int)motors->armed(), (int)motors->get_spool_state(),
                  (double)motors->get_throttle_out());

  gcs().send_text(MAV_SEVERITY_INFO, "B: %.2fV %.2fA %d%%",
                  (double)battery.voltage(), (double)battery.current_amps(),
                  (int)battery.remaining());

  gcs().send_text(MAV_SEVERITY_INFO, "Mode: %d",
                  (int)flightmode->mode_number());
}
#endif

// Hooks enabled unconditionally by config.h must still be defined.
#ifdef USERHOOK_MEDIUMLOOP
void Copter::userhook_MediumLoop() {}
#endif
#ifdef USERHOOK_SLOWLOOP
void Copter::userhook_SlowLoop() {}
#endif
#ifdef USERHOOK_SUPERSLOWLOOP
void Copter::userhook_SuperSlowLoop() {}
#endif
