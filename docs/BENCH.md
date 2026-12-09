# Bench procedure: first run with the actuation guard live

**Status: Stages 1–3 performed 2026-12-04.** The Pixhawk panel, the law
and the guard have all run on the aircraft; Stage 3's four safety questions
are answered (§"Stage 3 result"). What has not run is anything that moves
an actuator — that needs the plant identified first.

Two things a later reader should not have to rediscover:

- **The header above was wrong for five days.** It said "not yet performed"
  while this same file recorded Stage 3 as performed below. A stale status is
  worse than no status: it makes the whole file untrustworthy.
- **Re-running Stage 3 is not progress.** `actuation_guard.h` and
  `flight_policy.h` have not changed since 2026-12-04 (`git log 2cb54be`), so
  repeating the configuration reproduces a known pass. Stage 4 is a _decision_
  about authority, not another bench run.

Do not skip to the last step. Each stage has an observation that must hold
before the next one means anything.

---

## Preconditions

| Requirement                                         | Why                                                                                                                                   |
| --------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| **Propellers removed**                              | Nothing in the stages below should spin a motor, but the guard's output is one `#define` away from doing so                           |
| Transmitter bound, and its failsafe output verified | `PreArm: Check FS_THR_VALUE` must stop blocking; the guard's fail-safe is a _software_ failsafe and needs the radio one underneath it |
| Battery connected, `BATT_MONITOR` configured        | Arming will not complete on USB power alone                                                                                           |
| `MRAC_SHADOW_MODE` still `1`                        | Stages 1–3 never actuate                                                                                                              |

---

## Stage 0 — the law on real data (done 2026-12-09)

Before any of the hardware stages, the law can be checked against a real log
off the aircraft. This is the cheapest evidence in the whole procedure: no
arming, no transmitter, no Pico.

```bash
# the 10 s window is committed; the full source log is not
bash scripts/replay_fixture.sh                       # -> /tmp/replay309.txt
./code/run_mrac_replay.sh /tmp/replay309.txt
```

**Result, 2026-12-09.** Window 725.8--735.8 s of log 00000309, real `GYR2`,
peak 5.8 deg/s at 400 Hz:

| | |
| --- | --- |
| Pico vs reference | u, theta_x, theta_r, xm all **bit-identical** |
| adaptation | theta_x 0 -> +1.918, theta_r 1.0 -> 3.302, u within ±2.02 |
| railed samples | 0 of 3998 |
| zero command | theta_x stays **exactly 0** |

That last row is the ratchet measured rather than argued: the reference law,
given the same 10 s with a zero command, drifts −0.0858 and can only go down.

Two bugs had to be fixed in `code/replay_prepare.py` to get this far, and both
made the tool report "no GYR2 samples" on a log with 3.8 million of them:

1. **The GyrX column index was assumed, not read.** This firmware logs
   `QQfff` = `TimeUS, SampleUS, GyrX, GyrY, GyrZ`; the script used index 1
   (`SampleUS`, microseconds in the millions) as both the value and the
   full-scale guard, so every sample was rejected.
2. **One corrupt record poisoned the timestamp filter.** A record decoding
   `TimeUS` as `1.3e19` made every later sample look non-monotonic and dropped
   2.7 of 3.8 million.

The replay is only as good as the window it is given. A 10 s bench-handling
window proves the arithmetic tracks real motion; it does not exercise the
amplitudes a flight would.

---

## Stage 1 — the panel runs

```bash
cd ~/drone_repos_final
python3 code/pixhawk_panel_signature.py --seconds 30
```

**Must show:** `A:x…, RNG:x…, GMB:x…, M:x…, B:x…` at 1 Hz, and the rotating
`Gp:` / `CMP%u:` / `Mode:` detail at 0.2 Hz.

**Why it matters:** if this fails, the flash did not take and nothing below is
measuring your code.

---

## Stage 2 — the law computes, and is still silent

**Status: performed 2026-12-04. The law runs; the command path is untested.**

