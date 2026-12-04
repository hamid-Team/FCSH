#include "mavlink_uart.h"

#include <string.h>

#include "FreeRTOS.h"
#include "hardware/uart.h"
#include "pico/stdlib.h"

/* --------------------------------------------------------------------------
 * Link configuration: Pixhawk SERIAL4, MAVLink2 @ 115200.
 *
 * Pico GP4 (TX, physical pin 6) -> Pixhawk SERIAL4 RX (pin 3)
 * Pico GP5 (RX, physical pin 7) <- Pixhawk SERIAL4 TX (pin 2)
 * Pico GND                     -- Pixhawk GND (pin 6)
 * Do NOT connect the Pixhawk +5V pin (pin 1): both boards are USB powered.
 * -------------------------------------------------------------------------- */
#define MAV_UART uart1
#define MAV_TX_PIN 4
#define MAV_RX_PIN 5
#define MAV_BAUD 115200

/* Message IDs (MAVLink common.xml) */
#define MAV_MSGID_HEARTBEAT 0u
#define MAV_MSGID_REQUEST_DATA_STREAM 66u
#define MAV_MSGID_ATTITUDE 30u
#define MAV_MSGID_RC_CHANNELS 65u
#define MAV_MSGID_SET_ATTITUDE_TARGET 82u
#define MAV_MSGID_NAMED_VALUE_FLOAT 251u
#define MAV_MSGID_STATUSTEXT 253u

/* CRC_EXTRA bytes for the frames we parse/send (common.xml v2.0) */
#define CRC_EXTRA_HEARTBEAT 50u
#define CRC_EXTRA_REQUEST_DATA_STREAM 148u
#define MAV_MSGID_SET_ATTITUDE_TARGET_OUT 82u
#define CRC_EXTRA_SET_ATTITUDE_TARGET 49u
#define CRC_EXTRA_ATTITUDE 39u
#define CRC_EXTRA_RC_CHANNELS 118u
#define CRC_EXTRA_SET_ATTITUDE_TARGET 49u
#define CRC_EXTRA_NAMED_VALUE_FLOAT 170u
#define CRC_EXTRA_STATUSTEXT 83u

#define MAV_V2_MAGIC 0xFD
#define MAV_V1_MAGIC 0xFE
#define MAV_V2_HDR_LEN                                                         \
  10u /* magic + len + incompat + compat + seq + sys + comp + msgid(3) */
#define MAV_CRC_LEN 2u
#define MAV_RX_BUF 300u

/* --------------------------------------------------------------------------
 * State
 * -------------------------------------------------------------------------- */
static mavlink_attitude_t s_att;
static mavlink_cmd_t s_cmd;
static mavlink_stats_t s_stats;

static const uint8_t s_sysid = MAV_PICO_SYSID;
static const uint8_t s_compid = MAV_PICO_COMPID;

static uint8_t s_rx[MAV_RX_BUF];
static uint16_t s_rx_len;

/* --------------------------------------------------------------------------
 * CRC-16/MCRF4XX (X.25), seed 0xFFFF
 * -------------------------------------------------------------------------- */
static uint16_t crc16_calc(uint8_t b, uint16_t crc) {
  uint8_t tmp = (uint8_t)(b ^ (uint8_t)(crc & 0xFFu));
  tmp = (uint8_t)(tmp ^ (tmp << 4));
  return (uint16_t)((crc >> 8) ^ ((uint16_t)tmp << 8) ^ ((uint16_t)tmp << 3) ^
                    (tmp >> 4));
}

/* Read little-endian helpers (MAVLink payloads are little-endian) */
static inline float rd_f32(const uint8_t *p) {
  float v;
  memcpy(&v, p, sizeof(v));
  return v;
}

static inline uint16_t rd_u16(const uint8_t *p) {
  return (uint16_t)(p[0] | ((uint16_t)p[1] << 8));
}

/* --------------------------------------------------------------------------
 * Initialisation
 * -------------------------------------------------------------------------- */
void mavlink_uart_init(void) {
  uart_init(MAV_UART, MAV_BAUD);
  gpio_set_function(MAV_TX_PIN, GPIO_FUNC_UART);
  gpio_set_function(MAV_RX_PIN, GPIO_FUNC_UART);
  /* Flush anything stale */
  while (uart_is_readable(MAV_UART)) {
    (void)uart_getc(MAV_UART);
  }
  s_rx_len = 0;
}

/* Defined further down; declared here so the request can be sent from init
 * before the frame builder's own definition. */
