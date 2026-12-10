#include <algorithm>
#include <cmath>
#include <cstdio>

#include "FreeRTOS.h"
#include "hardware/clocks.h"
#include "hardware/uart.h"
#include "mavlink_uart.h"
#include "mrac_math.h"
#include "actuation_guard.h"
#include "pico/multicore.h"
#include "pico/stdio_usb.h"
#include "pico/stdlib.h"
#include "task.h"

/* MRAC loop rate. Must match the Pixhawk reference hook:
 *
 *   ArduCopter/UserCode.cpp: userhook_FastLoop() -> update(..., 0.0025f)
 *
 * 400 Hz => dt = 2.5 ms, identical to the reference. The algorithm is
 * bit-identical to UserCode.cpp (test/test_mrac_parity.cpp), but only when
 * it is fed the same dt. Running at 500 Hz (dt=2 ms) would make every
 * log-validation comparison differ by an artefact of the rate, not by any
 * defect in the controller.
 */
#define MRAC_LOOP_HZ 400
#define MRAC_DT (1.0f / (float)MRAC_LOOP_HZ)
#define MRAC_PERIOD_MS (1000 / MRAC_LOOP_HZ)

/* Whole ticks per control period.
 *
 * 400 Hz needs 2500 us. At configTICK_RATE_HZ=1000 a tick is 1000 us, so the
 * exact period is 2.5 ticks - NOT an integer. Writing
 * (MRAC_PERIOD_MS / portTICK_PERIOD_MS) evaluates to 1000/400/1 = 2 and
 * silently gives 500 Hz: the loop ran at exactly 2x the intended rate, and
 * a hardcoded dt=0.0025 would then have integrated 25% too much error per
 * second. Confirmed on hardware before the fix (see the DT line on the
 * console: "mean=2000.5 us -> 499.9 Hz" against a nominal 2500 us).
 *
 * Fix: run the scheduler at 2 kHz so that 400 Hz is exactly 5 ticks.
 * configTICK_RATE_HZ is set to 2000 in FreeRTOSConfig.h and the divisor
 * below is derived, not hardcoded, with an assert that it divides evenly. */
#define MRAC_TICKS_PER_PERIOD (configTICK_RATE_HZ / MRAC_LOOP_HZ)
static_assert(configTICK_RATE_HZ % MRAC_LOOP_HZ == 0,
              "configTICK_RATE_HZ must be a whole multiple of MRAC_LOOP_HZ, "
              "otherwise vTaskDelayUntil cannot produce the exact period");

/* Safety: if ATTITUDE telemetry is older than this, treat as invalid
 * and drive cmd=0 / current=0 so the controller does not integrate
 * against stale data. */
#define MAV_STALE_MS 250u

/* Shadow mode: compute MRAC but do NOT actuate. Set to 0 only after the
 * Pico has been validated against Pixhawk logs (PDF roadmap step 7). */
#define MRAC_SHADOW_MODE 1

/* Transmit the guarded output to the autopilot.
 *
 * This is a SECOND switch, deliberately separate from MRAC_SHADOW_MODE.
 * Chapter 29 section 1 calls the signal path into the mixer "the point at
 * which every safety question becomes real", so enabling it is not a side
 * effect of another setting: both flags must be changed, and both defaults
 * are off.
 *
 * With it 0, mavlink_send_roll_rate() is never called and the guarded value
 * is published only. With it 1 and MRAC_SHADOW_MODE 0, the Pico sends a
 * bounded roll-rate increment that the autopilot's own attitude loop still
 * has to accept.
 *
 * Prerequisites before either flag is changed:
 *   - a transmitter that can address a control channel, so the autopilot has
 *     a real failsafe path underneath the Pico's
 *   - the four answers in code/flight_policy.h agreed
 *   - stage 3 of docs/BENCH.md performed: the guard driven through
 *     DISARMED / WARMING / ACTIVE / FAILSAFE with actuation still off */
#define MRAC_TRANSMIT_ENABLED 0

