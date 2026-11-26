#pragma once

// Placeholder header reconstructed from PDF references.
// The PDF shows UserCode.cpp using MRAC_Controller, but does not include
// the full UserCode.h contents.

class MRAC_Controller {
public:
    MRAC_Controller();
    float update(float cmd_rate, float current_rate, float dt);

private:
    float Am, Bm;
    float Theta_x, Theta_r;
    float Gamma_x, Gamma_r;
    float P;
    float xm;
    float max_theta;
};
