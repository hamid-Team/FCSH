// ============================================================
// UserCode.cpp -- Complete Module Test Panel
// Target: ArduCopter V3.6.12 on Pixhawk 2.4.8 (FMUv2)
// Tests: AHRS, EKF, GPS, Motors, Battery, Rangefinder, Gimbal,
//        Compass (multi-instance), Flight Mode
// ============================================================
// READ-ONLY. Does not command any actuator.
// ============================================================
#include "Copter.h"
#include <AP_RangeFinder/AP_RangeFinder.h>
#include <AP_RangeFinder/RangeFinder_Backend.h>

// ---- Tunables ----
#define BATT_LOW_FAST_VOLT      10.5f
#define REPORT_INTERVAL_MS      1000     // 1 Hz fast panel
#define SLOW_REPORT_INTERVAL_MS 5000     // 0.2 Hz rotating detail

// ---- String helpers ----
static const char* gps_status_str(AP_GPS::GPS_Status s) {
    switch (s) {
        case AP_GPS::NO_GPS:             return "NO_GPS";
        case AP_GPS::NO_FIX:             return "NO_FIX";
        case AP_GPS::GPS_OK_FIX_2D:      return "2D";
        case AP_GPS::GPS_OK_FIX_3D:      return "3D";
        case AP_GPS::GPS_OK_FIX_3D_DGPS: return "3D_DGPS";
        case AP_GPS::GPS_OK_FIX_3D_RTK_FLOAT: return "3D_RTK_F";
        case AP_GPS::GPS_OK_FIX_3D_RTK_FIXED: return "3D_RTK_X";
        default:                         return "?";
    }
}

static const char* rng_status_str(RangeFinder::RangeFinder_Status s) {
    switch (s) {
        case RangeFinder::RangeFinder_NotConnected:   return "NC";
        case RangeFinder::RangeFinder_NoData:         return "NODATA";
        case RangeFinder::RangeFinder_OutOfRangeLow:  return "LOW";
        case RangeFinder::RangeFinder_OutOfRangeHigh: return "HIGH";
        case RangeFinder::RangeFinder_Good:           return "OK";
        default:                                         return "?";
    }
}

// Per-compass status character:
//   D = dead (not healthy)
//   L = healthy but field < 150 mG (weak / shielded / sensor problem)
//   H = healthy but field > 1500 mG (interference)
//   K = healthy and field in normal range 150..1500 mG
static char compass_status_char(const Compass &cmp, uint8_t i) {
    if (!cmp.healthy(i)) return 'D';
    float mag = cmp.get_field(i).length();   // milligauss
    if (mag < 150.0f)  return 'L';
    if (mag > 1500.0f) return 'H';
    return 'K';
}

// ============================================================
// FAST LOOP (400 Hz): battery watchdog only
// ============================================================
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

