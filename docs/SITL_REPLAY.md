# Replaying this aircraft's parameters in SITL

Status: **the parameter transfer works; the transfer alone does not fly.**
Measured 2026-12-28 on ArduCopter 4.6.3 SITL. Read the third section before
concluding anything from a SITL run.

## What this is for

The aircraft runs ArduCopter 3.6.12. The modern simulator is 4.6.3. To ask
"does this parameter set flip the vehicle?" in a simulator, the 3.6.12 values
have to be projected onto 4.6.3 first, which `tools/param_port.py` does,
producing `params/sitl_4.6_from_aircraft.parm` (644 carried, 187 lost).

## The command

```bash
cd ~/ardupilot-4.6
rm -f eeprom.bin logs/*.BIN          # or the persisted copy overrides the files
python3 <repo>/tools/sitl_launch_param.py -o /tmp/sitl_launch.parm
./Tools/autotest/sim_vehicle.py -v ArduCopter -f X -N \
  --add-param-file=<repo>/params/sitl_4.6_from_aircraft.parm \
  --add-param-file=/tmp/sitl_launch.parm \
  --console --map
```

Three things in that command are load-bearing:

- **`rm -f eeprom.bin`** — SITL persists parameters to `eeprom.bin` in the
  working directory and applies them _after_ `--defaults`. A stale EEPROM
  silently defeats `--add-param-file`.
- **`-f X`** — not `quad`. `-f quad` passes `--model +`, so the physics is a
  PLUS airframe while `FRAME_TYPE 1` asks the mixer for X. Measured: at full
  throttle the PLUS-model vehicle did not climb at all.
- **`--add-param-file=/tmp/sitl_launch.parm` last** — the overlay must be
  applied after the projection, because it deliberately contradicts it.

## The overlay, and why it is not part of the projection

`tools/sitl_launch_param.py` writes a nine-line file:

| Parameter                    | Value         | Why                                           |
| ---------------------------- | ------------- | --------------------------------------------- |
| `COMPASS_USE`                | `0`           | SITL's slot 0 magnetometer reports zeros      |
| `COMPASS_USE2`               | `1`           | slot 1 is populated (`SCALED_IMU2`)           |
| `COMPASS_USE3`               | `1`           | slot 2 is populated (`SCALED_IMU3`)           |
| `SIM_GND_BEHAV`              | `1`           | `-1` lets the vehicle fall through the ground |
| `FRAME_CLASS` / `FRAME_TYPE` | `1` / `1`     | X mixer, matching `--model X`                 |
| `SERVO1..4_FUNCTION`         | `33,34,35,36` | standard X order, not the aircraft's          |

The projection is not edited. The overlay is separate because the two files
describe different things: the projection is **the aircraft's settings**, and
the overlay is **the facts about the simulator** that the aircraft's settings
would otherwise contradict.

That distinction is the point. `COMPASS_USE 1` is correct on the aircraft and
wrong in SITL. `SERVO2_FUNCTION 36` is correct for the aircraft's wiring and
wrong for a simulator with standard wiring. Neither is a defect, and a single
merged file would make it impossible to tell which values were which.

## The rule this produced

> **Sensor-enabling and output-assignment parameters are not portable.**
> `COMPASS_USE*`, `COMPASS_DEV_ID*`, `SERVO*_FUNCTION`, `FRAME_TYPE` and
> `FRAME_CLASS` describe _which hardware the firmware talks to_, not _how it
> should behave_. They must be set from the target's own hardware. Carrying
> them to another platform selects a dead sensor or a mis-ordered output, and
> the failure is silent: the vehicle can arm and hold a level attitude while
> being unable to fly.

## What the SITL runs actually showed

With a clean boot (`z = -0.004`, `ATTITUDE pitch 0.026` disarmed), takeoff
never flipped the simulated vehicle. The attitude stayed within 1.7 degrees in
every run. What went wrong instead was vertical: level attitude, one motor
commanded to maximum and its diagonal partner at idle, and the vehicle sinking
through the ground plane.

The one event that resembles the aircraft's failure was an estimator event, not
a control event: `EKF2 IMU0 MAG1 in-flight yaw alignment complete`, emitted when
the compass disagreed with the heading the EKF had been using. Yaw being solved
late or wrongly is the condition the aircraft logs also show, and it is the same
structure `c#26` recorded for the frozen receiver and compass.

**Therefore:** SITL can test the _estimator precondition_ for the flip. It
cannot test the flip itself, because the plant is not this aircraft, and the
remaining differences are not tuning differences. The free-to-tilt bench remains
the only test that loads the real airframe.

## Do not

- do not copy `COMPASS_DEV_ID*` into a simulator — it selects a slot the
  simulator has no calibration for and pre-arm answers "Compass not
  calibrated";
- do not `param set` a compass slot after boot to fix a bad yaw — the yaw was
  solved at boot from the old slot, and changing the slot does not re-solve it;
- do not change `SIM_GND_BEHAV` after the vehicle has already sunk — put it in
  the file so the ground model is active before the plant initialises;
- do not read "it sank" or "it would not climb" from a SITL run as evidence
  about the aircraft's parameters. It is evidence about SITL's airframe.
