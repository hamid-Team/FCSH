# Step 2: getting the aircraft to arm

Nothing downstream — no flight, no plant identification, no controller —
happens until the Pixhawk arms. This is the sequence, in the order that works,
with what each refusal means.

Measured on the aircraft 2026-12-04; the three `PreArm` messages below are the
ones it actually produced.

---

## The three refusals, and what each wants

```
PreArm: Throttle below Failsafe
PreArm: Check FS_THR_VALUE
PreArm: Hardware safety switch
```

| Message                     | Cause                                                | It is not a parameter bug                                                                                          |
| --------------------------- | ---------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| **Throttle below Failsafe** | RC channel 3 reads below `FS_THR_VALUE` (1050)       | with no transmitter bound, every channel reads 0. The check is correct                                             |
| **Check FS_THR_VALUE**      | `FS_THR_VALUE = 1050` while `RC3_MIN = 999`          | this is the **corrected** configuration from errata c5. The threshold sits above the throttle minimum deliberately |
| **Hardware safety switch**  | `BRD_SAFETYENABLE = 0` means the switch is _enabled_ | it must be pressed each boot. On a Pixhawk 2.4.8 it is the button beside the USB port                              |

The first two disappear the moment a transmitter is bound and its failsafe
output is below the threshold. The third needs a finger.

---

## The FS_THR_VALUE deadlock, measured

This check has no valid value on this radio, and the arithmetic is worth
seeing because the obvious fixes all fail.

`ArduCopter/AP_Arming.cpp:172` rejects the parameter unless

```
RC3_MIN > FS_THR_VALUE + 10
```

With `RC3_MIN = 999` that requires `FS_THR_VALUE < 989`. But a threshold that
can detect a lost link must also sit **above** the failsafe output, and that
was measured by switching the transmitter off:

| Condition                  | Throttle reads |
| -------------------------- | -------------- |
| stick at minimum           | 999            |
| transmitter off (failsafe) | **1000**       |

The failsafe output is _above_ the stick minimum, so:

- a threshold the firmware accepts is below 989, and
- a threshold that detects a lost link is above 1000.

Nothing satisfies both. Setting 995 was tried and verified: it cleared
`Throttle below Failsafe` and left `Check FS_THR_VALUE` in place, failing the
same test from the other side. It was reverted to 1050.

**The fault is in the transmitter.** Its failsafe throttle must be set
distinctly below its stick minimum — 975 against 1000 is conventional. Then a
threshold near 985 satisfies both constraints. No Pixhawk parameter can
substitute for that.

Recorded as errata **c26**.

## §1 Bind the transmitter

```bash
# with the transmitter on, watch whether the sticks move
python3 - <<'EOF'
from pymavlink import mavutil
import time
m = mavutil.mavlink_connection('/dev/ttyACM0', baud=115200)
m.wait_heartbeat(timeout=10)
m.mav.request_data_stream_send(m.target_system, m.target_component,
                               mavutil.mavlink.MAV_DATA_STREAM_RC_CHANNELS, 20, 1)
mins, maxs = [9999]*8, [0]*8
end = time.time() + 25
while time.time() < end:
    rc = m.recv_match(type='RC_CHANNELS', blocking=False)
    if not rc: time.sleep(0.02); continue
    vals = [rc.chan1_raw, rc.chan2_raw, rc.chan3_raw, rc.chan4_raw,
            rc.chan5_raw, rc.chan6_raw, rc.chan7_raw, rc.chan8_raw]
    for i, v in enumerate(vals):
        if 800 <= v <= 2200:
            mins[i], maxs[i] = min(mins[i], v), max(maxs[i], v)
for i in range(8):
    r = maxs[i] - mins[i]
    print(f"  ch{i+1}: range {r:4d}  {'MOVING' if r > 50 else 'static'}")
EOF
```

### Reading the result

| Observation                           | Meaning                                                                                             |
| ------------------------------------- | --------------------------------------------------------------------------------------------------- |
| All channels static, ~1499–1500       | the receiver is not receiving. Transmitter off, wrong model, or not bound                           |
| Sticks move, some switches static     | normal. Unmapped channels read 1500                                                                 |
| **Values frozen but frames arriving** | the receiver is alive and the transmitter is not talking to it — the failure this project hit first |

