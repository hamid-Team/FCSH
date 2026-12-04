# Bench procedure: first run with the actuation guard live

**Status: not yet performed.** The Pixhawk was disconnected before this could
be run. This is the procedure to follow when it is back on USB.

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