/* Stage 3 of docs/BENCH.md: exercise the guard on the aircraft without
 * letting it actuate.
 *
 * With this 1 the guard is armed (it walks DISARMED -> WARMING -> ACTIVE and
 * clamps u at the authority limit) and its state is published, but
 * MRAC_TRANSMIT_ENABLED stays 0 so nothing is sent. This is the only way to
 * watch the four safety questions behave on real link health: pull the UART
 * cable and FAILSAFE must appear within LINK_TIMEOUT_MS.
 *
 * This flag deliberately does NOT enable transmission. There is no
 * configuration in which MRAC_BENCH_GUARD alone moves an actuator. */
#ifndef MRAC_BENCH_GUARD
#define MRAC_BENCH_GUARD 0
#endif

/* --------------------------------------------------------------------------
 * Bench test-signal mode (MRAC_BENCH_TEST_CMD)
 *
 * Why this exists: MRAC's cmd_rate derives from RC7. With no transmitter
 * bound - or, as on this airframe, with RC7 sitting centred at 1500 - the
 * command is identically 0.0, so xm stays pinned at 0 and the reference
 * model and command-adaptation path are never exercised. Capturing a log
 * under those conditions validates only half the controller.
 *
 * With MRAC_BENCH_TEST_CMD=1 the roll-rate command is a deterministic
 * swept sinusoid instead of RC7:
 *
 *     cmd(t) = A * sin(2*pi*f(t)*t),  f sweeping from F0 to F1
 *
 * Deterministic means the same stimulus can be replayed through the
 * Pixhawk reference (UserCode.cpp) offline, so Pico and reference see
 * bit-identical inputs. That is the whole point - a hand-moved stick is
 * neither repeatable nor comparable.
 *
 * COMMANDS ONLY. The Pico remains in shadow mode; u is computed and
 * published, never actuated. Enabling this changes nothing about the
 * aircraft.
 *
 * Set to 0 (default) for flight configuration.
 * -------------------------------------------------------------------------- */
#ifndef MRAC_BENCH_TEST_CMD
#define MRAC_BENCH_TEST_CMD 0
#endif

/* Sweep parameters. Amplitudes chosen to stay well inside a normal roll
 * envelope (0.6 rad/s = ~34 deg/s) so a replay against real telemetry is
 * a like-for-like comparison rather than a saturation test. */
#define BENCH_CMD_AMP 0.6f  /* rad/s */
#define BENCH_SWEEP_F0 0.2f /* Hz, start frequency */
#define BENCH_SWEEP_F1 4.0f /* Hz, end frequency  */
#define BENCH_SWEEP_S 20.0f /* s, one full sweep   */

/* How often MRAC internals are published as NAMED_VALUE_FLOAT.
 *
 * Was 100 ms (10 Hz), which is 4 ms resolution per sample over the bench
 * sweep. That reasoning holds on a 115200 *cable*; it does not hold on the
 * 57600 air link. Measured 2026-12-10 over the SiK radio: seven
 * NAMED_VALUE_FLOAT at 10 Hz were 74 % of the whole telemetry stream, and the
 * RC channel stream fell to 0.5 Hz because of it -- the sticks were being
 * starved by diagnostics.
 *
 * 1000 ms (1 Hz) still records every transient the replay test needs, and
 * leaves the air link to the messages a flight depends on. Raise it back only
 * if the link can carry it. */
#define MRAC_PUBLISH_MS 1000u

MRAC roll_mrac;

/* Published by mrac_task, read by console_task (observability only).
 * Without these the console would print a healthy "alive" line even if the
 * MRAC loop never ran a single step - which is exactly what happened when a
 * stray infinite loop was introduced into mrac_task. */
static volatile uint32_t s_mrac_steps;
static volatile uint32_t s_mrac_stale;
static volatile uint32_t s_mrac_nan;
static volatile float s_mrac_last_u;
static volatile float s_mrac_last_theta_x;
static volatile float s_mrac_last_theta_r;
static volatile uint32_t s_mrac_period_ticks;
static volatile float s_mrac_last_xm;
static volatile float s_mrac_last_cmd;
static volatile float s_mrac_last_rate;
/* Guard observability (Stage 3): the state it is in, the authority it is
 * currently granting, and the value it would transmit. Published so the
 * behaviour can be watched on the console rather than inferred. */
