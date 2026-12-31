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

### Calibrating the voltage: two simultaneous pairs, or nothing

Measured 2026-12-10. This aircraft's power module needed
`BATT_VOLT_MULT = 16.76`, not the FMUv3 default of 10.1 and not the 11.16 it
carried. With 16.76 the aircraft reports **11.85 V where the multimeter reads
11.85 V — error 0.00 V**.

**How that number was found, after getting it wrong first.** Three multiplier
changes were made on single pairs of readings taken at *different moments*; each
moved the reported voltage in a way the arithmetic could not explain, and the
conclusion drawn was "the sensor is faulty, replace the module". It was not. The
readings that looked unstable (6--13 V over an hour) were the **pack under
changing load**, not the sensor.

The rule, now followed:

1. Read the multimeter and the aircraft **at the same instant**, pack connected.
2. Take a **second pair** at a different pack voltage.
3. The ratio between them must be **proportional**. If it is, the multiplier is
   `old_mult × true / reported`, and it can be set once and trusted.
4. If the ratio is *not* proportional, the sensor is faulty and no value is
   honest.

Here the two pairs were 11.85/8.40 and 11.85/11.13 (the second after a first
correction), and the ratio held. Do not calibrate from one reading: that is the
mistake this section exists to prevent.

**And check it again later.** The calibration above gave **0 % error** when it
was made. A later pair, same multiplier, same pack, showed 11.78 V on the meter
and **16.47 V** on the aircraft. The conclusion drawn was "the power module is
faulty", and the aircraft was declared unflyable pending a replacement.

**That conclusion was wrong**, and how it was overturned is the useful part.

`BATT_VOLT_MULT` had been set from a reading taken while the pack was under a
different load, so it was about 60 % too high for this module. A wrong
multiplier makes a **correct sensor** show a wrong number, and because the error
had been calibrated under load it appeared to change with time -- which looks
exactly like a failing divider. Set to **10.74**, close to the FMUv3 default of
10.1, the aircraft reads 11.54 V against a meter at 11.59 V.

**The test that separates the two.** Measure again after twenty minutes with the
aircraft at rest:

| Cause | change over 20 minutes |
| --- | --- |
| failing divider | volts |
| wrong multiplier | millivolts |

Measured on this aircraft: **11.52 -> 11.48 V, -0.04 V**. The module is fine.

Two simultaneous pairs are necessary but not sufficient, and one later pair is
not either. The commonest way to conjure a sensor fault that is not there is to
**calibrate under load and check at rest**.

**A configured monitor is not a working one -- and a 0 mV reading is not
automatically a fault.** Measured 2026-12-08, in two states:

| Reading | On USB only, `BATT_MONITOR` just set | After a reboot, pack connected |
| --- | --- | --- |
| `BATT_MONITOR` | 4 | 4 |
| `BATT_VOLT_PIN` | 2 (matches FMUv3) | 2 |
| `BATT_VOLT_MULT` | 11.16 | 11.16 |
| `voltage_battery` | 0 mV | **11588 mV (11.59 V)** |
| `current_battery` | -1 (unknown) | **7 cA (0.07 A)** |

The first reading was recorded as a hardware fault -- "the module powers the
board but its divider is not reaching the ADC". That was wrong. The power
module was working the whole time; the parameter had not taken effect in the
running firmware, and a reboot made it read. Nothing on the aircraft had to be
touched.

The lesson is worth keeping: **a parameter write is not an actuator change.**
Set the monitor, then reboot, then read. Reporting 0 mV before that reboot
would have sent someone to disassemble a working module with a multimeter.

If it genuinely reads 0 mV *after* a reboot with the pack connected, then it is
the module or the cable: pin 1 of the `POWER` connector ~5 V (BEC), pin 2
~1.2 V for a 12 V pack (divider), pin 6 ground.

The check below is the one the test suite runs:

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

### The switch gate enforces, but this board's switch never reports

Measured 2026-12-08, and corrected twice — the first two readings were wrong.
What follows is what the source and the aircraft actually say.

**`BRD_SAFETYENABLE` is inverted from what it sounds like.** From
`AP_BoardConfig.cpp:140`:

