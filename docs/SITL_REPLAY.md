# Replaying this aircraft's parameters in SITL

Status: **the transfer works, and with a small overlay the simulated vehicle
climbs to 3.0 m and holds it.** Measured 2026-12-29 on ArduCopter 4.6.3 SITL.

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

`tools/sitl_launch_param.py` writes eight lines:

| Parameter                    | Value         | Why                                           |
| ---------------------------- | ------------- | --------------------------------------------- |
| `SIM_GND_BEHAV`              | `1`           | `-1` lets the vehicle fall through the ground |
| `FRAME_CLASS` / `FRAME_TYPE` | `1` / `1`     | X mixer, matching `--model X`                 |
| `SERVO1..4_FUNCTION`         | `33,34,35,36` | standard X order, not the aircraft's          |

**It writes no compass parameter, and that is deliberate.** An earlier version
set `COMPASS_USE 0 / USE2 1 / USE3 1` to pick a "live slot". That was a wrong
diagnosis and is removed; see the corrected section below.

The projection is not edited. The overlay is separate because the two files
describe different things: the projection is **the aircraft's settings**, and
the overlay is **the facts about the simulator** that the aircraft's settings
would otherwise contradict.

That distinction is the point. `SERVO2_FUNCTION 36` is correct for the
aircraft's wiring and wrong for a simulator with standard wiring. It is not a
defect, and a single merged file would make it impossible to tell which values
were which.

## The compass: corrected 2026-12-29

Three diagnoses were tried before the measurement settled it. All three were
wrong, and they are recorded because the wrong ones are the more instructive:

| Claim                                   | Test                                  | Result                                          |
| --------------------------------------- | ------------------------------------- | ----------------------------------------------- |
| "SITL's MAG0 is dead; select slot 1"    | load the aircraft's `COMPASS_*` block | `RAW_IMU 0,0,0`, refused                        |
| "slot 1 is the live one"                | select `USE2 1`, `USE3 1`             | armed, but this was not the cause               |
| "the overlay must select slots 2 and 3" | carry **no** `COMPASS_*` at all       | `RAW_IMU 224, 80, -528`, **armed**, **hovered** |

With **no compass parameters carried**, SITL brings up MAG0 by itself, reports a
field of magnitude about 580 (inside the 185-875 band), solves yaw and arms
under full checks. Setting `COMPASS_USE 1` afterwards also arms. So **the slot
number was never the problem**.

What breaks it is the aircraft's own `COMPASS_*` **block** -- the device IDs,
offsets and orientation. `COMPASS_DEV_ID` names a device the simulator does not
have, so the driver never attaches to the magnetometer the simulator does
populate, and the field reads zero.

**The rule is "carry none", not "pick another slot".**

## The rule this produced

> **Sensor identity, calibration and output assignment are not portable.**
> `COMPASS_*` (device IDs, offsets, orientation), `INS_*`, `CAL_*`,
> `SERVO*_FUNCTION`, `FRAME_TYPE` and `FRAME_CLASS` describe _which hardware the
> firmware talks to_, not _how it should behave_. They must come from the
> target's own hardware. Carrying them selects a device that does not exist or
> a mis-ordered output, and the failure is silent: the vehicle can hold a level
> attitude while being unable to fly.

## What the SITL runs actually showed

**The vehicle flies and holds altitude.** Measured after `takeoff 3`:

```
LOCAL_POSITION_NED  z = -2.993      (NED: negative is up -> 2.99 m)
TERRAIN current_height = +2.990
VFR_HUD throttle = 38, climb = -0.0026
NAV_CONTROLLER_OUTPUT alt_error = -0.0027   (2.7 mm)
ATTITUDE roll 0.003, pitch 0.029
SERVO_OUTPUT 1590 / 1590 / 1591 / 1590      (one count apart)
VIBRATION 0.006 / 0.005 / 0.007, clipping 0/0/0
```

**No takeoff flipped.** Attitude stayed within 1.7 degrees in every run,
including during the balanced hover. That is the opposite of the aircraft logs
4/5/6, where pitch was already +119.2, +126.6 and +435.4 degrees at the first
high-motor sample.

**One event was seen, and it was tested on the aircraft — it does not
reproduce.**

During the SITL takeoff the estimator emitted

```
EKF2 IMU0 MAG0 in-flight yaw alignment complete
```

That raised the hypothesis that a yaw re-solve at spin-up is a tilt command on
an airframe that can tilt. **Tested on the aircraft 2026-12-29, props off,
spooled to 1600 us for 20 s: zero `yaw alignment` messages**, with the compass
healthy throughout (`CMP:n=2 mG 572-589`, `CMP0 h=1 mG=591`, `CMP1 h=1 mG=627`).

**The hypothesis is withdrawn. The compass is not the fault.** It is recorded
here so the next reader does not spend the same time on it.

## What this does and does not prove

It proves the parameter set does not flip a simulated vehicle, and that the
644 carried values are internally consistent enough to arm, hover and hold
altitude.

It does not prove the aircraft hovers. The plant is not this aircraft: the
simulator has no clamp, no front-left power path, and no real mass or props. The
free-to-tilt bench remains the only test that loads the real airframe.

## Do not

- do not carry `COMPASS_DEV_ID*`, `INS_*` or `CAL_*` into a simulator — the
  device IDs stop the driver attaching and the field reads zero;
- do not "fix" a bad yaw by changing the compass selection after boot — the yaw
  was solved at boot and changing the selection does not re-solve it;
- do not change `SIM_GND_BEHAV` after the vehicle has already sunk — put it in
  the file so the ground model is active before the plant initialises;
- do not read "it sank" or "it would not climb" from a SITL run as evidence
  about the aircraft's parameters. It is evidence about SITL's airframe.