static volatile uint8_t s_guard_state;
static volatile float   s_guard_authority;
static volatile float   s_guard_u;
static volatile uint32_t s_guard_failsafe_count;

/* Measured-dt bookkeeping. s_dt_us_total is a running sum of the actual dt
 * fed to compute(), so the console can report the effective rate the
 * controller is really integrating at (sum(dt) must equal elapsed time). */
static uint64_t s_last_step_us;
static volatile uint32_t s_dt_us_total;

/* Bench-mode sweep start time (hardware timer). Set on the first MRAC step
 * so the stimulus begins when the loop begins, not at boot. */
static uint64_t s_bench_t0_us;

/* Publish cadence for NAMED_VALUE_FLOAT. */
static TickType_t s_last_publish_tick;

/* --------------------------------------------------------------------------
 * MAVLink RX task: poll the UART as often as possible so we never drop
 * ATTITUDE frames. Emits HEARTBEAT (for `ping 250`) and a STATUSTEXT
 * diagnostic carrying raw RX byte counts every second.
 * -------------------------------------------------------------------------- */
void mavlink_task(void *pvParameters) {
  (void)pvParameters;
  mavlink_uart_init();
  mavlink_send_heartbeat();
  mavlink_send_status("Pico2W MAVLink online");

  /* Ask for the ATTITUDE stream. SERIAL4 on this airframe carries SR0..SR3
   * stream-rate parameters and no SR4, so without this the port sends
   * heartbeats and little else: measured on the aircraft, the loop found
   * fresh input on only ~5% of iterations. ATTITUDE is needed at the rate
   * the control loop consumes it, not the default trickle.
   *
   * 50 Hz is what this loop can use (the estimator runs faster than we read
   * it) and what a 115200 link carries comfortably alongside heartbeats.
   * MAV_DATA_STREAM_EXTRA1 = 10 carries ATTITUDE. */
  mavlink_request_stream(10u, 50u);

  TickType_t last_status = xTaskGetTickCount();
  while (true) {
    (void)mavlink_uart_poll();

    if ((xTaskGetTickCount() - last_status) >= pdMS_TO_TICKS(1000)) {
      last_status = xTaskGetTickCount();
      mavlink_stats_t st;
      mavlink_get_stats(&st);
      /* rx is a cumulative byte counter. Watching its delta between
       * samples tells you whether the wire is alive at all:
       *   rx frozen        => nothing arriving (wrong pin / no wire)
       *   rx rises, crc up => bytes arriving but framing/baud wrong
       *   rx rises, ok up  => link healthy                                   */
      char msg[50];
      snprintf(msg, sizeof(msg), "rx=%lu ok=%lu crc=%lu",
               (unsigned long)st.rx_bytes, (unsigned long)st.frames_ok,
               (unsigned long)st.crc_fail);
      mavlink_send_heartbeat();
      mavlink_send_status(msg);
    }

    /* Poll as fast as the tick allows: 1 ms at a 2 kHz tick (2 ticks).
     * RX FIFO is 32 B at 115200 bps, so this is comfortably enough for
     * ATTITUDE @ 50 Hz. Keep the delay non-zero so lower-priority tasks
     * (the 1 Hz console) still get to run. */
    vTaskDelay(std::max<TickType_t>(1, pdMS_TO_TICKS(1)));
  }
}

/* --------------------------------------------------------------------------
 * MRAC control task, reading the latest parsed telemetry.
 * Rate is set by MRAC_LOOP_HZ above (400 Hz to match UserCode.cpp).
 * -------------------------------------------------------------------------- */