| Value | Meaning |
| --- | --- |
| **0 (Disabled)** | at boot, `force_safety_off()` is called: the safety state is *commanded* to armed and the physical switch is ignored |
| **1 (Enabled)** | the switch boots in the safe state (LED flashing) and is read thereafter |

`board_drivers.cpp:33` is the whole story:

```c
bool force_safety_off = (state.safety_enable.get() == 0);
if (force_safety_off) {
    hal.rcout->force_safety_off();       // ignores the switch, permanently
```

The parameter is `@RebootRequired`, so a write without a reboot changes
nothing. **This parameter is not a way to skip the switch check** — it is the
switch's on/off control, and setting it to 0 removes the protection silently.

**`base_mode` bit 128 is not the switch.** `ArduCopter/GCS_Mavlink.cpp:70`:

```c
if (copter.motors != nullptr && copter.motors->armed()) {
    _base_mode |= MAV_MODE_FLAG_SAFETY_ARMED;
}
```

It tracks `motors->armed()`. Every "`safety_armed` stays False" measurement
taken earlier in this session was reading *motors disarmed*, which is true of
any disarmed aircraft. It said nothing about the switch. The only honest test
of the switch is the `Safety Switch` pre-arm message on an **arm** attempt.

**With `BRD_SAFETYENABLE = 1` and a reboot, this is what the aircraft does:**

| Switch LED | Arm attempt |
| --- | --- |
| flashing (safe) | refused, `PreArm: Hardware safety switch` |
| solid (pressed) | **also refused** |
| — after reseating the switch — | |
| flashing (safe) | **arms** |
| solid (pressed) | **arms** |

Both rows of the first pair are a dead switch input; both rows of the second
are the same dead input, now reading "armed" permanently. In neither case does
the switch gate anything.

`AP_HAL_ChibiOS/RCOutput.cpp:1445` shows why this cannot be a firmware latch:

```c
#elif HAL_WITH_IO_MCU
    safety_state = _safety_switch_state();   // straight from the IOMCU, every cycle
```

The `BOARD_SAFETY_OPTION_*` presses below that line apply only to boards
without an IOMCU. On a 2.4.8 the state is the IOMCU register, read
continuously; if it were tracking the switch we would see it change.

`MAV_CMD_DO_SET_SAFETY_SWITCH_STATE` returns `MAV_RESULT_UNSUPPORTED` for both
values. That is expected here — in 3.6 it is implemented for
`AP_FEATURE_SAFETY_BUTTON`, which is the boards *without* an IOMCU — so it is
not evidence either way and was an error to cite earlier.

**The IOMCU link itself is healthy.** `POWER_STATUS.Vservo` reads 4817 mV and
that value comes from `iomcu.get_vservo()`, so registers are arriving. What
does not arrive is the switch's signal pin.

**An arm that succeeds with the LED flashing is not a fixed switch.** It means
the aircraft would arm with the safety device in its safe position, which is
the same hazard as `BRD_SAFETYENABLE = 0` while looking more reassuring. Treat
arming as unverified until the switch gates in both directions.

### Do not probe the switch by arming

Measured 2026-12-08. Testing the switch by sending `ARM` repeatedly, once per
LED position, **is not a safe test on this aircraft** — because the switch does
not gate, every attempt succeeds, and the last one leaves it armed.

That happened. With `MOT_SPIN_ARM = 0.10` and `MOT_PWM_MIN/MAX = 1000/2000`,
an armed aircraft at zero throttle commands

```
1000 + 0.10 * (2000 - 1000) = 1100 us
```

on **all four** motors, which spun until the aircraft was disarmed. Props were
off. `DISARM_DELAY = 0`, so there is no auto-disarm timer to fall back on.

**Instead:** read the switch state from the `Safety Switch` message produced by
a *pre-arm* attempt where possible, and always send `DISARM` immediately after
every arm attempt — not once at the end of a sequence. A helper that arms must
disarm in the same step, or an exception leaves the aircraft running.

The larger point: on an aircraft whose safety device is inert, **the software
disarm is the only thing stopping the motors**, and it has no timer behind it.