That last row is the deceptive one: 991 samples arrive, so the link looks
healthy, but every channel reads the same value. It is a receiver holding its
last-known frames.

---

## §2 Know your channel count

This is the constraint that shaped Step 5.

```bash
# toggle every switch and knob for 30 s, then look here
```

On this airframe the answer was: **six channels.** Sticks on ch1–4, switches
on ch5–6, and ch7/ch8 static at 1499/1500 with no travel at all.

That matters because `RC7` is the channel the Pico's command path was designed
around (`code/mavlink_uart.cpp`), and the gimbal pass-through also uses it. A
six-channel radio has neither. No calibration can create a channel the
transmitter does not send — `RC7_MIN/MAX` can only record travel that exists.

**If your radio has seven or more**, map a switch to channel 7 before
calibrating. **If it has six**, the Pico must use bench mode
(`MRAC_BENCH_TEST_CMD`) or a different channel, and the gimbal keeps ch7.

---

## §3 Calibrate only what moves

Mission Planner → _Radio Calibration_ → move **every** control through its full
travel, including the switches.

What this does: writes `RCn_MIN`, `RCn_MAX` and `RCn_TRIM` from what the
transmitter actually sends. It cannot invent range.

Check what you got:

```bash
python3 - <<'EOF'
from pymavlink import mavutil
import time
m = mavutil.mavlink_connection('/dev/ttyACM0', baud=115200)
m.wait_heartbeat(timeout=10)
want = ["RC1_MIN","RC1_MAX","RC2_MIN","RC2_MAX","RC3_MIN","RC3_MAX",
        "RC5_MIN","RC5_MAX","RC6_MIN","RC6_MAX","RC7_MIN","RC7_MAX"]
for p in want:
    m.mav.param_request_read_send(m.target_system, m.target_component, p.encode(), -1)
got = {}
end = time.time() + 12
while time.time() < end and len(got) < len(want):
    x = m.recv_match(type='PARAM_VALUE', blocking=True, timeout=2)
    if not x: break
    got[x.param_id.strip('\x00')] = x.param_value
for n in ("1","2","3","5","6","7"):
    lo, hi = got.get(f"RC{n}_MIN"), got.get(f"RC{n}_MAX")
    if lo is None: continue
    flag = "  <-- CANNOT MOVE" if (hi - lo) < 50 else ""
    print(f"  ch{n}: {lo:6.0f} .. {hi:6.0f}   range {hi-lo:5.0f}{flag}")
EOF
```

A channel reporting a range under 50 µs cannot move, whatever its name says.

---

## §4 The battery

`BATT_MONITOR = 0` means no battery object exists: no voltage is ever
estimated and no failsafe can fire. On this aircraft it flew that way.

1. Connect the pack.
2. Set `BATT_MONITOR` for the sensor actually fitted — `4` is the common
   analog voltage-and-current option.
3. Set `BATT_CAPACITY` to the pack's real capacity. This aircraft had
   **5200 mAh configured for a 1300 mAh pack**, which makes the remaining-
   capacity estimate meaningless.
4. Set `BATT_LOW_VOLT` (10.8 V was configured for a 3S pack: correct) **and**
   `BATT_FS_LOW_ACT` to something other than 0, or nothing happens when it is
   reached.

**A configured monitor is not a working one.** Measured 2026-12-08 with a power
module fitted and a 3S pack connected:

| Reading           | Value            | Meaning                               |
| ----------------- | ---------------- | ------------------------------------- |
| `BATT_MONITOR`    | 4                | configured                            |
| `BATT_VOLT_PIN`   | 2                | matches the FMUv3 hardware definition |
| `BATT_VOLT_MULT`  | 11.16            | stock                                 |
| `voltage_battery` | **0 mV**         | the divider is not reaching the ADC   |
| `current_battery` | **-1** (unknown) | same                                  |
| board `Vcc`       | 4819 mV          | the board is alive                    |

The Pixhawk ran for a minute with USB unplugged and the Pico kept receiving
~8 kB/s from it, so the pack _is_ powering the board — through the module's BEC.
What fails is the module's _sensing_ path, a separate circuit. A module that
powers the board but reads 0 mV has a fault in its divider or in the sense wire
of the 6-pin cable.