static void mav_send(uint32_t msgid, uint8_t crc_extra, const uint8_t *payload,
                     uint8_t len);

static void request_stream_impl(uint8_t stream_id, uint16_t rate_hz,
                                uint8_t start_stop);

void mavlink_request_stream(uint8_t stream_id, uint16_t rate_hz) {
  request_stream_impl(stream_id, rate_hz, 1u);
}

void mavlink_stop_stream(uint8_t stream_id) {
  request_stream_impl(stream_id, 0u, 0u);
}

static void request_stream_impl(uint8_t stream_id, uint16_t rate_hz,
                                uint8_t start_stop) {
  /* REQUEST_DATA_STREAM (66), wire order <HBBBB:
   *   req_message_rate u16 @0, target_system u8 @2, target_component u8 @3,
   *   req_stream_id u8 @4, start_stop u8 @5
   *
   * Checked against pymavlink's own encoder, which produces
   * 32 00 00 00 0a 01 for (50 Hz, broadcast, stream 10, start). The u16 is
   * little-endian and comes first: MAVLink orders fields by descending size,
   * and it is the only multi-byte field in this message.
   *
   * target_system is 0 (broadcast): this node does not track which sysid the
   * autopilot is using, and every MAVLink peer on the link is the one we want
   * to talk to. */
  uint8_t payload[6];
  payload[0] = (uint8_t)(rate_hz & 0xFFu);
  payload[1] = (uint8_t)(rate_hz >> 8);
  payload[2] = 0u;          /* target_system: broadcast */
  payload[3] = 0u;          /* target_component: broadcast */
  payload[4] = stream_id;
  payload[5] = start_stop;  /* 1 = start, 0 = stop */
  mav_send(MAV_MSGID_REQUEST_DATA_STREAM, CRC_EXTRA_REQUEST_DATA_STREAM,
           payload, sizeof(payload));
}

void mavlink_send_roll_rate(float roll_rate_rad_s, uint32_t time_boot_ms,
                            uint8_t target_system, uint8_t target_component) {
  /* SET_ATTITUDE_TARGET (82), payload 39 bytes, wire order:
   *   time_boot_ms u32 @0
   *   q[4]         f32 @4,8,12,16      (identity; ignored by type_mask)
   *   body_roll_rate  f32 @20
   *   body_pitch_rate f32 @24          (ignored)
   *   body_yaw_rate   f32 @28          (ignored)
   *   thrust          f32 @32          (ignored -- never commanded)
   *   target_system   u8  @36
   *   target_component u8 @37
   *   type_mask       u8  @38
   *
   * Checked byte for byte against pymavlink in
   * tests/test_mavlink_attitude_target.py.
   *
   * type_mask = 254 (0b11111110): every field is ignored except bit 0, which
   * is body_roll_rate. The autopilot keeps its attitude loop. */
  uint8_t payload[39];
  memset(payload, 0, sizeof(payload));

  /* time_boot_ms, little-endian */
  payload[0] = (uint8_t)(time_boot_ms & 0xFFu);
  payload[1] = (uint8_t)((time_boot_ms >> 8) & 0xFFu);
  payload[2] = (uint8_t)((time_boot_ms >> 16) & 0xFFu);
  payload[3] = (uint8_t)((time_boot_ms >> 24) & 0xFFu);

  /* identity quaternion w=1: 0x3F800000 little-endian at offset 4 */
  payload[4] = 0x00u; payload[5] = 0x00u; payload[6] = 0x80u; payload[7] = 0x3Fu;

  float roll = roll_rate_rad_s;
  memcpy(&payload[20], &roll, 4);   /* pitch, yaw, thrust left zero */

  payload[36] = target_system;
  payload[37] = target_component;
  payload[38] = 254u;

  mav_send(MAV_MSGID_SET_ATTITUDE_TARGET_OUT, CRC_EXTRA_SET_ATTITUDE_TARGET,
           payload, sizeof(payload));
}

/* --------------------------------------------------------------------------
 * Frame handlers. Offsets below are for the v2 payload (little-endian,
 * fields reordered by size as per MAVLink field ordering rules).
 * -------------------------------------------------------------------------- */

