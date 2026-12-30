# EKF2 vs EKF3 initialisation test

Status: **EKF2 baseline taken; EKF3 arm NOT YET RUN.** Nothing here is a claim
that switching estimator fixes anything.

## Why the test exists

Three flight logs show the attitude estimate inverted while the accelerometer
said the airframe was level:

| Log        | Date       | accel tilt | `ATT` estimate |
| ---------- | ---------- | ---------- | -------------- |
| `00000009` | 2026-12-24 | 0.6 deg    | 137.5 deg      |
| `00000013` | 2026-12-29 | 1.4 deg    | 181.3 deg      |
| `00000015` | 2026-12-29 | 0.6 deg    | 144.7 deg      |

The aircraft runs:

```
AHRS_EKF_TYPE 2     EK2_ENABLE 1     EK3_ENABLE 0     COMPASS_USE 1
```

i.e. EKF2, with the internal compass enabled. In `00000015` the boot sequence
contains `AK09916: Reset Failed` at 3.30 s — the internal compass did not
initialise.

The narrow question: **on this aircraft, with the airframe stationary and level,
does the attitude estimate initialise closer to level on EKF3 than on EKF2?**

## The test

`code/attitude_gate.py` reports `worst tilt` over N samples. The test is one
power cycle per estimator, same airframe, same surface, same compass config.

### EKF2 arm (baseline)

Already measured, no change to the aircraft:

```
$ python3 code/attitude_gate.py --device /dev/ttyUSB0 --baud 57600
worst tilt over 12 samples: 3.4 deg
PROCEED
```

Recorded in `data/ekf_init_test.json`.

### EKF3 arm

**This changes the flight controller. Do it only with the aircraft on the bench,
props off, and no intention of flying until the result is read.**

```
param set EK3_ENABLE 1
param set AHRS_EKF_TYPE 3
reboot                      # a power cycle, not a software reboot
```

Wait for `EKF3 IMU0 initialised` and `EKF3 ... yaw alignment complete`, then:

```
python3 code/attitude_gate.py --device /dev/ttyUSB0 --baud 57600
```

Read `worst tilt`. Then record both arms:

```
python3 code/ekf_init_test.py --compare 3.4 1 <EKF3_TILT> 1
```

To return to the EKF2 configuration afterwards:

```
param set AHRS_EKF_TYPE 2
param set EK3_ENABLE 0
reboot
```

## What the result means — and what it does not

The failures were **intermittent**. The same aircraft reads 3.4 deg on EKF2
today. So:

| Result                 | Correct reading                              | Wrong reading          |
| ---------------------- | -------------------------------------------- | ---------------------- |
| EKF3 also reads ~3 deg | **not reproduced** on this boot              | "EKF3 fixes it"        |
| EKF3 reads 100+ deg    | EKF3 **also** initialises wrong on this boot | "EKF2 was the problem" |
| Either, one boot       | one data point                               | evidence of a fix      |

**A pass is not a fix.** To claim one, the test needs many power cycles with the
fault actually present, and the fault has to be reproduced first. The value of
this test is narrower: it tells you whether EKF3 initialises _plausibly_ on this
aircraft at all, before you spend a flight season finding out.

## Why EKF3 is worth trying regardless

`EK2_ENABLE 1` with `EK3_ENABLE 0` is the 3.6.12 default from 2016. EKF3 on the
same firmware has stricter initialisation checks and a separate yaw-source
startup path. That is a reason to test it, not a result.