The Pico was wired to the Pixhawk on UART1 (GP4 TX → SERIAL4 pin 3, GP5 RX →
SERIAL4 pin 2, GND → pin 6, 5 V **not** connected) and `SERIAL4` was already
configured `PROTOCOL = 2`, `BAUD = 115`. All six `NAMED_VALUE_FLOAT` values
arrived at 10 Hz, 206 samples in 20 s.

What the measurement showed, and why it is not a fault:

| Value     | Reading | Why                                                 |
| --------- | ------- | --------------------------------------------------- |
| `mrac_cm` | 0.00000 | RC7 absent, bench mode off — no command             |
| `mrac_xm` | 0.00000 | the reference model is driven by the command alone  |
| `mrac_tx` | 0.00000 | the regressor is `xm`; at zero it cannot adapt      |
| `mrac_tr` | 1.00001 | the adaptation is alive, acting on a zero regressor |
| `mrac_u`  | 0.00000 | `u = theta_x·rate + theta_r·cmd` = 0                |

With `cmd = 0` the reference model stays pinned and the gain cannot move. That
is the designed behaviour introduced to remove the ratchet (the regressor is
`xm`, not `current_rate`), and the firmware's own comment predicts it: _"with
RC7 sitting centred at 1500 the command is identically 0.0, so xm stays pinned
at 0"_.

The first version of `code/pico_law_watch.py` called this **frozen**, which
was wrong and would have sent someone looking for a bug that is not there. It
now reports **inert** and says why. Seven tests pin the distinction between
inert (no command), still (command, no motion), frozen (command and motion,
no output) and live.

**What is proven:** the Pico runs, its law executes every loop iteration, the
UART to the Pixhawk carries MAVLink both ways, and the published values are
consistent with the law's algebra.

**What is not proven:** that the law tracks a command. That needs a
transmitter that can address RC7, or `-DMRAC_BENCH_TEST_CMD=1`.

### Then the transmitter turned out to have six channels

Binding one produced sticks on ch1-4 and switches on ch5-6, with **ch7 and ch8
static at 1499/1500 and no travel at all**. Toggling every switch on the radio
moved nothing on ch7. The radio has six channels; RC7 does not exist on it, so
no calibration could create it.

That is the situation `MRAC_BENCH_TEST_CMD` was written for, and the bench
build was taken.

### Bench mode: the law runs, and the link does not

With bench mode flashed the law produced everything expected: `cmd` sweeping
±0.6 rad/s, `xm` following it, `theta_x` adapting 1.32-2.13, `theta_r`
2.59-3.56, `u` bounded at ±1.9. But the measured rate stayed at exactly
0.000 on most samples, and the console explained why:

    MRAC: 195434 steps  stale=59466  nan=0

**59,466 stale steps out of 195,434: 30 % of iterations had no fresh input.**
A 20 s measurement put it higher -- 7,626 stale steps, 382 per second against
a 400 Hz loop, i.e. 95 % of iterations.

The cause is a configuration gap, not a firmware fault. This board carries
stream-rate parameters `SR0` through `SR3` and **no `SR4`**, while
`SERIAL4_PROTOCOL = 2` (MAVLink). A MAVLink port with no stream rates sends
heartbeats and almost nothing else, so ATTITUDE arrived roughly once every
2.5 s.

The Pico now asks for what it needs: `mavlink_request_stream()` sends
MAVLink `REQUEST_DATA_STREAM` (66) for `MAV_DATA_STREAM_EXTRA1` at 50 Hz on
startup. The hand-built frame is checked byte for byte against pymavlink in
`tests/test_mavlink_request_stream.py`, including its CRC_EXTRA byte --
an intermediate version had the field order wrong and would have been dropped
silently.

**The fix worked.** After reflashing, tolerant measurement showed ATTITUDE at
\SI{49.2}{Hz} on the link and the stale counter stopped incrementing entirely
(0 new stale steps across 29 console lines). The loop now runs on live input.

### Stage 2 result

|                                         |                                               |
| --------------------------------------- | --------------------------------------------- |
| The law executes at \SI{400}{Hz}        | **yes**                                       |
| Inputs are fresh                        | **yes** — stale stopped incrementing          |
| The reference model follows the command | **yes**, \SI{0.599}{} of \SI{0.6}{rad/s}      |
| The gains adapt                         | **yes**, theta_x 1.33-2.14, theta_r 2.60-3.57 |
| The output is bounded and NaN-free      | **yes**, \|u\| <= 1.99 rad/s, nan=0           |
| **The airframe follows the command**    | **not testable** — it does not move           |

