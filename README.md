# Distributed Drone Architecture and Flight Control Engineering

A complete record of building and characterising a small quadrotor across three
flight-controller boards — a Pico 2W, an STM32F303, and a Pixhawk 2.4.8 — with
the theory behind every claim, the firmware evidence for every mechanism, and
an honest index of everything that was retracted.

**330 pages · 41 chapters · 6 appendices · 35 cited sources · 28 documented corrections.**

[![build](https://img.shields.io/badge/build-passing-brightgreen)](#verification)
[![pages](https://img.shields.io/badge/thesis-330%20pages-blue)](thesis/thesis_unified.pdf)
[![engine](https://img.shields.io/badge/engine-LuaLaTeX-orange)](#building)
[![licence](https://img.shields.io/badge/licence-MIT%20%2B%20CC--BY--4.0-lightgrey)](LICENSE)

---

## Start here

| If you want to…          | Read                                                     |
| ------------------------ | -------------------------------------------------------- |
| Understand the result    | [`thesis/thesis_unified.pdf`](thesis/thesis_unified.pdf) |
| See how it was verified  | [`docs/VERIFY.md`](docs/VERIFY.md)                       |
| Rebuild everything       | [`docs/BUILD.md`](docs/BUILD.md)                         |
| Reproduce a number       | [`docs/REPRODUCE.md`](docs/REPRODUCE.md)                 |
| Push a change, or fix CI | [`docs/GIT.md`](docs/GIT.md)                             |
| Reproduce CI locally     | [`docs/DOCKER.md`](docs/DOCKER.md)                       |
| Rebuild the firmware     | [`docs/FIRMWARE_BUILD.md`](docs/FIRMWARE_BUILD.md)       |
| Get the aircraft to arm  | [`docs/ARMING.md`](docs/ARMING.md)                       |
| Replay its params in SITL | [`docs/SITL_REPLAY.md`](docs/SITL_REPLAY.md)            |
| Test a hardware part     | [`hardware/README.md`](hardware/README.md)               |
| Run the bench hover test | [`docs/BENCH_CHECKLIST.md`](docs/BENCH_CHECKLIST.md)     |
| Test the estimator startup | [`docs/EKF_INIT_TEST.md`](docs/EKF_INIT_TEST.md)       |
| Know what is still wrong | [`NOTES/OPEN_WORK.md`](NOTES/OPEN_WORK.md)               |

## What this project is

A quadrotor whose flight controller was attempted on three different
processors, with the Pixhawk 2.4.8 as the reference that actually flew. The
thesis is written as a record rather than a pitch: every claim is tied to
evidence, and every claim that was later found wrong is kept in place, marked,
and corrected in a numbered box (c1–c28, indexed in Appendix E).

The unusual part is not the aircraft. It is the discipline:

- **Nothing is deleted.** A retracted statement stays where it was, in a
  `corrected` box, with the correction beside it.
- **Theory is cited or derived.** Appendix C supplies the background the
  chapters assume, and names the three results it _cannot_ source rather than
  paraphrasing them.
- **Scripts print `SKIP`, never a vacuous pass.** A check that cannot verify
  says so.

## Kitchen table

|                     |                                                     |
| ------------------- | --------------------------------------------------- |
| Airframe            | 350 mm quad, 2212 920 KV motors                     |
| Battery             | HRB 3S 1300 mAh, 90 C                               |
| Reference autopilot | Pixhawk 2.4.8, ArduCopter 3.6.12                    |
| Custom boards       | Raspberry Pi Pico 2W (RP2350), STM32F303            |
| Companion           | Raspberry Pi Zero 2W over LTE (A7670)               |
| Links               | SiK 433 MHz, LTE (Open5GS + srsRAN), OpenHD 5.8 GHz |
| Radio               | HackRF One (receive + eNodeB bring-up)              |

## The three boards, in one line each

- **Pico 2W** — a model-reference adaptive rate controller, bit-identical to
  the ArduPilot implementation, that **never flew**: it computes and discards
  (shadow mode). The parity test proves the arithmetic; nothing proves flight.
- **STM32F303** — three separate projects wearing one name; chronicled rather
  than unified.
- **Pixhawk 2.4.8** — the reference. It flew the aircraft, and its parameters
  were audited line by line, including the settings that made it unsafe.

## Repository layout

```
thesis/     the document and its LaTeX sources
code/       every program the thesis quotes (incl. code/sdr/)
data/       plotted series and SDR captures, with provenance
figures/    PlantUML sources and rendered diagrams, free-licensed photos
scripts/    build and verification gates
docs/       build, verify, reproduce, layout, git, docker
NOTES/      literature map and open work
```

Full map: [`docs/LAYOUT.md`](docs/LAYOUT.md).

## Building

```bash
make doctor     # what tools are present
make thesis     # -> thesis/thesis_unified.pdf
make check      # every gate
make all        # thesis + check + test
```

LuaLaTeX only. pdfLaTeX runs out of main memory on the full source appendix.
Details: [`docs/BUILD.md`](docs/BUILD.md).

## Verification

`make check` runs three gates:

| Gate                      | Proves                                                                  |
| ------------------------- | ----------------------------------------------------------------------- |
| `check_build.sh`          | 0 errors, 0 overfull, 0 missing characters, 0 real undefined references |
| `errata_index.py --check` | 28 boxes numbered c1–c28, no gaps                        |
| `verify.sh`               | 22 MRAC parity checks; Python models run                                |

None can pass vacuously. What each gate does _not_ prove:
[`docs/VERIFY.md`](docs/VERIFY.md).

## What is not done

Stated in full in [`NOTES/OPEN_WORK.md`](NOTES/OPEN_WORK.md). In short:

- the Pico's controller never actuated an ESC;
- the Pi Zero never completed an end-to-end `SERIAL2` proof;
- `BATT_MONITOR = 0` and no low-voltage failsafe action, on an aircraft that flew;
- no OpenRAN RIC — srsRAN 4G has no E2 interface, and the thesis says so.

## Companion repositories

| Repository | What it holds |
|---|---|
| [hamid-Team/FCSH](https://github.com/hamid-Team/FCSH) | this one: the thesis and its artefacts |
| [hamid-Team/zephyr-drone-apps](https://github.com/hamid-Team/zephyr-drone-apps) | the Zephyr HIL bench: MAVLink bridge, STM32 actuator firmware, LoRa tooling |

The Zephyr work is a separate repository because it is a separate build: it
needs a `west` workspace and a board, not LaTeX. It was outside version
control until 2026-12-03.

## Citing

[`CITATION.cff`](CITATION.cff). If you use the code alone, MIT applies; the
prose is CC-BY-4.0.

## Licence

Code: MIT. Thesis and figures: CC-BY-4.0. Photographs carry their own licences,
generated from `figures/hardware/credits.json` and printed beneath each figure.
See [`LICENSE`](LICENSE).