static void handle_attitude(const uint8_t *p, uint8_t len) {
  /* MAVLink2 trims trailing zero bytes, so a payload shorter than the full
   * 28-byte struct is legal. Only require the bytes we actually read:
   * roll @4..7 and rollspeed @16..19 (yawspeed @24..27 is optional). */
  if (len < 20u) {
    return;
  }
  /* ATTITUDE (30): time_boot_ms u32 @0, roll @4, pitch @8, yaw @12,
   *                rollspeed @16, pitchspeed @20, yawspeed @24 */
  s_att.roll_angle = rd_f32(p + 4);
  s_att.roll_rate = rd_f32(p + 16);
  s_att.yaw_rate = rd_f32(p + 24);
  s_att.last_ms = to_ms_since_boot(get_absolute_time());
  s_att.valid = true;
}

static void handle_rc_channels(const uint8_t *p, uint8_t len) {
  /* Trailing zeros may be trimmed by MAVLink2. Require through chan7 @16..17.
   */
  if (len < 18u) {
    return;
  }
  /* RC_CHANNELS (65):
   *   time_boot_ms u32 @0, chan1 u16 @4, chan2 @6, chan3 @8, chan4 @10,
   *   chan5 @12, chan6 @14, chan7 @16, chan8 @18, chancount u8 @40, rssi u8 @41
   * Map RC7 (index 6, offset 16) -> commanded roll rate in rad/s.
   * PWM 1000..2000 with 1500 centre -> +/-1 rad/s.
   */
  const uint16_t ch7 = rd_u16(p + 16);
  if (ch7 >= 800u && ch7 <= 2200u) {
    s_cmd.cmd_roll_rate = ((float)ch7 - 1500.0f) / 500.0f;
    s_cmd.last_ms = to_ms_since_boot(get_absolute_time());
    s_cmd.valid = true;
  }
}

static void handle_set_attitude_target(const uint8_t *p, uint8_t len) {
  if (len < 17u) {
    return;
  }
  /* SET_ATTITUDE_TARGET (82):
   *   time_boot_ms u32 @0, q[4] float @4..19, body_roll_rate f32 @20,
   *   body_pitch_rate f32 @24, body_yaw_rate f32 @28, type_mask u8 @32,
   *   thrust f32 @33
   * We only care about body_roll_rate @20 (present when type_mask bit 1/2
   * indicate a rate, but we accept it unconditionally as a command source).
   */
  if (len >= 24u) {
    const float rr = rd_f32(p + 20);
    /* Guard against garbage (NaN or absurd rates) */
    if (rr == rr && rr > -50.0f && rr < 50.0f) {
      s_cmd.cmd_roll_rate = rr;
      s_cmd.last_ms = to_ms_since_boot(get_absolute_time());
      s_cmd.valid = true;
    }
  }
}

/* --------------------------------------------------------------------------
 * Frame framing/validation
 * -------------------------------------------------------------------------- */
