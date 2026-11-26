#include "Copter.h"
#include "UserCode.h"
#include <AP_RangeFinder/RangeFinder.h>

// Read-only status panel for ArduCopter 3.6.12 (Pixhawk 2.4.8).
// Emits six lines at 1 Hz via gcs().send_text(), plus one rotating
// detail line every 5 s. Verifies the KCF gimbal pass-through by
// reading the AUX PWM outputs directly, because SERVO_OUTPUT_RAW
// does not populate servo9_raw/servo10_raw on this firmware.

#ifdef USERHOOK_FASTLOOP
void Copter::userhook_FastLoop() {}
#endif

#ifdef USERHOOK_SUPERSLOWLOOP
void Copter::userhook_SuperSlowLoop() {
  const uint32_t now_ms = AP_HAL::millis();
  static uint32_t last_panel_ms = 0;
  static uint32_t last_detail_ms = 0;
  static uint8_t detail_index = 0;

  if (now_ms - last_panel_ms < 1000) {
    return;
  }
  last_panel_ms = now_ms;

  // --- attitude and EKF health ---------------------------------
  const float roll = ahrs.roll;
  const float pitch = ahrs.pitch;
  const float yaw = ahrs.yaw;
  const bool ekf_ok = ahrs.get_filter_status().flags.attitude;
  gcs().send_text(MAV_SEVERITY_INFO, "A:R=%.2f P=%.2f Y=%.2f EKF=%u",
                  (double)roll, (double)pitch, (double)yaw, (unsigned)ekf_ok);

  // --- rangefinder ---------------------------------------------
  RangeFinder *rng = rangefinder();
  float rng_m = 0.0f;
  if (rng != nullptr) {
    rng_m = rng->distance() * 0.01f;
  }
  gcs().send_text(MAV_SEVERITY_INFO, "RNG:%.2fm", (double)rng_m);

  // --- gimbal pass-through: RC 6/7 vs AUX1/AUX2 -----------------
  uint16_t rcin6 = 0, rcin7 = 0;
  if (rc().channel(5)->get_radio_in() > 0) {
    rcin6 = rc().channel(5)->get_radio_in();
  }
  if (rc().channel(6)->get_radio_in() > 0) {
    rcin7 = rc().channel(6)->get_radio_in();
  }

  uint16_t aux1 = 0, aux2 = 0;
  SRV_Channels::get_output_pwm(SRV_Channel::k_rcin7, aux1);
  SRV_Channels::get_output_pwm(SRV_Channel::k_rcin6, aux2);

  gcs().send_text(MAV_SEVERITY_INFO, "GMB:RC6=%u RC7=%u A1=%u A2=%u",
                  (unsigned)rcin6, (unsigned)rcin7, (unsigned)aux1,
                  (unsigned)aux2);

  // --- arm state ------------------------------------------------
  gcs().send_text(MAV_SEVERITY_INFO, "M:armed=%u", (unsigned)motors->armed());

  // --- battery --------------------------------------------------
  const AP_BattMonitor &batt = battery;
  gcs().send_text(MAV_SEVERITY_INFO, "B:%.2fV %.2fA", (double)batt.voltage(),
                  (double)batt.current_amps());

  // --- compass --------------------------------------------------
  Compass &cmp = compass;
  char c0 = '?', c1 = '?';
  float mg0 = 0.0f, mg1 = 0.0f;
  uint32_t age0 = 0, age1 = 0;

  auto classify = [](const Compass &c, uint8_t i, float &mG,
                     uint32_t &age) -> char {
    if (!c.healthy(i)) {
      return 'D';
    }
    const Vector3f f = c.get_field(i);
    mG = f.length() * 1000.0f;
    age = c.last_update_ms(i);
    if (mG < 150.0f) {
      return 'L';
    }
    if (mG > 1500.0f) {
      return 'H';
    }
    return 'K';
  };

  c0 = classify(cmp, 0, mg0, age0);
  c1 = classify(cmp, 1, mg1, age1);
  gcs().send_text(MAV_SEVERITY_INFO, "CMP:n=%u [%c%c] mG=%.0f age=%u",
                  (unsigned)cmp.get_count(), c0, c1, (double)mg0,
                  (unsigned)age0);

  // --- rotating detail line every 5 s ---------------------------
  if (now_ms - last_detail_ms < 5000) {
    return;
  }
  last_detail_ms = now_ms;
  detail_index = (detail_index + 1) % 2;

  if (detail_index == 0) {
    const AP_GPS &gps = AP::gps();
    const Location loc = gps.location();
    gcs().send_text(MAV_SEVERITY_INFO, "G:3D sats=%u",
                    (unsigned)gps.num_sats());
    const double lat_deg = (double)loc.lat * 1.0e-7;
    const double lng_deg = (double)loc.lng * 1.0e-7;
    gcs().send_text(MAV_SEVERITY_INFO, "Gp:%.5f,%.5f", lat_deg, lng_deg);
  } else {
    gcs().send_text(MAV_SEVERITY_INFO, "CMP0: h=%u mG=%.0f age=%u",
                    (unsigned)cmp.healthy(0), (double)mg0, (unsigned)age0);
    gcs().send_text(MAV_SEVERITY_INFO, "CMP1: h=%u mG=%.0f age=%u",
                    (unsigned)cmp.healthy(1), (double)mg1, (unsigned)age1);
  }
}
#endif
