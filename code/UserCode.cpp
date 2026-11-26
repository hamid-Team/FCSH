#include "Copter.h"
#include "UserCode.h"
#include <AP_RangeFinder/RangeFinder.h>

MRAC_Controller roll_mrac;

MRAC_Controller::MRAC_Controller() {
    Am = 166.6f; Bm = Am; Theta_x = 0.0f; Theta_r = 1.0f;
    Gamma_x = 10.0f; Gamma_r = 12.0f; P = 1.0f; xm = 0.0f; max_theta = 5.0f;
}

float MRAC_Controller::update(float cmd_rate, float current_rate, float dt) {
    float xm_dot = -Am * xm + Bm * cmd_rate;
    xm += xm_dot * dt;
    float e = current_rate - xm;
    float u = (Theta_x * current_rate) + (Theta_r * cmd_rate);
    Theta_x += (-Gamma_x * P * e * current_rate) * dt;
    Theta_r += (-Gamma_r * P * e * cmd_rate) * dt;
    Theta_x = constrain_float(Theta_x, -max_theta, max_theta);
    Theta_r = constrain_float(Theta_r, 0.0f, max_theta);
    return u;
}

#ifdef USERHOOK_FASTLOOP
void Copter::userhook_FastLoop() {
    float desired_roll_rate = (float)channel_roll->get_control_in() * 0.02f;
    Vector3f gyro = ins.get_gyro();
    float mrac_out = roll_mrac.update(desired_roll_rate, gyro.x, 0.0025f);
    // Output to telemetry
}
#endif
