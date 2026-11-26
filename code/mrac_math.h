#pragma once

class MRAC {
public:
  MRAC();

  void reset();
  float compute(float cmd_rate, float current_rate, float dt);

  void set_gains(float gamma_x, float gamma_r);
  void set_reference(float Am, float Bm);
  void set_theta_limits(float max_theta);
  void set_sigma(float sigma);

  float theta_x() const { return theta_x_; }
  float theta_r() const { return theta_r_; }
  float reference_state() const { return xm_; }

private:
  float Am_, Bm_;
  float theta_x_, theta_r_;
  float gamma_x_, gamma_r_;
  float P_;
  float xm_;
  float max_theta_;
  float sigma_;
};