void mrac_task(void *pvParameters) {
  (void)pvParameters;
  TickType_t last_wake_time = xTaskGetTickCount();
  /* Exact period in whole ticks (5 at 2 kHz). See MRAC_TICKS_PER_PERIOD. */
  const TickType_t period_ticks = MRAC_TICKS_PER_PERIOD;
  s_mrac_period_ticks = (uint32_t)period_ticks;

  mavlink_attitude_t att;
  mavlink_cmd_t cmd;
  mavlink_get_attitude(&att);
  mavlink_get_cmd(&cmd);

  while (true) {
    mavlink_get_attitude(&att);
    mavlink_get_cmd(&cmd);

    const uint32_t now = to_ms_since_boot(get_absolute_time());
    const bool att_fresh = att.valid && (now - att.last_ms) <= MAV_STALE_MS;
    const bool cmd_fresh = cmd.valid && (now - cmd.last_ms) <= MAV_STALE_MS;

    const float current_rate = att_fresh ? att.roll_rate : 0.0f;
#if MRAC_BENCH_TEST_CMD
    /* Deterministic swept sinusoid. See MRAC_BENCH_TEST_CMD above.
     * Time base is the hardware timer so the stimulus is independent of
     * scheduler jitter; the replay tool reproduces the same formula. */
    const uint64_t t_us = time_us_64();
    const float t_s = (float)(t_us - s_bench_t0_us) * 1e-6f;
    /* Linear frequency sweep: phase is the integral of frequency, which is
     * f0*t + (f1-f0)/(2*T) * t^2. Using f(t)*t directly would produce the
     * wrong phase trajectory. */
    const float T = BENCH_SWEEP_S;
    const float tt = fmodf(t_s, T);
    const float phase =
        2.0f * 3.14159265f *
        (BENCH_SWEEP_F0 * tt +
         (BENCH_SWEEP_F1 - BENCH_SWEEP_F0) * tt * tt / (2.0f * T));
    const float cmd_rate = BENCH_CMD_AMP * sinf(phase);
    (void)cmd_fresh;
#else
    const float cmd_rate = cmd_fresh ? cmd.cmd_roll_rate : 0.0f;
#endif

    /* dt is MEASURED, not assumed.
     *
     * The whole point of 400 Hz is to match UserCode.cpp's dt=0.0025
     * exactly, so that replaying a log through the Pico and through the
     * reference gives the same gains. MRAC_TICKS_PER_PERIOD guarantees the
     * scheduler period is right, but the KMIP/MIT update is first-order in
     * dt, so residual jitter would still accumulate as a bias over a long
     * run. Measuring dt makes each step's integration correct whatever the
     * scheduler does.
     *
     * (This is not theoretical: before the tick rate was raised the loop
     * was fed a hardcoded 0.0025 while actually running at 2.00 ms - a 25%
     * error the compile-time constant could never reveal.)
     *
     * The step RATE is still reported separately on the console so any
     * discrepancy stays visible rather than being papered over. */
    const uint64_t step_us = time_us_64();
    float dt = MRAC_DT;
    if (s_last_step_us != 0u) {
      const float measured = (float)(step_us - s_last_step_us) * 1e-6f;
      /* Clamp: a first iteration or a scheduler hiccup must not inject a
       * huge dt, and a stalled loop must not integrate a long gap. */
      if (measured >= 0.5f * MRAC_DT && measured <= 1.5f * MRAC_DT) {
        dt = measured;
      }
    } else {
      s_bench_t0_us = step_us; /* bench stimulus starts on first step */
    }
    s_last_step_us = step_us;

    const float u = roll_mrac.compute(cmd_rate, current_rate, dt);

    /* The guard decides whether any of `u` leaves the board. It is pure and
     * unit-tested in code/test_actuation_guard.cpp; here it is given the
     * link health the loop already tracks. While MRAC_SHADOW_MODE is 1 the
     * guarded value is computed and published but never transmitted, so the
     * numbers in the log show exactly what would have been sent. */
    static actuation::Guard guard;
    actuation::Inputs gin{};
    gin.now_ms      = (uint32_t)(step_us / 1000u);
    gin.last_rx_ms  = gin.now_ms - (att_fresh ? 0u : (uint32_t)MAV_STALE_MS + 1u);
    gin.requested_u = u;
    gin.dt_s        = dt;
    /* Armed for the guard when either the real transmit path is enabled or
     * the Stage 3 bench flag is set. The two are separate: this only decides
     * whether the guard is allowed to grant authority, not whether the value
     * is transmitted. */
    gin.armed       = (!MRAC_SHADOW_MODE && (MRAC_TRANSMIT_ENABLED)) ||
                      (MRAC_BENCH_GUARD != 0);
    const actuation::Output gated = guard.step(gin);
    s_guard_state      = (uint8_t)gated.state;
    s_guard_authority  = gated.authority;
    s_guard_u          = gated.u;
    if (gated.failsafe_active) {
      s_guard_failsafe_count++;
    }

#if MRAC_SHADOW_MODE
    /* compute-only: the guarded value is published, never sent */
#elif MRAC_TRANSMIT_ENABLED
    /* The guard has already clamped u to the authority limit and returns
     * exactly 0 in FAILSAFE, so this cannot exceed what flight_policy.h
     * permits nor outlive a lost link by more than LINK_TIMEOUT_MS. */
    if (gated.state == actuation::State::ACTIVE) {
      mavlink_send_roll_rate(gated.u, gin.now_ms, 1u, 1u);
    }
#else
    /* transmit disabled: computed and published only */
#endif

    /* Publish counters for console_task. Kept as plain writes of atomic
     * 32-bit values (single writer here, single reader there). */
    s_mrac_steps++;
    s_dt_us_total += (uint32_t)(dt * 1e6f);
    if (!att_fresh && !cmd_fresh) {
      s_mrac_stale++;
    }
    if (!(u == u)) { /* NaN guard: a NaN u means the gains went bad */
      s_mrac_nan++;
    }
    s_mrac_last_u = u;
    s_mrac_last_theta_x = roll_mrac.theta_x();
    s_mrac_last_theta_r = roll_mrac.theta_r();
    s_mrac_last_xm = roll_mrac.reference_state();
    s_mrac_last_cmd = cmd_rate;
    s_mrac_last_rate = current_rate;

    /* Publish MRAC internals at MRAC_PUBLISH_MS for offline comparison
     * against a Pixhawk log replay. Six NAMED_VALUE_FLOAT messages per
     * sample keeps them independent but still greppable by name. */
    const TickType_t now_tick = xTaskGetTickCount();
    if ((now_tick - s_last_publish_tick) >= pdMS_TO_TICKS(MRAC_PUBLISH_MS)) {
      s_last_publish_tick = now_tick;
      mavlink_send_named_float("mrac_cm", cmd_rate);
      mavlink_send_named_float("mrac_cr", current_rate);
      mavlink_send_named_float("mrac_xm", roll_mrac.reference_state());
      mavlink_send_named_float("mrac_tx", roll_mrac.theta_x());
      mavlink_send_named_float("mrac_tr", roll_mrac.theta_r());
      mavlink_send_named_float("mrac_u", u);
#if MRAC_BENCH_TEST_CMD
      mavlink_send_named_float("mrac_bt", 1.0f);
#endif
    }

    vTaskDelayUntil(&last_wake_time, period_ticks);
  }
}

