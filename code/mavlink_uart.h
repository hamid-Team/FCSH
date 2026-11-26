#pragma once

/* MAVLink v2 link between the Pico 2 W and the Pixhawk.
 * Pixhawk side: SERIAL5 on the 6-pin SERIAL4/5 connector
 *   (pin 4 = TX5, pin 5 = RX5, pin 6 = GND, pin 1 = +5V unused).
 * Pico side: uart1, GP4 = TX, GP5 = RX.
 *
 * Two independent concerns:
 *   1. Receive: parse ATTITUDE (actual roll rate) from the autopilot.
 *   2. Send/Receive: parse RC_CHANNELS and SET_ATTITUDE_TARGET
 *      (commanded roll rate), and emit HEARTBEAT + STATUSTEXT so the
 *      ground station / MAVProxy sees the Pico as its own MAVLink node.
 *
 * Design notes
 *  - Fully interrupt-free; the reader is polled from a FreeRTOS task.
 *  - No dynamic allocation; all state is static.
 *  - The parser rejects v1 (0xFE) frames so a v2-only link is enforced,
 *    matching SERIAL5_PROTOCOL=2 (MAVLink2).
 */

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* SRC/system/component IDs for this node. Use a distinct sysid so the
 * Pico is visible as its own MAVLink node on the GCS (MAVProxy).
 *   1  = Pixhawk (autopilot)
 *   250 = this companion/controller node
 */
#define MAV_PICO_SYSID 250
#define MAV_PICO_COMPID 1

typedef struct {
  float roll_rate;  /* rad/s, from ATTITUDE.rollspeed          */
  float roll_angle; /* rad,   from ATTITUDE.roll               */
  float yaw_rate;   /* rad/s, from ATTITUDE.yawspeed           */
  bool valid;       /* true once at least one ATTITUDE arrived */
  uint32_t last_ms; /* HAL_GetTick() of last ATTITUDE          */
} mavlink_attitude_t;

typedef struct {
  float cmd_roll_rate; /* rad/s. Priority: SET_ATTITUDE_TARGET >
                          RC_CHANNELS(RC7 stick). 0 if none seen.     */
  bool valid;
  uint32_t last_ms;
} mavlink_cmd_t;

/* Initialise the UART (must be called from a task, before mav_rx_poll). */
void mavlink_uart_init(void);

/* Poll the UART for new bytes and consume any complete frames.
 * Returns the number of bytes consumed (0 if nothing pending).
 * Call this frequently (e.g. every 1-5 ms) from a task. */
uint32_t mavlink_uart_poll(void);

/* Snapshot the latest parsed values. Safe to call from another task;
 * fields are updated in-place and read without locking, which is
 * acceptable for single-writer / single-reader float snapshots. */
void mavlink_get_attitude(mavlink_attitude_t *out);
void mavlink_get_cmd(mavlink_cmd_t *out);

/* Emit a v2 STATUSTEXT so GCS/MAVProxy sees this node alive. */
void mavlink_send_status(const char *text);

/* Publish one MRAC internal as NAMED_VALUE_FLOAT (msgid 251).
 * One float per call; see the comment on the implementation for names. */
void mavlink_send_named_float(const char *name, float value);

/* Emit a v2 HEARTBEAT. Required for `ping <sysid>` and for any GCS to
 * register this node as a system. Call at 1 Hz. */
void mavlink_send_heartbeat(void);

/* Diagnostics. rx_bytes distinguishes "nothing arrives on the wire" from
 * "bytes arrive but frames fail to parse". */
typedef struct {
  uint32_t frames_ok;
  uint32_t crc_fail;
  uint32_t bad_len;
  uint32_t unknown_msg;
  uint32_t rx_bytes;
} mavlink_stats_t;
void mavlink_get_stats(mavlink_stats_t *out);

#ifdef __cplusplus
}
#endif