static uint32_t process_one_frame(void) {
  /* Find a magic byte at the head of the buffer. */
  uint16_t i = 0;
  while (i < s_rx_len && s_rx[i] != MAV_V2_MAGIC && s_rx[i] != MAV_V1_MAGIC) {
    i++;
  }
  if (i > 0) {
    /* Drop noise before the magic. */
    if (i >= s_rx_len) {
      s_rx_len = 0;
      return 0;
    }
    memmove(s_rx, &s_rx[i], (size_t)(s_rx_len - i));
    s_rx_len = (uint16_t)(s_rx_len - i);
  }

  if (s_rx_len < MAV_V2_HDR_LEN) {
    return 0; /* need more header bytes */
  }
  if (s_rx[0] != MAV_V2_MAGIC) {
    /* v1 not supported: skip one byte and retry next poll. */
    memmove(s_rx, &s_rx[1], (size_t)(s_rx_len - 1));
    s_rx_len--;
    return 1;
  }

  const uint8_t payload_len = s_rx[1];
  const uint8_t incompat = s_rx[2];
  const bool signed_frame = (incompat & 0x01u) != 0;
  const uint32_t msgid =
      (uint32_t)s_rx[7] | ((uint32_t)s_rx[8] << 8) | ((uint32_t)s_rx[9] << 16);

  const uint16_t total = (uint16_t)(MAV_V2_HDR_LEN + payload_len + MAV_CRC_LEN +
                                    (signed_frame ? 13u : 0u));
  if (s_rx_len < total) {
    return 0; /* need more bytes */
  }

  /* CRC over length, incompat, compat, seq, sysid, compid, msgid, payload */
  uint16_t crc = 0xFFFF;
  for (uint16_t k = 1; k < (uint16_t)(MAV_V2_HDR_LEN + payload_len); k++) {
    crc = crc16_calc(s_rx[k], crc);
  }

  uint8_t extra;
  switch (msgid) {
  case MAV_MSGID_ATTITUDE:
    extra = CRC_EXTRA_ATTITUDE;
    break;
  case MAV_MSGID_RC_CHANNELS:
    extra = CRC_EXTRA_RC_CHANNELS;
    break;
  case MAV_MSGID_SET_ATTITUDE_TARGET:
    extra = CRC_EXTRA_SET_ATTITUDE_TARGET;
    break;
  case MAV_MSGID_STATUSTEXT:
    extra = CRC_EXTRA_STATUSTEXT;
    break;
  default:
    /* Unknown id: we can't validate CRC without its CRC_EXTRA.
     * Skip the frame rather than parse garbage. */
    s_stats.unknown_msg++;
    memmove(s_rx, &s_rx[total], (size_t)(s_rx_len - total));
    s_rx_len = (uint16_t)(s_rx_len - total);
    return total;
  }
  crc = crc16_calc(extra, crc);

  const uint16_t want =
      (uint16_t)(s_rx[MAV_V2_HDR_LEN + payload_len] |
                 ((uint16_t)s_rx[MAV_V2_HDR_LEN + payload_len + 1] << 8));
  if (crc != want) {
    s_stats.crc_fail++;
    memmove(s_rx, &s_rx[1], (size_t)(s_rx_len - 1));
    s_rx_len--;
    return 1;
  }

  /* Valid: dispatch */
  const uint8_t *payload = &s_rx[MAV_V2_HDR_LEN];
  switch (msgid) {
  case MAV_MSGID_ATTITUDE:
    handle_attitude(payload, payload_len);
    break;
  case MAV_MSGID_RC_CHANNELS:
    handle_rc_channels(payload, payload_len);
    break;
  case MAV_MSGID_SET_ATTITUDE_TARGET:
    handle_set_attitude_target(payload, payload_len);
    break;
  default:
    break; /* STATUSTEXT etc., ignored on receive */
  }
  s_stats.frames_ok++;

  memmove(s_rx, &s_rx[total], (size_t)(s_rx_len - total));
  s_rx_len = (uint16_t)(s_rx_len - total);
  return total;
}

/* --------------------------------------------------------------------------
 * Public API
 * -------------------------------------------------------------------------- */
uint32_t mavlink_uart_poll(void) {
  uint32_t consumed = 0;

  /* Pull every available byte into the buffer (best-effort; cap per poll
   * so one long burst can't starve the MRAC task). */
  uint32_t budget = 64;
  while (budget-- > 0 && uart_is_readable(MAV_UART)) {
    const uint8_t b = (uint8_t)uart_getc(MAV_UART);
    s_stats.rx_bytes++;
    if (s_rx_len < MAV_RX_BUF) {
      s_rx[s_rx_len++] = b;
    } else {
      /* Buffer full: drop oldest frame to make room. */
      memmove(s_rx, &s_rx[1], MAV_RX_BUF - 1);
      s_rx[MAV_RX_BUF - 1] = b;
      s_stats.bad_len++;
    }
  }

  /* Parse as many complete frames as present. */
  int guard = 32;
  while (guard-- > 0) {
    const uint32_t n = process_one_frame();
    if (n == 0) {
      break;
    }
    consumed += n;
  }
  return consumed;
}

void mavlink_get_attitude(mavlink_attitude_t *out) {
  if (out) {
    *out = s_att;
  }
}

void mavlink_get_cmd(mavlink_cmd_t *out) {
  if (out) {
    *out = s_cmd;
  }
}

void mavlink_get_stats(mavlink_stats_t *out) {
  if (out) {
    *out = s_stats;
  }
}

/* --------------------------------------------------------------------------
 * Sending: generic MAVLink v2 frame builder
 * -------------------------------------------------------------------------- */
static uint16_t s_tx_seq;

