# Pre-flight parameter audit — 2026-12-30

Read from the aircraft over the SiK link (`/dev/ttyUSB0` @57600). Every value
below is what the Pixhawk actually holds, not what a file says it should.

## Cleared

| Group | Parameter | Value | Why it is correct |
| --- | --- | --- | --- |
| Frame | `FRAME_CLASS` / `FRAME_TYPE` | 1 / 1 | X quad |
| Outputs | `SERVO1..4_FUNCTION` | 33, 36, 34, 35 | motors 1,4,2,3 — the X500 harness order |
| Attitude | `AHRS_ORIENTATION` | 0 | board level |
| Estimator | `AHRS_EKF_TYPE` / `EK2_ENABLE` | 2 / 1 | EKF2 running |
| IMU | `INS_USE` / `INS_USE2` | 1 / **1** | the IMU1 fix is in place |
| Compass | `COMPASS_USE` / `COMPASS_ORIENT` | 1 / 0 | internal compass, no rotation |
| Arming | `ARMING_CHECK` | 1 | every check on |
| Battery | `BATT_LOW_VOLT` → `BATT_FS_LOW_ACT` | 10.5 → 2 | RTL at 3.5 V/cell |
| Battery | `BATT_CRT_VOLT` → `BATT_FS_CRT_ACT` | 10.0 → 1 | Land at 3.33 V/cell |
| Limits | `ANGLE_MAX` | 4500 | 45 degrees |
| Motor range | `MOT_SPIN_ARM/MIN/MAX` | 0.10 / 0.12 / 0.95 | standard |
| Thrust model | `MOT_THST_EXPO` / `MOT_THST_HOVER` | 0.65 / 0.272 | learned on this aircraft with this pack |
| Logging | `LOG_BITMASK` / `LOG_BACKEND_TYPE` | 700414 / 1 | file logging |
| Takeoff | `PILOT_TKOFF_ALT` | **100** | **changed from 0 this session** — a bare takeoff now climbs 1 m |

## Changed this session

`PILOT_TKOFF_ALT 0 → 100`. At 0 a takeoff command with no argument does not
climb, which is confusing on a first flight rather than dangerous.

## Not a fault, worth knowing

`SERIAL0_BAUD 921` — the USB port runs at 921600, which is why `/dev/ttyACM0`
appeared to give no data and every working session used the SiK radio instead.

## The open blocker

```
FS_THR_ENABLE 1     FS_THR_VALUE 975     RC3_MIN 1002
```

With the transmitter switched off the receiver **holds its last values**:
`chancount` stayed at 14 and `ch3` stayed at 1000. `FS_THR_VALUE 975` therefore
never fires.

**The fix is on the receiver:** set its failsafe action to **"No pulses"** so the
channel stream stops and `ch3` drops. No Pixhawk parameter on 3.6.12 detects a
frozen link.

**Do not fit propellers until this is resolved.** See `NOTES/OPEN_WORK.md`
2026-12-30.