// ============================================================
// 50 Hz HOOK: 1 Hz panel + 0.2 Hz rotating detail
// ============================================================
#ifdef USERHOOK_50HZLOOP
void Copter::userhook_50Hz() {
    static uint32_t last_report = 0;
    static uint32_t last_slow   = 0;
    static uint8_t  slow_idx    = 0;

    uint32_t now = AP_HAL::millis();
    if (now - last_report < REPORT_INTERVAL_MS) return;
    last_report = now;

    // ---------- 1 Hz fast panel ----------

    // 1) Attitude + EKF health
    gcs().send_text(MAV_SEVERITY_INFO, "A:R=%.2f P=%.2f Y=%.2f EKF=%d",
        (double)ahrs.roll, (double)ahrs.pitch, (double)ahrs.yaw,
        (int)ahrs.healthy());

    // 2) Rangefinder (TF-Luna)
    if (rangefinder.num_sensors() > 0) {
        AP_RangeFinder_Backend *rng = rangefinder.get_backend(0);
        if (rng != nullptr) {
            gcs().send_text(MAV_SEVERITY_INFO, "RNG:%.2fm %s",
                (double)rng->distance_cm() / 100.0,
                rng_status_str(rng->status()));
        } else {
            gcs().send_text(MAV_SEVERITY_INFO, "RNG: no backend");
        }
    } else {
        gcs().send_text(MAV_SEVERITY_INFO, "RNG: not configured");
    }

    // 3) RC channels 6/7 and the actual AUX1/AUX2 outputs
    //    rc_index: ch6 = 5, ch7 = 6 (0-based)
    //    k_rcin6/k_rcin7 = function IDs for the pass-through mapping
    uint16_t rc6  = hal.rcin->read(5);
    uint16_t rc7  = hal.rcin->read(6);
    // 3.6 API: get_output_pwm(function, &value) returns a bool.
    uint16_t aux1 = 0, aux2 = 0;
    (void)SRV_Channels::get_output_pwm(SRV_Channel::k_rcin7, aux1);
    (void)SRV_Channels::get_output_pwm(SRV_Channel::k_rcin6, aux2);
    gcs().send_text(MAV_SEVERITY_INFO, "GMB:RC6=%u RC7=%u A1=%u A2=%u",
        (unsigned)rc6, (unsigned)rc7, (unsigned)aux1, (unsigned)aux2);

    // 4) Motors
    // get_throttle_out() does not exist in 3.6.12 (errata c14), so the
    // throttle is omitted rather than faked from a different quantity.
    gcs().send_text(MAV_SEVERITY_INFO, "M:arm=%d spool=%d",
        (int)motors->armed(),
        (int)motors->get_desired_spool_state());

    // 5) Battery
    gcs().send_text(MAV_SEVERITY_INFO, "B:%.2fV %.2fA %d%%",
        (double)battery.voltage(),
        (double)battery.current_amps(),
        (int)battery.capacity_remaining_pct());

    // 6) Compass summary: per-instance health + field of first healthy
    uint8_t nc = compass.get_count();
    char hs[8] = {0};
    for (uint8_t i = 0; i < nc && i < 7; i++) hs[i] = compass_status_char(compass, i);
    float best_mag = 0.0f;
    uint32_t best_age_ms = 0;
    for (uint8_t i = 0; i < nc; i++) {
        if (compass.healthy(i)) {
            best_mag = compass.get_field(i).length();
            best_age_ms = (AP_HAL::micros() - compass.last_update_usec(i)) / 1000;
            break;
        }
    }
    gcs().send_text(MAV_SEVERITY_INFO, "CMP:n=%u [%s] mG=%.0f age=%u",
        (unsigned)nc, hs, (double)best_mag, (unsigned)best_age_ms);

    // ---------- 0.2 Hz rotating detail ----------
    if (now - last_slow < SLOW_REPORT_INTERVAL_MS) return;
    last_slow = now;

    switch (slow_idx++ % 3) {
        case 0: {   // GPS detail
            const Location &loc = gps.location();
            gcs().send_text(MAV_SEVERITY_INFO, "G:%s sats=%d",
                gps_status_str(gps.status()), (int)gps.num_sats());
            gcs().send_text(MAV_SEVERITY_INFO, "Gp:%.7f,%.7f",
                (double)(loc.lat * 1e-7), (double)(loc.lng * 1e-7));
            break;
        }
        case 1: {   // Per-compass detail
            for (uint8_t i = 0; i < nc && i < 3; i++) {
                float mag = compass.healthy(i)
                            ? compass.get_field(i).length() : 0.0f;
                uint32_t age = compass.healthy(i)
                            ? (AP_HAL::micros() - compass.last_update_usec(i)) / 1000
                            : 0;
                gcs().send_text(MAV_SEVERITY_INFO, "CMP%u: h=%d mG=%.0f age=%u",
                    (unsigned)i, (int)compass.healthy(i),
                    (double)mag, (unsigned)age);
            }
            break;
        }
        case 2: {   // Mode + loop rate
            gcs().send_text(MAV_SEVERITY_INFO, "Mode:%d %s loop=%uHz",
                (int)control_mode,
                flightmode->name4(),
                (unsigned)scheduler.get_loop_rate_hz());
            break;
        }
    }
}
#endif

// ---------- Other hooks kept empty ----------
#ifdef USERHOOK_MEDIUMLOOP
void Copter::userhook_MediumLoop() {}
#endif
#ifdef USERHOOK_SLOWLOOP
void Copter::userhook_SlowLoop() {}
#endif
#ifdef USERHOOK_SUPERSLOWLOOP
void Copter::userhook_SuperSlowLoop() {}
#endif