Measured rate spans \SI{0.0022}{rad/s}. Nothing drives the airframe: no motors
are powered, the aircraft is not armed, and the Pico is in shadow mode. That
is the expected bench state, and the observer now reports it as
`static-plant` rather than as a control fault.

---

### The original stage description

With the Pico on the link:

```
MRAC_SHADOW_MODE = 1
```

Watch the Pico's 1 Hz console line. It reports `steps`, `nan`, `stale` and the
last `u`, `theta_x`, `theta_r`.

**Must hold:**

- `nan` stays 0 over several minutes
- `stale` stays 0 while ATTITUDE is arriving at 50 Hz
- `u` moves when the aircraft is rotated by hand, and returns to ~0 when still

**Why:** this is the first evidence the law responds to real motion since the
panel started running. The replay proved the arithmetic; this proves the
plumbing.

---

## Motor test: the test order is not the servo number

Measured 2026-12-09 on the aircraft. Record this before running the test,
because the result looks wrong when it is right.

`MAV_CMD_DO_MOTOR_TEST` takes a **test order**, and `AP_MotorsMatrix::output_test()`
(`AP_MotorsMatrix.cpp:291`) matches it against `_test_order[i]`, which is **not**
the servo output index. For `QUAD` / `X` (`AP_MotorsMatrix.cpp:381-385`):

```c
add_motor(MOT_1,   45°, CCW, test_order 1);
add_motor(MOT_2, -135°, CCW, test_order 3);   // NOT 2
add_motor(MOT_3,  -45°, CW,  test_order 4);   // NOT 3
add_motor(MOT_4,  135°, CW,  test_order 2);   // NOT 4
```

So a correctly wired aircraft returns:

| Command test-order | Servo that rises |
| --- | --- |
| 1 | **1** |
| 2 | **4** |
| 3 | **2** |
| 4 | **3** |

Measured, twice, before and after a mistaken rewire:

```
test-order 1 -> [1]     test-order 3 -> [2]
test-order 2 -> [4]     test-order 4 -> [3]
```

**This was misdiagnosed once.** Comparing the test order against the servo
number, it looked like outputs 2/3/4 were permuted, and three ESC signal wires
were moved. They had been correct. The rewire was undone and the same four
results returned — which is what proved the restore. The order of operations
that would have avoided it: **read the mixer table first, run the test second,
interpret third.**

Two further traps in the same test:

- **Below `MOT_SPIN_MIN` nothing spins.** At \SI{8}{\percent} the output is
  \SI{1080}{\micro\second}, under both `MOT_SPIN_MIN` (\SI{1120}{}) and
  `MOT_SPIN_ARM` (\SI{1100}{}). A run at 8 % reports "starting/finished motor
  test" for all four and demonstrates nothing. Use \SI{20}{\percent}
  (\SI{1200}{\micro\second}) to see motion.
- **The disarm must be in the same step as the arm.** A helper that arms and
  disarms at the end leaves the aircraft spinning at `MOT_SPIN_ARM` if it
  throws in between. That happened twice on this bench.

What the test does **not** show is rotation direction. That is visual: motor 1
and 3 one way, 2 and 4 the other (X frame, see `tab:` in the hardware chapter).

---

## Motor chain: verified 2026-12-09

Final state, each motor run alone at \SI{14}{\percent} and confirmed twice --
once by which servo output rose, once by looking at the aircraft:

| command | servo | corner | direction |
| --- | --- | --- | --- |
| M1 | 1 | B front right | CCW |
| M2 | 2 | C rear left | CCW |
| M3 | 3 | A front left | CW |
| M4 | 4 | D rear right | CW |

`SERVO1..4_FUNCTION = 33, 34, 35, 36` -- stock values; no remap was needed.
Diagonal pairs counter-rotate (M3/M1 opposite, M2/M4 opposite), which is the
X-frame signature.