**Conclusion:** arming on this aircraft needs a working switch input — check
the `SWITCH` port (not `BUZZER`; a switch in `BUZZER` still lights its LED),
then replace the switch board, then confirm that arming is refused with the LED
flashing and allowed with it solid before trusting either.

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

### Run the attitude gate before you arm

A pre-arm pass does not check the attitude estimate. Run
`code/attitude_gate.py` with the airframe level and props off; it exits non-zero
if the estimate is more than 10 degrees from level. See §7 for why.

```bash
python3 code/attitude_gate.py --device /dev/ttyUSB0 --baud 57600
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

## §6a `PreArm: Logging failed` — the card can read and still refuse writes

Measured 2026-12-30. The aircraft listed all 15 logs on the SD card, `df` showed
**26 GB free of 30 GB**, and arming was still refused with:

```
PreArm: Logging failed
```

The cause was not space. It was a **dirty bit** on the FAT filesystem, left by
removing the card, or cutting power, while it was writing:

```
$ sudo umount /media/mohammed/ARDU
$ sudo fsck.vfat -a /dev/mmcblk0p1

Dirty bit is set. Fs was not properly unmounted and some data may be corrupt.
 Automatically removing dirty bit.
Reclaimed 534 unused clusters (8749056 bytes) in 11 chains.
*** Filesystem was changed ***
```

After the repair, arming succeeded. **A card with the dirty bit set mounts and
reads normally, so every check short of an actual write says the card is fine.**

`fsck` also reported a one-byte difference between the boot sector and its
backup and declined to fix it ("mostly harmless"). Leave it alone.

**Prevention:** power the aircraft off and wait a few seconds before removing
the card. Never pull it while the board is powered.

---

## §6b GPS reports no satellites while the module LED shows a fix

Measured 2026-12-31. The aircraft showed `G:NO_FIX sats=0`, `fix_type 1` and
`eph 9999` in every log since 2026-12-24, while the GPS module's own LED was
**solid** — the module believed it had a fix.

### The boot message is the only evidence, and it is only on the SD card

`GPS 1: probing for u-blox at ...` and `GPS 1: detected as u-blox at ...` are
emitted **before the telemetry port opens**. They never appear over a SiK radio.
Read them from the `.BIN` `MSG` records instead:

```python
from pymavlink import mavutil
m = mavutil.mavlink_connection("/media/mohammed/ARDU/APM/LOGS/00000026.BIN")
while True:
    r = m.recv_match(type="MSG")
    if r is None: break
    if "GPS" in r.Message: print(r.Message)
```

What it showed here:

| Log | GPS message | `sats` |
| --- | --- | --- |
| `00000024` | **none** (wrong 9600 baud had been set) | 0 |
| `00000025` | `detected as u-blox at 115200 baud` | 0 |
| `00000026` | `detected as u-blox at 115200 baud` | 0 |

**Detected and talking, but never reporting satellites.** That is the signature
of `GPS_TYPE 1` (Auto) looping through every protocol without settling.

### The fix

```
GPS_TYPE        1 -> 2      u-blox explicit, no protocol loop
SERIAL3_BAUD    115         the M8N's real rate (NOT 9600)
GPS_SAVE_CFG    0           stop reconfiguring the module each boot
```

Result: `fix_type 3`, sats 6 then 7, `eph 251`, a real position — within seconds.

**Do not assume 9600.** This module runs at **115200**. Setting 9600 produced no
GPS message at all, which is how the wrong value was found.

---

## §7 The attitude gate — check this before every arm

**Added 2026-12-29 after reading the flight logs.** This is the cheapest check in
the document and it would have prevented every recorded flip.

### The finding it comes from

In three separate flights, the accelerometer said the airframe was flat and the
attitude estimate said it was nearly upside down:

| Log | Date | accelerometer tilt from vertical | `ATT` estimate |
| --- | --- | --- | --- |
| `00000009` | 2026-12-24 | **0.6 deg** | **137.5 deg** |
| `00000013` | 2026-12-29 | **1.4 deg** | **181.3 deg** |
| `00000015` | 2026-12-29 | **0.6 deg** | **144.7 deg** |

The controller then did what it should: it saw a 145 degree error and commanded
motors 1 and 4 to the rail (`1933 / 1859`) with 2 and 3 at idle. On a level
aircraft that command **drives it over**, and it did, within two seconds.

The estimated attitude was wrong **before** arming, and it stayed wrong for a
long time: in `00000015`, `ATT` pitch held at **137.5–144.4°** across the **60
seconds before any throttle**, while the accelerometer reported a level airframe
throughout. The pre-arm check does not look at the estimate. So it must be
looked at by hand — and doing so would have prevented all three flips.

### The check

With the aircraft **visibly level on the bench** and **propellers off**:

```bash
python3 -c "
from pymavlink import mavutil
import math
m = mavutil.mavlink_connection('/dev/ttyUSB0', baud=57600)   # SiK
m.wait_heartbeat(timeout=10)
for _ in range(10):
    a = m.recv_match(type='ATTITUDE', blocking=True, timeout=2)
    if a:
        print('roll %6.1f  pitch %6.1f'
              % (math.degrees(a.roll), math.degrees(a.pitch)))