/* --------------------------------------------------------------------------
 * Console heartbeat @ 1 Hz.
 *
 * Why this exists: USB CDC output is DISCARDED while the host has not
 * asserted DTR (stdio_usb_out_chars() checks stdio_usb_connected() and
 * silently drops the bytes otherwise). A banner printed once at boot is
 * therefore usually lost - you connect after it has already gone out, and
 * the port then looks dead forever even though the firmware is healthy.
 *
 * Printing something every second guarantees that whatever you see depends
 * only on when you connect, not on when the Pico booted. Verified: a single
 * print 5 s after boot arrives fine; a banner at t=1.5 s never does.
 * -------------------------------------------------------------------------- */
void console_task(void *pvParameters) {
  (void)pvParameters;
  uint32_t prev_steps = 0;
  uint64_t prev_us = time_us_64();
#if MRAC_BENCH_GUARD
  stdio_set_translate_crlf(&stdio_usb, false);
  printf("GUARD bench: press 's' to stop the ATTITUDE stream (link-loss test), "
         "'r' to resume\n");
#endif
  while (true) {
#if MRAC_BENCH_GUARD
    /* Stage 3 link-loss test. Stopping the ATTITUDE stream produces exactly
     * the fault the guard claims to handle -- a link that is electrically
     * alive but delivers nothing -- while the Pico stays powered and readable.
     * Pulling a wire instead removes the observer along with the fault, which
     * is why this command exists. */
    {
      const int ch = getchar_timeout_us(0);
      if (ch == 's') {
        mavlink_stop_stream(10u);          /* MAV_DATA_STREAM_EXTRA1 */
        printf("GUARD bench: ATTITUDE stream stopped -- watch for FAILSAFE\n");
      } else if (ch == 'r') {
        mavlink_request_stream(10u, 50u);
        printf("GUARD bench: ATTITUDE stream resumed\n");
      }
    }
#endif
    const uint32_t steps = s_mrac_steps;
    const uint64_t us = time_us_64();
    /* Measured against the hardware timer, not the tick counter: the tick
     * counter is itself suspect while we are verifying the tick rate. */
    const float step_hz =
        (float)(steps - prev_steps) * 1e6f / (float)(us - prev_us);
    prev_steps = steps;
    prev_us = us;

    mavlink_stats_t st;
    mavlink_get_stats(&st);
    printf("PICO alive: rx=%lu ok=%lu crc=%lu  (shadow=%d, %dHz, clk=%luMHz, "
           "bench=%d)\n",
           (unsigned long)st.rx_bytes, (unsigned long)st.frames_ok,
           (unsigned long)st.crc_fail, MRAC_SHADOW_MODE, MRAC_LOOP_HZ,
           (unsigned long)(clock_get_hz(clk_sys) / 1000000UL),
           MRAC_BENCH_TEST_CMD);
    /* Ground truth for the tick: ticks elapsed per second of hardware time.
     * Should be 1000 at configTICK_RATE_HZ=1000. */
    {
      static TickType_t prev_tick;
      static uint64_t prev_tick_us = 0;
      const TickType_t tk = xTaskGetTickCount();
      const uint64_t now_us = time_us_64();
      if (prev_tick_us) {
        printf("TICK: %lu Hz (configTICK_RATE_HZ=%lu, period_ticks=%lu)\n",
               (unsigned long)(((uint64_t)(tk - prev_tick) * 1000000ULL) /
                               (now_us - prev_tick_us)),
               (unsigned long)configTICK_RATE_HZ,
               (unsigned long)pdMS_TO_TICKS(MRAC_PERIOD_MS));
      }
      prev_tick = tk;
      prev_tick_us = now_us;
    }
    /* step_hz must read ~= MRAC_LOOP_HZ. If it reads 0 the control loop is
     * not running at all, regardless of what the line above says. If it
     * reads some other number, the FreeRTOS tick is not the rate that
     * configTICK_RATE_HZ claims - check configCPU_CLOCK_HZ against the
     * clock the SDK actually configured. */
    printf("MRAC: %lu steps (%.0f Hz, ticks=%lu)  theta_x=%+.4f theta_r=%+.4f  "
           "u=%+.4f  stale=%lu nan=%lu\n",
           (unsigned long)steps, (double)step_hz,
           (unsigned long)s_mrac_period_ticks, (double)s_mrac_last_theta_x,
           (double)s_mrac_last_theta_r, (double)s_mrac_last_u,
           (unsigned long)s_mrac_stale, (unsigned long)s_mrac_nan);
    printf("IO: cmd=%+.4f rate=%+.4f xm=%+.4f rad/s\n", (double)s_mrac_last_cmd,
           (double)s_mrac_last_rate, (double)s_mrac_last_xm);
    /* Stage 3 observability: guard state, authority in force, the value that
     * would be transmitted, and how many steps have been in FAILSAFE. */
    printf("GUARD: state=%s auth=%+.4f u=%+.4f failsafe_steps=%lu\n",
           actuation::state_name((actuation::State)s_guard_state),
           (double)s_guard_authority, (double)s_guard_u,
           (unsigned long)s_guard_failsafe_count);
    /* Effective integration rate: steps/elapsed must equal 1/mean(dt).
     * If these two lines disagree, the dt fed to compute() is not the dt
     * the loop is actually running at. */
    {
      static uint32_t prev_dt_us;
      static uint32_t prev_n;
      if (prev_n) {
        const uint32_t n = steps - prev_n;
        const double mean_dt =
            n ? (double)(s_dt_us_total - prev_dt_us) / (double)n : 0.0;
        printf("DT: mean=%.1f us -> %.1f Hz   (nominal %.1f us / %d Hz)\n",
               mean_dt, mean_dt > 0 ? 1e6 / mean_dt : 0.0,
               (double)(MRAC_DT * 1e6f), MRAC_LOOP_HZ);
        /* How many ticks the loop actually consumes per step, and how long
         * a tick really lasts. This is what caught the 400 Hz -> 500 Hz
         * bug: period_ticks was 2 at a 1 kHz tick, i.e. 2.00 ms, when the
         * intended period was 2.50 ms. Watching "ticks/step" and "us/tick"
         * together makes that impossible to miss. */
        {
          static TickType_t pt;
          if (pt) {
            const TickType_t dtk = xTaskGetTickCount() - pt;
            const double per_step = n ? (double)dtk / (double)n : 0.0;
            printf("STEP: %.3f ticks/step, %.1f us/tick\n", per_step,
                   per_step > 0 ? mean_dt / per_step : 0.0);
          }
          pt = xTaskGetTickCount();
        }
      }
      prev_dt_us = s_dt_us_total;
      prev_n = steps;
    }
    vTaskDelay(pdMS_TO_TICKS(1000));
  }
}

