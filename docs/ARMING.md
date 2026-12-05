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

| Condition | Throttle reads |
|---|---|
| stick at minimum | 999 |
| transmitter off (failsafe) | **1000** |

The failsafe output is *above* the stick minimum, so:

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

If you would rather not have a switch (bench only): `BRD_SAFETYENABLE = 1`
disables it. **Do not do that on an aircraft that will fly** — the switch is
the only thing preventing a motor from spinning while you are handling it.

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