**The bench helper left the aircraft armed twice.** It armed at the start of
each run and disarmed once at the end, so an exception or a slow read in
between left it running at `MOT_SPIN_ARM`. Fixed by looping the disarm until a
readback confirms `armed == False` before reporting. Same rule as elsewhere in
this file, learned the hard way: **never arm without a confirmed disarm in the
same step.**

---

## The angle convention: calibrate it, do not reason about it

The X-frame table gives angles, not corners, and reading the corners out of
those angles went wrong twice in one session. Calibrate the formula on the
**PLUS** frame first, where the source is unambiguous
(`AP_MotorsMatrix.cpp:375-378`: MOT_1 at 90, MOT_2 at -90, MOT_3 at 0,
MOT_4 at 180):

```c
_roll_factor  = cosf(radians(angle + 90));
_pitch_factor = cosf(radians(angle));
```

| factor | sign | means |
| --- | --- | --- |
| roll | negative | **right** side |
| roll | positive | left side |
| pitch | positive | **front** |
| pitch | negative | rear |

Applied to X (`45, -135, -45, 135`):

| motor | angle | corner | yaw | test-order |
| --- | --- | --- | --- | --- |
| M1 | 45 | **front right** | CCW | 1 |
| M2 | -135 | **rear left** | CCW | 3 |
| M3 | -45 | **front left** | CW | 4 |
| M4 | 135 | **rear right** | CW | 2 |

So the stock `SERVO1..4_FUNCTION = 33, 34, 35, 36` is correct. A session that
"fixed" this to 33, 35, 36, 34 had M2 and M4 swapped in its head and would have
put rear-left drive on the rear-right arm.

---

## Motor rotation: direction comes from the yaw factor

Measured 2026-12-09, props off, each motor spun alone at \SI{14}{\percent}
(\SI{1140}{\micro\second}, above `MOT_SPIN_MIN` = \SI{1120}{}) for 10 s.

The expected direction is **not** a convention you can assume or recall; it is
the `YAW_FACTOR` argument in the frame table (`AP_MotorsMatrix.cpp:381-385`):

| motor | position | spins | test-order | servo |
| --- | --- | --- | --- | --- |
| M1 | front right | **CCW** | 1 | 1 |
| M2 | rear right | **CCW** | 3 | 2 |
| M3 | rear left | **CW** | 4 | 3 |
| M4 | front left | **CW** | 2 | 4 |

**This table was published backwards once.** A first version had 1/2 clockwise
and 3/4 counter-clockwise, and M1's wires were nearly swapped on the strength
of it. The source reads `add_motor(AP_MOTORS_MOT_1, 45, YAW_FACTOR_CCW, 1)` --
motor 1 yaws counter-clockwise, so it spins counter-clockwise. Read the table
out of the source rather than from a frame diagram.

### What the run established, and what it did not

All four measured directions agreed with the table above, so the wiring is
correct and nothing was changed. The **corner** reports did not all agree:
servos 2 and 4 were both described as "rear right", which two different outputs
cannot be. Rotation direction is unambiguous -- a motor turns one way or the
other -- while left/right naming is not, so the directions resolved it: CCW is
M2 (rear right), CW is M3 (rear left).

The honest limit: **the four corners were confirmed by hand, not measured.**
A wiring swap between two motors of the same direction would not show up in
this test at all. The check that would catch it is the mixer-consistency check
below.

---

## A test that would catch a swapped pair (not yet done)

Direction alone cannot detect two motors of the same direction being
interchanged. The input that does is a **yaw command**: spin all four together
and command yaw; the two CW motors must speed up while the two CCW motors slow
down. A swapped pair produces yaw in the wrong sense.

Not run here because it needs all four ESCs live at once and is the closest
this bench procedure comes to a flight configuration.

---

## Stage 3 — the guard observes without acting

The guard is already in the loop with `MRAC_SHADOW_MODE 1`, so `gin.armed` is
false and it will report **DISARMED** in every step. That is correct, and it is
also why this stage cannot yet test the interesting transitions.

To exercise them without actuation, set `MRAC_SHADOW_MODE` to `1` but change
one line in `main.cpp`:

```cpp
gin.armed = true;   // TEMPORARY: exercise the guard, transmit nothing
```