int main(void) {
  /* USB CDC only. The UART stdio backend is deliberately left off in
   * CMakeLists.txt: UART0 (GPIO0/GPIO1) is unused here and the MAVLink link
   * is on UART1 (GPIO4/GPIO5), so there is nothing for it to drive. */
  stdio_init_all();

  /* Short settle time for USB enumeration. Nothing printed here is relied on
   * for diagnosis - see console_task(). */
  sleep_ms(300);
  printf("BOOT: pico2w mrac (console heartbeat follows)\n");
  /* Report the real system clock: configCPU_CLOCK_HZ in FreeRTOSConfig.h
   * is a hand-written constant, and if it disagrees with this the FreeRTOS
   * tick means something other than 1 ms. That silently changes every
   * vTaskDelay period, including the MRAC loop rate. */
  printf("BOOT: sys_clk=%lu Hz  (configCPU_CLOCK_HZ=%lu Hz)\n",
         (unsigned long)clock_get_hz(clk_sys),
         (unsigned long)configCPU_CLOCK_HZ);

  /* Priority 3: MAVLink RX (time-critical, must not drop bytes) */
  if (xTaskCreate(mavlink_task, "MAVLINK", 4096, NULL, 3, NULL) != pdPASS) {
    printf("BOOT: FAILED to create MAVLINK task\n");
  }
  /* Priority 2: MRAC control loop */
  if (xTaskCreate(mrac_task, "MRAC", 4096, NULL, 2, NULL) != pdPASS) {
    printf("BOOT: FAILED to create MRAC task\n");
  }
  /* Priority 1: console heartbeat (must never preempt the control loop) */
  (void)xTaskCreate(console_task, "CONSOLE", 2048, NULL, 1, NULL);

  printf("BOOT: starting scheduler\n");
  vTaskStartScheduler();

  /* Only reached if the scheduler failed to start or returned. */
  printf("BOOT: SCHEDULER RETURNED - FAILED\n");
  for (;;) {
  }
}

/* --------------------------------------------------------------------------
 * FreeRTOS hooks required by FreeRTOSConfig.h
 * (configCHECK_FOR_STACK_OVERFLOW = 2)
 * -------------------------------------------------------------------------- */
extern "C" void vApplicationStackOverflowHook(TaskHandle_t /*xTask*/,
                                              char *pcTaskName) {
  stdio_puts("STACK OVERFLOW in task: ");
  stdio_puts(pcTaskName ? pcTaskName : "?");
  stdio_puts("\n");
  taskDISABLE_INTERRUPTS();
  for (;;) {
  }
}
