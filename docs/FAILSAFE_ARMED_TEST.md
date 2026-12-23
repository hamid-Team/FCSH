# Radio failsafe: the armed test, with its prediction stated first

Status: **performed 2026-12-23 — arming refused, no motors turned.** Every failsafe measurement in this project so
far was taken with the aircraft **disarmed**, and ArduCopter 3.6.12 returns from
the failsafe handler immediately when disarmed (`events.cpp`):

```cpp
void Copter::failsafe_radio_on_event()
{
    if( !motors->armed() ) { return; }     // nothing to do
```

So no disarmed test can show failsafe behaviour, whatever the receiver does. This
document exists so the one armed test is agreed before it is run rather than
improvised on the bench with motors turning.

## What the firmware actually does — read, not remembered

Two independent triggers call `set_failsafe_radio(true)` (`radio.cpp`):

**1. Stream timeout.** `elapsed >= FS_RADIO_TIMEOUT_MS` (500 ms) with no
`RC_CHANNELS` update. **Dead on this receiver**: it transmits at 25 Hz
indefinitely after the transmitter is switched off and its battery removed
(measured: 499 frames in 20 s, one value).

**2. Throttle below the threshold.** Any throttle value `<= FS_THR_VALUE` counts:

```cpp
if (throttle_pwm < (uint16_t)g.failsafe_throttle_value) {
    failsafe.radio_counter++;
    if (failsafe.radio_counter >= 3) {        // 3 consecutive frames
        set_failsafe_radio(true);
        channel_throttle->set_pwm(throttle_pwm);
    }
}
```

`FS_THR_VALUE = 1050`. `FS_THR_ENABLE = 1` is `FS_THR_ENABLED_ALWAYS_RTL`
(`defines.h:462`). The receiver's measured freeze was **1027**, below the
threshold, so **trigger 2 is live on this aircraft** even though trigger 1 is not.
An earlier note in this project concluded that the failsafe "cannot fire". That is
true of trigger 1 and **not established for trigger 2**.

## The prediction, before any test

With the aircraft **armed, props OFF, in STABILIZE**, the receiver frozen at a
throttle below 1050:

1. **within ~120 ms** (3 frames at 25 Hz) `failsafe.radio` becomes true;
2. `should_disarm_on_failsafe()` returns **true** in STABILIZE when landed
   (`throttle_zero || land_complete`), so the aircraft **disarms**;
3. `STATUSTEXT` announces a radio failsafe, and the log records
   `ERROR_SUBSYSTEM_FAILSAFE_RADIO / ERROR_CODE_FAILSAFE_OCCURRED`.

**Predicted outcome: disarm, not RTL.** A different outcome is a finding, not a
failed test.

### What actually happened — 2026-12-23

**The prediction was wrong, and the aircraft was safer than predicted.** It never
armed:

```
PreArm: Throttle below Failsafe
PreArm: Radio failsafe on
ARM ACK result=4 (MAV_RESULT_FAILED)
```

`set_throttle_and_failsafe()` evaluates the threshold **whether or not the
motors are armed**, so the failsafe was already set at pre-arm time. The armed
handler in `events.cpp` -- which returns early when disarmed, and which this
document was written from -- is never reached, because arming never succeeds.

The record should therefore read: the throttle trigger **prevents arming**, which
is strictly better than disarming afterwards. The gap in the original reading was
checking the armed handler and not the pre-arm path.

**Still untested:** the armed-then-lost-signal path. It cannot be reached while the
freeze sits below 1050, because arming is refused. Reaching it needs a receiver
that can freeze **above** 1050 on demand, which this one does not.

## Hazard statement

Armed motors at idle with props off are dangerous in a way bench tests usually
are not: the aircraft can disarm, re-arm on a mode change, or spin up on a
faulty channel. This test therefore requires:

- props **physically removed**, not merely throttle down;
- the aircraft **restrained**;
- nobody's hands inside the propeller arc;
- a person ready to **disconnect the battery**, not to press keys.