static void mav_send(uint32_t msgid, uint8_t crc_extra, const uint8_t *payload,
                     uint8_t payload_len) {
  uint8_t frame[MAV_V2_HDR_LEN + 64u + MAV_CRC_LEN];
  if (payload_len > 64u) {
    payload_len = 64u;
  }

  frame[0] = MAV_V2_MAGIC;
  frame[1] = payload_len;
  frame[2] = 0; /* incompat flags */
  frame[3] = 0; /* compat flags */
  frame[4] = (uint8_t)s_tx_seq++;
  frame[5] = s_sysid;
  frame[6] = s_compid;
  frame[7] = (uint8_t)(msgid & 0xFFu);
  frame[8] = (uint8_t)((msgid >> 8) & 0xFFu);
  frame[9] = (uint8_t)((msgid >> 16) & 0xFFu);
  memcpy(&frame[10], payload, payload_len);

  uint16_t crc = 0xFFFF;
  for (size_t k = 1; k < (size_t)(MAV_V2_HDR_LEN + payload_len); k++) {
    crc = crc16_calc(frame[k], crc);
  }
  crc = crc16_calc(crc_extra, crc);
  frame[MAV_V2_HDR_LEN + payload_len] = (uint8_t)(crc & 0xFFu);
  frame[MAV_V2_HDR_LEN + payload_len + 1] = (uint8_t)(crc >> 8);

  const uint16_t frame_len =
      (uint16_t)(MAV_V2_HDR_LEN + payload_len + MAV_CRC_LEN);
  for (size_t k = 0; k < frame_len; k++) {
    uart_putc_raw(MAV_UART, (char)frame[k]);
  }
}

/* --------------------------------------------------------------------------
 * Sending: HEARTBEAT
 * -------------------------------------------------------------------------- */
void mavlink_send_heartbeat(void) {
  /* HEARTBEAT (0), wire order (largest field first):
   *   custom_mode u32 @0, type u8 @4, autopilot u8 @5, base_mode u8 @6,
   *   system_status u8 @7, mavlink_version u8 @8
   * type = MAV_TYPE_ONBOARD_CONTROLLER (18), autopilot =
   * MAV_AUTOPILOT_INVALID (8) so the GCS never treats this as an
   * armable vehicle. base_mode = 0, system_status = MAV_STATE_ACTIVE (4). */
  uint8_t payload[9];
  memset(payload, 0, sizeof(payload));
  payload[4] = 18u; /* MAV_TYPE_ONBOARD_CONTROLLER */
  payload[5] = 8u;  /* MAV_AUTOPILOT_INVALID        */
  payload[6] = 0u;  /* base_mode                    */
  payload[7] = 4u;  /* MAV_STATE_ACTIVE             */
  payload[8] = 3u;  /* mavlink_version (v2)         */
  mav_send(MAV_MSGID_HEARTBEAT, CRC_EXTRA_HEARTBEAT, payload, sizeof(payload));
}

/* --------------------------------------------------------------------------
 * Sending: STATUSTEXT
 * -------------------------------------------------------------------------- */
void mavlink_send_status(const char *text) {
  /* STATUSTEXT truncation: MAVLink2 zero-trims trailing NULs, so trim here
   * too instead of sending a fixed 51-byte payload. */
  size_t n = strlen(text);
  if (n > 50u) {
    n = 50u;
  }
  const uint8_t payload_len = (uint8_t)(1u + n);

  uint8_t payload[51];
  memset(payload, 0, sizeof(payload));
  /* STATUSTEXT: severity u8 @0, text char[50] @1 */
  payload[0] = 6; /* MAV_SEVERITY_INFO */
  memcpy(&payload[1], text, n);

  mav_send(MAV_MSGID_STATUSTEXT, CRC_EXTRA_STATUSTEXT, payload, payload_len);
}

/* --------------------------------------------------------------------------
 * Sending: NAMED_VALUE_FLOAT
 *
 * Used to publish MRAC internals so they can be matched against a Pixhawk
 * .BIN replay offline. One message carries one float, so a full sample needs
 * several messages - call this once per name per sample.
 *
 * NAMED_VALUE_FLOAT wire format (18 bytes, zero-trimmed by MAVLink2).
 * Field order is by decreasing size, per MAVLink v2:
 *   time_boot_ms u32 @0, value f32 @4, name char[10] @8
 *
 * Names are kept to 7 chars (1 for sign) so they survive a coarse GCS
 * display: "mrac_tx", "mrac_tr", "mrac_xm", "mrac_u", "mrac_cm", "mrac_cr".
 * -------------------------------------------------------------------------- */
void mavlink_send_named_float(const char *name, float value) {
  uint8_t payload[18];
  memset(payload, 0, sizeof(payload));
  const uint32_t t_ms = to_ms_since_boot(get_absolute_time());
  memcpy(&payload[0], &t_ms, 4);
  memcpy(&payload[4], &value, 4);
  /* name is a fixed 10-byte field, NUL padded. */
  size_t n = strlen(name);
  if (n > 10u) {
    n = 10u;
  }
  memcpy(&payload[8], name, n);
  mav_send(MAV_MSGID_NAMED_VALUE_FLOAT, CRC_EXTRA_NAMED_VALUE_FLOAT, payload,
           18u);
}