Localise it with a meter at the Pixhawk `POWER` connector, pack connected:
pin 1 ~5 V (BEC), **pin 2 ~1.2 V for a 12 V pack** (divider), pin 6 ground.
Pin 2 at 0 V means the module or its cable; pin 2 at ~1.2 V means the Pixhawk's
ADC. The check below is the one the test suite runs, and it fails until this is
repaired:

```bash
python3 -c "
from pymavlink import mavutil
m = mavutil.mavlink_connection('/dev/ttyACM0', baud=115200)
m.wait_heartbeat(timeout=10)
m.mav.request_data_stream_send(m.target_system, m.target_component, 2, 5, 1)
s = m.recv_match(type='SYS_STATUS', blocking=True, timeout=6)
print(f'{s.voltage_battery} mV', 'SENSED' if s.voltage_battery > 9000 else 'NOT SENSED')
"
```

Verify:

```
B:12.34V 0.00A 100%
```

A voltage that is not zero is the proof the monitor is configured. Zero means
`BATT_MONITOR` is still off.

---

## §5 The safety switch

Press it. The Pixhawk's LED changes from flashing to solid and the
`PreArm: Hardware safety switch` message stops.

### The switch gate cannot be configured away

Measured 2026-12-08 on this Pixhawk 2.4.8. The switch LED responds correctly
(flashing → solid on press), but `safety_armed` stayed `false` through every
press. The cause is in `ArduCopter/AP_Arming.cpp`:

```c
// line 614 -- runs whatever ARMING_CHECK says
if (hal.util->safety_switch_state() == AP_HAL::Util::SAFETY_DISARMED) {
    check_failed(ARMING_CHECK_NONE, display_failure, "Safety Switch");
    return false;
}
```

`ARMING_CHECK_NONE` means the check **always runs**: clearing bit 2048 from
`ARMING_CHECK` does not skip it, so `ARMING_CHECK = 6142` does not help. And
`BRD_SAFETYENABLE` is not consulted here either — that parameter decides
whether the switch _exists_, not whether this gate is enforced.

Two things confirmed the switch itself is not reaching the Pixhawk:

- `MAV_CMD_DO_SET_SAFETY_SWITCH_STATE` returned `MAV_RESULT_UNSUPPORTED` —
  the command is serviced by the IOMCU, and nothing answered.
- no IOMCU heartbeat is present; the only component-1 heartbeat is the Pico's
  `ONBOARD_CONTROLLER`.

On a 2.4.8 the switch is read by the **IOMCU**, not the main FMU
(`RCOutput.cpp:1334`). A clone board whose IOMCU does not implement that report
produces exactly this: the switch's own LED works (it is driven locally) while
ArduPilot never sees the press.

**There is no parameter workaround.** The aircraft cannot arm until the switch
is electrically fixed, or a board whose IOMCU reports it is fitted. Do not
reach for `ARMING_CHECK = 0`; it is forbidden on this project (errata c1) and
does not bypass this gate anyway.

### The FS_THR_ENABLE latch trap

`radio.cpp:127` returns before the code that _clears_ `failsafe_radio`:

```c
if (g.failsafe_throttle == FS_THR_DISABLED) {   // FS_THR_ENABLE = 0
    channel_throttle->set_pwm(throttle_pwm);
    return;                                      // losing-failsafe branch unreachable
}
```

So disabling the throttle failsafe also disables its recovery. A flag latched
by the 500 ms timeout can then never be cleared, and raising the throttle does
not help. Measured:

| State                                  | Pre-arm                     |
| -------------------------------------- | --------------------------- |
| `FS_THR_ENABLE = 0`, latched           | `PreArm: Radio failsafe on` |
| `FS_THR_ENABLE = 1`, throttle high 6 s | no messages — cleared       |
| `FS_THR_ENABLE = 0` again, latch clear | no messages — stays clear   |

Recovery, if this is ever needed again: set `FS_THR_ENABLE = 1`, hold the
throttle above `FS_THR_VALUE` for a few seconds until the message clears, then
restore `FS_THR_ENABLE = 0`.

---

## §6 What "ready" looks like

Re-run the pre-arm check:

```bash
python3 -c "
from pymavlink import mavutil
m = mavutil.mavlink_connection('/dev/ttyACM0', baud=115200)
m.wait_heartbeat(timeout=10)
m.mav.command_long_send(m.target_system, m.target_component,
                        mavutil.mavlink.MAV_CMD_RUN_PREARM_CHECKS, 0,
                        0,0,0,0,0,0,0)
"
```

Silence is success. Any `PreArm:` line names the remaining blocker.

Then, with **propellers off**:

```bash
python3 -c "
from pymavlink import mavutil
m = mavutil.mavlink_connection('/dev/ttyACM0', baud=115200)
m.wait_heartbeat(timeout=10)
m.mav.set_mode_send(m.target_system, 1, 5)   # 5 = LOITER, a safe armed mode
m.mav.command_long_send(m.target_system, m.target_component,
                        mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0,
                        1,0,0,0,0,0,0)
"
```

Wait for `Armed` in the status text, then disarm:

```bash
# same command with the first parameter 0 instead of 1
```

### A pre-arm that passes does not prove the arm will

Measured 2026-12-08. The pre-arm check reported silence — nothing to block on —
and the arm command one second later failed:

```
PreArm: Radio failsafe on
ARMED: False
```

Both messages come from the same place in `ArduCopter/AP_Arming.cpp:511`, so
that is not the difference. What differs is _when_ the flag is read.

`failsafe_radio` is set in `ArduCopter/radio.cpp` on either of two paths:

| Trigger       | Condition                                        | Measured here                             |
| ------------- | ------------------------------------------------ | ----------------------------------------- |
| frame timeout | no RC update for `FS_RADIO_TIMEOUT_MS` (500 ms)  | never — max gap 51 ms over 498 frames     |
| low throttle  | three consecutive throttles below `FS_THR_VALUE` | only if the link drops to failsafe values |

With `FS_THR_ENABLE = 0`, `set_throttle_and_failsafe()` returns before the
low-throttle counter (line 128), so the count path cannot fire. The only
remaining source is the timeout path, which is gated on
`g.failsafe_throttle` — also zero. Neither path explains the flag at arm time.

The honest reading is that this aircraft's link drops to failsafe values **while
the transmitter is on**: throttle frozen at 999–1000 across 374 samples with
the stick being moved, all other channels pinned at 1500. The link is
intermittent, and when it falls into failsafe the arm is refused — correctly.
Chasing the flag in software is the wrong layer; the fault is the RF link.

**Check the link first, before believing a pre-arm pass:**

```bash
# move ONLY the throttle stick for 15 s; the range must open up
python3 - <<'EOF'
from pymavlink import mavutil
import time
m = mavutil.mavlink_connection('/dev/ttyACM0', baud=115200)
m.wait_heartbeat(timeout=10)
m.mav.request_data_stream_send(m.target_system, m.target_component, 6, 20, 1)
lo, hi = 9999, 0
end = time.time() + 15
while time.time() < end:
    rc = m.recv_match(type='RC_CHANNELS', blocking=False)
    if not rc:
        time.sleep(0.01); continue
    lo, hi = min(lo, rc.chan3_raw), max(hi, rc.chan3_raw)
print(f"ch3 {lo}..{hi}", "LIVE" if hi-lo > 50 else "FAILSAFE/FROZEN")
EOF
```

`FAILSAFE/FROZEN` with transmitter power on is an RF or receiver fault. No
parameter fixes it, and arming cannot be made to work around it without
disabling the check that exists to catch exactly this.

---

## What this does not give you

Arming on the bench is not flight readiness. Three things remain true after
this checklist passes:

- **No controller is loaded.** The Pixhawk runs the read-only test panel
  (errata c25). Arming it proves the aircraft _can_ arm, not that it has a
  control law.
- **The plant is unidentified.** `A_m = 166.6 rad/s` is still a guess until
  `docs/PLANT_ID.md` has been run.
- **The Pico is in shadow mode.** `MRAC_SHADOW_MODE 1` and
  `MRAC_TRANSMIT_ENABLED 0`. Stage 3 of `docs/BENCH.md` verified the guard, not
  the flight.

The sequence after this is: load the controller (`docs/FIRMWARE_BUILD.md`),
then identify the plant, then decide authority.