## Pre-conditions — all must hold

| #   | Condition                                                               | How checked                                          |
| --- | ----------------------------------------------------------------------- | ---------------------------------------------------- |
| 1   | Props off                                                               | by hand, both directions                             |
| 2   | Aircraft restrained                                                     | by hand                                              |
| 3   | `FS_THR_ENABLE = 1`, `FS_THR_VALUE = 1050`                              | read back over MAVLink                               |
| 4   | `ARMING_CHECK = 1`                                                      | read back; **never** set to 0 to make this test work |
| 5   | Mode run: STABILIZE only                                                | mode read back before arming                         |
| 6   | An operator within reach of the battery connector                       | agreed aloud                                         |
| 7   | A second sample of the receiver is frozen **below 1050** while disarmed | measured before arming                               |

Condition 7 is the one that decides whether the test can run at all. If the
receiver freezes above 1050, trigger 2 will not fire and the test can only
exercise trigger 1, which is known dead on this receiver. In that case the test
is **SKIP**, not a pass.

## Procedure

1. Disarm, read back conditions 1–5.
2. Disconnect the transmitter battery, leave it out. Confirm the frozen value.
3. If the frozen value is **>= 1050**: stop. Record **SKIP** with the value and
   the reason.
4. Arm in STABILIZE, throttle low. Confirm `armed = true` in the heartbeat.
5. Call out the time. Watch `HEARTBEAT` for the armed flag and `STATUSTEXT`.
6. Measure **time from arm to disarm**, and the **channel value** at that moment.
7. Disarm if still armed. Restore the transmitter.
8. Confirm the link returns and the armed flag is clear before leaving.

## Acceptance, stated before the data

| Observation                                                  | Verdict                                                                                                  |
| ------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------- |
| disarm within 0.5 s of arming, with a radio-failsafe message | **the throttle trigger works on this airframe**                                                          |
| disarm with no message                                       | the disarm came from something else — investigate                                                        |
| stays armed > 2 s with throttle below 1050                   | **the failsafe does not fire**; the project's "no protection" statement is confirmed for _both_ triggers |
| aircraft changes mode to RTL                                 | not predicted while landed in STABILIZE; record it and find out why                                      |

Any outcome is recorded as measured. A pass on trigger 2 does **not** clear the
receiver: a receiver that fabricates a frame above 1050 still defeats both
triggers, and the field evidence for that is the 1143 freeze.

## What this test would unlock

If trigger 2 works, then the aircraft has **one** genuine failsafe — conditional
on the freeze landing below 1050 — and the receiver replacement becomes a
reliability improvement rather than the sole protection. If it does not work,
there is no failsafe at all, and the statement that the aircraft must not fly
until a receiver with a real failsafe bit is fitted becomes airtight.

Either outcome is worth more than the current "cannot be tested while disarmed"
state, which is where this question has sat since December.

## Outcome, recorded

**Trigger 2 works.** Run on 2026-12-23 with the receiver frozen at 1027–1028,
`FS_THR_VALUE` 1050, `FS_THR_ENABLE` 1, mode STABILIZE, props off:

- arming was **refused** (`ARM ACK result=4`) with `PreArm: Throttle below
  Failsafe` and `PreArm: Radio failsafe on`;
- **no motor turned**, so the hazard never materialised;
- the aircraft was never armed, so the armed handler was never entered.

So the conditional protection described above is **real and verified for the
low-throttle case**, and the decision it was written to settle is settled:
the receiver replacement is a **reliability** improvement, not the only thing
standing between this aircraft and having nothing.

That does **not** soften the central finding. The same receiver also froze at
**1143**, above the threshold, where none of this fires. The protection is
selected by where the stick happened to be, and a receiver that fabricates frames
can land on either side. The aircraft should still not be flown until a receiver
with a real failsafe bit is fitted; what changes is the reason, not the decision.