"
```

| `ATT` reads | Action |
| --- | --- |
| within **10 deg** of level | proceed |
| **more than 10 deg** while the airframe is visibly level | **DO NOT ARM** |

### If it fails

1. **Reboot the flight controller** and read it again. An estimator that
   initialised wrong often initialises right on the second attempt.
2. **Watch for `AK09916: Reset Failed`** in the boot messages. In `00000015`
   this appeared at 3.30 s: the Pixhawk 2.4.8 internal compass failed to
   initialise. With `AHRS_EKF_TYPE 2`, `EK3_ENABLE 0` and no yaw reference, the
   estimator can settle on a wrong orientation and then trust it.
3. **If it persists, do not fly it.** A wrong attitude estimate is not a
   parameter to tune; it is a sensor or estimator fault that will produce the
   same flip again.

### The hand-tilt test that finds it — added 2026-12-30

The static reading above is necessary but **not sufficient**. A motion-dependent
fault is invisible while the airframe is still: measured 2026-12-30, a stationary
aircraft read 3.2 deg correctly, then a hand tilt of 10 degrees drove roll from
0 to 90 to **175 deg and it never returned**.

Run this with **propellers off, disarmed, no motors**:

| Step | Do | Expect |
| --- | --- | --- |
| 1 | hands off, still, 8 s | roll ~0, pitch ~3 |
| 2 | lift the **front** ~10 deg, hold 6 s | pitch rises **by about 10** (not 85) |
| 3 | set it down, hands off, **up to 3 minutes** | **return to the step 1 values** |

**The pass condition is step 3.** A healthy estimator returns. The measured
failure did not: roll went 0 -> 90 -> 175 across steps 1-3 and stayed there.

**Allow up to 3 minutes for step 3.** Measured 2026-12-30 over three runs with the
fix in place, convergence took between **under 30 seconds and over 2 minutes**.
A 30-second window will call a healthy estimator a failure — that happened here
and was wrong.

Run `code/attitude_gate.py` between steps, or read `ATTITUDE` directly.

### The outcome that fixed it

With `INS_USE 1` / `INS_USE2 0` (IMU1 only) the tilt test failed as above. After
`INS_USE2 1` and a reboot, the same movements gave pitch +14.2 then -8.3 then
**back to +2.8**, with roll within 1 degree throughout. **IMU1 was faulty under
motion; enabling IMU2 fixed the estimate.** Cross-checked in the archived logs:
`GYR1` and `GYR2` agree to 0.014 rad/s at rest but disagree up to **10.76 rad/s**
during motion.

**A reboot is required after changing `INS_USE2`.** And note the caveat recorded
in `NOTES/OPEN_WORK.md`: this blends both IMUs rather than excluding the faulty
one, so it is a working mitigation, not a clean exclusion.

### Why a tilt test is not enough

Tilting the airframe by hand and watching the attitude follow proves the
estimate **tracks motion**. It does not prove the estimate is **correct** — an
inverted estimate also tracks motion, just in the wrong frame. The test that
matters is the absolute reading while the airframe is level and still.

### Related

* `data/flip_logs/` holds the extract and a README with the per-log numbers.
* `NOTES/OPEN_WORK.md` records the finding and what it rules out.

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
