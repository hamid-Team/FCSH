# Building ArduCopter 3.6.12 on a modern host

ArduPilot 3.6 dates from 2019. Its build system, its UAVCAN code generator and
its Python helpers all assume Python 2.7 or early Python 3. On a 2024-vintage
host the build fails in **eight** places before it produces a binary, and the
failures are unhelpful — two of them are in the build tool's own error
reporting, so the message the build prints is about the reporter, not the
fault.

This document is the sequence that works, and the artifact that carries it:
`data/pixhawk/ardupilot-3.6-build-fixes-complete.patch`.

Every item below was found by building, not by reading. The patch has been
verified to apply cleanly to an unmodified checkout and the result builds.

---

## What you need

|                |                                                           |
| -------------- | --------------------------------------------------------- |
| ArduPilot tree | `~/references/ardupilot-3.6`, checked out at `Copter-3.6` |
| GCC for ARM    | **7.2.1**, not the system's 13 — see §2                   |
| Python         | any 3.11 or later; the fixes make 3.12 work               |
| Submodules     | `mavlink`, `ChibiOS`, `uavcan`                            |

---

## §1 Submodules first

The 3.6 tree expects submodules that `git clone` does not populate. An
unpopulated submodule is an empty directory, and the first symptom is
`AttributeError: 'NoneType' object has no attribute 'abspath'` during
`configure`, which names neither the module nor the cause.

```bash
cd ~/references/ardupilot-3.6
git submodule update --init --recursive modules/mavlink modules/ChibiOS modules/uavcan
```

Verify — each should report entries, not zero:

```bash
for m in ChibiOS mavlink uavcan; do printf "%-10s %s\n" "$m" "$(ls modules/$m | wc -l)"; done
```

---

## §2 GCC 7, not 13

ArduPilot 3.6 predates GCC 10's stricter newlib headers. With the distribution
GCC 13 the build stops at:

```
/usr/include/newlib/c++/13.2.1/cmath:85:11: error: 'acos' has not been declared in '::'
```

on the first C++ file it compiles. Point the build at the ARM toolchain the
project was written for:

```bash
export PATH=~/gcc-arm-none-eabi-7-2017-q4-major/bin:$PATH
arm-none-eabi-gcc --version | head -1     # must report 7.2.1
```

There is no `--toolchain` flag in 3.6's waf; the `PATH` is the mechanism.

---

## §3 Apply the build fixes

```bash
cd ~/references/ardupilot-3.6
P=~/drone_repos_final/data/pixhawk/ardupilot-3.6-build-fixes-complete.patch

# split it: the superproject part and one part per submodule
python3 - "$P" <<'EOF'
import sys, pathlib, re
text = pathlib.Path(sys.argv[1]).read_text()
parts = re.split(r'\n# ---- submodule (\S+) ----\n', text)
pathlib.Path('/tmp/p_super.patch').write_text(parts[0])
for i in range(1, len(parts), 2):
    name = parts[i].replace('/', '_')
    pathlib.Path(f'/tmp/p_{name}.patch').write_text(parts[i + 1])
EOF

git apply /tmp/p_super.patch
for m in waf uavcan mavlink; do
    git -C modules/$m apply /tmp/p_modules_$m.patch
done
```

### What each part does, and the failure it cures

| File                                            | Change                                            | Without it                                                                                     |
| ----------------------------------------------- | ------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| `modules/waf/waflib/Context.py`                 | `imp` shim via `types.ModuleType`                 | `ModuleNotFoundError: No module named 'imp'`                                                   |
| `modules/waf/waflib/Context.py`                 | `'rU'` → `'r'`                                    | `ValueError: invalid mode: 'rUb'`                                                              |
| `modules/waf/waflib/Utils.py`                   | strip `U` from open modes                         | same                                                                                           |
| `modules/waf/waflib/Node.py`                    | `raise StopIteration` → `return`                  | `RuntimeError: generator raised StopIteration`                                                 |
| `modules/waf/waflib/Task.py`                    | `txt = cmd` → `txt = msg`                         | `NameError: name 'cmd' is not defined` — **the error reporter crashes, hiding the real error** |
| `modules/uavcan/.../transport.py`               | `collections.MutableSequence` → `collections.abc` | `AttributeError: module 'collections' has no attribute 'MutableSequence'`                      |
| `modules/uavcan/.../__init__.py`                | guard `next()` against `StopIteration`            | `DsdlCompilerException: generator raised StopIteration`                                        |
| `modules/mavlink/pymavlink/generator/mavcrc.py` | encode `str` before accumulating                  | `TypeError: unsupported operand type(s) for ^: 'str' and 'int'`                                |
| `ArduCopter/APM_Config.h`                       | uncomment the four `USERHOOK_*` defines           | **the build succeeds and the user code is silently absent**                                    |
| `ArduCopter/UserCode.cpp`                       | six 3.6 API corrections                           | see §4                                                                                         |

The ninth row is the one that matters most and fails silently: every function
in `UserCode.cpp` sits behind an `#ifdef`, and with the defines commented out
the compiler links empty functions. The firmware builds, flashes, reports
`3.6.12` and contains none of your code. That was true of this aircraft until
2026-12-03 (errata c25).

---

## §4 The UserCode API corrections

`UserCode.cpp` was written against a later ArduPilot API. Six symbols do not
exist in 3.6.12:

| Written                           | In 3.6.12                              | Correction                          |
| --------------------------------- | -------------------------------------- | ----------------------------------- |
| `AP_GPS::GPS_OK_FIX_3D_RTK`       | split into `_RTK_FLOAT` / `_RTK_FIXED` | two cases                           |
| `AP_RangeFinder::...`             | the class is `RangeFinder`             | requalify, and `RangeFinder_Status` |
| `compass` inside a free function  | not in scope                           | pass `const Compass &` in           |
| `rng->distance()`                 | `distance_cm()`                        | divide by 100                       |
| `SRV_Channels::get_output_pwm(f)` | returns `bool`, takes an out-parameter | `(void)get_output_pwm(f, value)`    |
| `motors->get_spool_state()`       | `get_desired_spool_state()`            | rename                              |
| `motors->get_throttle_out()`      | absent                                 | omit, or use `get_throttle_hover()` |
| `batt.remaining()`                | `capacity_remaining_pct()`             | rename                              |
| `flightmode->mode_number()`       | `control_mode`                         | use the member                      |

These are the same mismatches errata **c14** records from the other direction:
a panel assuming a newer API cannot compile against 3.6.12.

---

## §5 Configure and build

```bash
export PATH=~/gcc-arm-none-eabi-7-2017-q4-major/bin:$PATH
cd ~/references/ardupilot-3.6
./waf configure --board Pixhawk1
./waf copter
```

Expected:

```
'copter' finished successfully
```

The artifact is `build/Pixhawk1/bin/arducopter.apj`.

### If the build fails

Read the **first** error, not the last. A failure in `uavcangen` or
`mavgen` is a Python problem in a submodule (§3); a failure in `objs/AC_*`
is C++ and most likely GCC (§2); a failure in `bin/arducopter` linking is a
duplicate symbol, usually a stray backup file in `ArduCopter/` being compiled
(named `UserCode_*.cpp` and not a real source — move it out).

---

## §6 Flash over USB

The board must be in the bootloader. `--upload` handles the reset.

```bash
./waf copter --upload
```

Expected:

```
Found board 9,0 bootloader rev 5 ...
Erase  : [====================] 100.0%
Program: [====================] 100.0%
Verify : [====================] 100.0%
```

`Board ID 9` is a Pixhawk 1 (FMUv2). A different number means a different
board and the wrong `--board`.

---

## §7 Verify what you flashed

Do not trust the version string: it reads `3.6.12` for both the stock firmware
and a build with user code. Use a marker that only your code emits.

```bash
cd ~/drone_repos_final
python3 code/pixhawk_panel_signature.py --seconds 30
```

```
running: A:R= seen 26x: the userhooks are compiled in and the panel is executing
```

`A:R=` is the 1 Hz line from `userhook_50Hz()`. If the script reports
`absent`, the hooks are compiled out — go back to §3, ninth row.

### §7.1 The MRAC shadow controller

`ArduCopter/UserCodeShadow.cpp` runs the MRAC rate law at \SI{400}{\hertz} on
the Pixhawk and **reports it without writing to any actuator**, mirroring
`MRAC_SHADOW_MODE 1` in `code/main.cpp` on the Pico. It is called from the
single `userhook_FastLoop()` in `ArduCopter/UserCode.cpp`, so the panel keeps
ownership of the fast loop and there is one definition of the hook.

It is **not** `code/UserCode.cpp`. That file is the thesis's _reference_
implementation and is deliberately the uncorrected law: it uses the measured
rate as the adaptation regressor, which makes `theta_x` a one-way ratchet, and
it has no leak. Chapter 13 keeps it as the comparison baseline for the Pico's
port. What runs on the board is the corrected law from `code/mrac_math.cpp` —
reference state `xm` as the regressor, plus sigma-modification.

The console emits two lines per second:

```
MRAC:u=0.000 e=0.010 tx=0.001 tr=1.000
MRAC:cmd=0.000 rate=0.010 n=400 bad=0
```

Verify it, and note what the check refuses to accept as proof:

```bash
python3 code/pixhawk_mrac_signature.py --seconds 40
```

```
running: MRAC:u= seen 40x, steps 8740 -> 12340 -- the MRAC shadow controller
is executing on the Pixhawk
```

The **step counter must advance**. `MRAC:u=` appearing at all proves the code
is linked; only a rising `n=` proves the fast loop is calling it. The script
also counts non-finite gains (`bad=`): `theta` feeds back into itself, so one
NaN would persist forever and the controller in Chapter 13 would be silently
dead.

Shadow mode is the whole claim. It does not arm, does not fly, and does not
show that the law is stable on this airframe — `A_m = 166.6 rad/s` is still a
guess until `docs/PLANT_ID.md` has been run.

---

## What this procedure cost the first time

| Symptom                                        | Real cause                                           | Time lost                                       |
| ---------------------------------------------- | ---------------------------------------------------- | ----------------------------------------------- |
| `ModuleNotFoundError: imp`                     | Python 3.12 removed it                               | minutes                                         |
| `invalid mode: 'rUb'`                          | 3.11 removed the `U` flag                            | minutes                                         |
| `RuntimeError: generator raised StopIteration` | PEP 479                                              | **hours** — appears in two unrelated generators |
| `NameError: name 'cmd'`                        | waf's reporter is broken; the actual error is hidden | **hours**                                       |
| `'acos' has not been declared in '::'`         | GCC 13 vs newlib                                     | **hours** — looks like a source problem         |
| `'NoneType' object has no attribute 'abspath'` | empty submodule                                      | minutes once known                              |
| Panel absent from a "successful" build         | `USERHOOK_*` commented out                           | **days** — silent, and believed working         |

The last row is why this document exists. Every other failure announces
itself; that one does not.