and rebuild the Pico. The guard will now walk DISARMED → WARMING → ACTIVE and
clamp `u` at the authority limit. **Nothing is transmitted**, because the
`#else` branch that would send it still contains only a TODO.

**Must hold:**

- after 1 s of warm-up, state becomes ACTIVE
- `gated.u` never exceeds 0.05 rad/s in the log
- pulling the UART cable produces FAILSAFE within 250 ms and `gated.u` = 0
- reconnecting returns to WARMING, then ACTIVE, with authority ramping from 0

**This is the stage that actually tests Chapter 29's four questions on the
aircraft**, and it is the stage that cannot be done without the board.

---

## Stage 4 — decide

Only after stage 3 holds is it meaningful to discuss transmitting. The
questions still needing answers:

| Question        | Current default           | Change it in           |
| --------------- | ------------------------- | ---------------------- |
| Timeout         | 250 ms                    | `code/flight_policy.h` |
| Authority limit | 0.05 rad/s (8.3 % of 0.6) | `code/flight_policy.h` |
| Warm-up         | 1 s                       | `code/flight_policy.h` |
| Ramp            | 1 s to full               | `code/flight_policy.h` |

`make test` re-checks the policy against the aircraft's command scale, so a
number that is no longer defensible fails a test rather than passing review.

---

## What is still missing after all four stages

The plan in Chapter 29 has five steps, and this procedure covers the first
three. Two remain, and neither is code:

1. **The plant is still unidentified.** `A_m = 166.6 rad/s` is 26 Hz, faster
   than the airframe. Authority added to a law tuned against a guess compounds
   one unknown with another.
2. **No controller has flown.** The panel runs; the controller has never been
   in the loop.

A bench run with the guard live is progress, not a green light.

---

## Stage 4 — the transmit path, built but not armed

`SET_ATTITUDE_TARGET` is the message that would carry the Pico's output, and
it is now implemented and verified — but it cannot fire by accident.

### What exists

| Piece                      | Where                                   | State                                                |
| -------------------------- | --------------------------------------- | ---------------------------------------------------- |
| `mavlink_send_roll_rate()` | `code/mavlink_uart.cpp`                 | built, frame checked byte for byte against pymavlink |
| `MRAC_TRANSMIT_ENABLED`    | `code/main.cpp` line 76                 | **0**                                                |
| `MRAC_SHADOW_MODE`         | `code/main.cpp` line 55                 | **1**                                                |
| the call site              | `mrac_task`, on `gated.state == ACTIVE` | preprocessed out while either flag is off            |

With both defaults as they are, the sender is not even linked into the
firmware — confirmed by `nm`: `mavlink_send_roll_rate` is absent from both the
flight and bench images. The code is present in the source and tested; it does
not exist in the binary until a deliberate change is made.

### Why rate-only, not attitude

`type_mask = 254` (0b11111110) leaves **bit 0, body_roll_rate** as the only
honoured field. Attitude, pitch rate, yaw rate and thrust are all masked out.

That is what the guard was built for: a bounded _increment_ on top of the
autopilot's own attitude loop, not a takeover. Sending a quaternion would mean
the Pico computing attitude — a much larger step that the thesis does not
propose and the estimator does not support.

`thrust` is masked out rather than set to a value. This node never commands
thrust.

### The three things that must be true before the flags change

1. **A transmitter that can address a control channel.** The one on the bench
   has six; the Pico's intended channel is RC7, which it does not have. Without
   a real radio failsafe underneath, the Pico's failsafe is the only one.
2. **The four numbers in `code/flight_policy.h` agreed**, not merely defaulted.
3. **Stage 3 performed**: the guard driven through DISARMED / WARMING / ACTIVE
   / FAILSAFE with actuation still off, watching that authority ramps,
   clamps, and drops to zero on link loss.

### What enabling it would not fix

The aircraft still has no controller on it (c25): the Pixhawk runs the
read-only panel. A Pixhawk that is not executing its own control law cannot
accept a rate target meaningfully, so `SET_ATTITUDE_TARGET` from the Pico would
be a message no loop acts on. The controller has to be loaded first.

---

## Stage 3 in practice: how to induce link loss

The guard's FAILSAFE claim is that it drops authority to exactly zero within
250 ms of the link going quiet. Three attempts to test that on the aircraft
failed, and the reason is worth recording because it is not obvious:

| Method tried                                     | Why it failed                                                            |
| ------------------------------------------------ | ------------------------------------------------------------------------ |
| Pull the Pico-to-Pixhawk UART, Pico on BEC + USB | two 5 V sources on one rail; the Pico browned out                        |
| Pull the UART, Pico on USB only                  | the USB cable also powered the Pico, so the observer died with the fault |
| `REQUEST_DATA_STREAM` from the laptop            | stops the stream on the _USB_ link, not on SERIAL4                       |

Every one removed the evidence along with the fault. The guard was behaving
correctly throughout; the test method was wrong.

### The method that works

Stop the data, not the power. With `MRAC_BENCH_GUARD=1` the Pico accepts two
characters on its console:

| Key | Effect                                                                       |
| --- | ---------------------------------------------------------------------------- |
| `s` | `mavlink_stop_stream(10)` — stop the ATTITUDE feed the Pico itself requested |
| `r` | `mavlink_request_stream(10, 50)` — resume it                                 |

This is a better test than unplugging. A pulled cable is a _power_ fault as
well as a link fault; `s` induces only the link fault, which is what the guard
claims to handle, and the Pico stays powered and readable.

### Procedure

```bash
# flash the guard build
./code/build_pico.sh --guard --flash

# watch the console; press s when you want the fault
python3 - <<'EOF'
import serial, time
s = serial.Serial('/dev/ttyACM1', 115200, timeout=1)
t0 = time.time(); last = None
while time.time() - t0 < 60:
    line = s.readline().decode('ascii', 'replace').strip()
    if 'GUARD' in line:
        st = line.split('state=')[1].split()[0]
        if st != last:
            print(f"{time.time()-t0:5.1f}s  {line}")
            last = st
EOF
```

Expected, in order:

```
GUARD: state=ACTIVE   auth=+0.0500 u=+0.0500          <- normal
   (press s)
GUARD: state=FAILSAFE auth=+0.0000 u=+0.0000          <- within 250 ms
   (press r)
GUARD: state=WARMING  auth=+0.0000 u=+0.0000          <- authority starts from zero
GUARD: state=ACTIVE   auth=+0.0004 u=...              <- ramps back, does not jump
```

The two properties to check are **the drop is immediate** (within 250 ms) and
**the recovery ramps** rather than stepping back to full authority.

### Stage 3 result — performed 2026-12-04

The bench command worked on the first attempt. Observed on the aircraft, with
transmit still disabled:

| Transition             | Observed                                                  |
| ---------------------- | --------------------------------------------------------- |
| `ACTIVE auth=+0.0500`  | baseline, authority at the policy limit                   |
| press `s` → `FAILSAFE` | within one console line                                   |
| authority in failsafe  | **exactly `+0.0000`**                                     |
| output in failsafe     | **exactly `+0.0000`**                                     |
| `failsafe_steps`       | climbing steadily while the stream was stopped            |
| press `r` → `WARMING`  | authority starts from zero                                |
| ramp                   | `auth=+0.0019` after \SI{1}{s}, `+0.0500` after \SI{2}{s} |
| back to `ACTIVE`       | at the limit, `failsafe_steps` frozen                     |

The recovery is the part worth keeping: authority did not step back to full.
It returned at \SI{0.0019}{} and took two seconds to reach the limit, which is
the \SI{1}{s} ramp in \texttt{flight\_policy.h} plus the \SI{1}{s} warm-up.

**All four questions of Chapter 29 are now demonstrated on the aircraft:**

1. link loss drops authority to exactly zero
2. the guard requests nothing while not in control (disarmed / warming)
3. the output is a bounded increment -- clamped from \SI{1.9}{rad/s} to
   \SI{0.05}{rad/s} throughout
4. authority ramps to a small limit and stops there

What remains untested is unchanged and physical: whether an aircraft that can
move follows the command. That needs Step 2 (arming) and Step 4 (the plant),
in that order.
