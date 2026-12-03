# The document

`thesis_unified.pdf` — 316 pages, 41 chapters in 8 parts, 5 appendices.

## What it contains

| Part | Chapters | Subject                                                     |
| ---- | -------- | ----------------------------------------------------------- |
| I    | 1–3      | Foundations: the physical limits of a small quadrotor       |
| II   | 4–9      | Vehicle: propulsion, power, LiDAR, gimbal, parameter audit  |
| III  | 10–18    | Flight stack: estimation, the `UserCode` panel, boot, ROS 2 |
| IV   | 19–26    | Architecture: golden reference, Pi Zero, HIL, the Pico      |
| V    | 22, 24   | Custom control: sampling, the rate bug, parity              |
| VI   | 27–30    | Link and limits: radio and telemetry, SERIAL2, open work    |
| VII  | 31–36    | The three implementations: Pico, STM32, Pixhawk, PCB        |
| VIII | 37–41    | Evaluation and conclusions                                  |

Appendices: **A** reproduction · **B** the ArduPilot gyro-to-parameter
pipeline, traced in 3.6.12 · **C** background — the theory the chapters assume
(19 sections) · **D** the repository: how it is made, built from a clone,
tested and committed · **E** errata (c1–c23) · **F** the LTE stack as
configured.

## Why it is structured this way

Every chapter is an implementation chapter and every theory chapter exists to
support one. Appendix C is the background those theory chapters assume; Appendix
B is the firmware evidence; Appendix D is every statement since retracted.

Nothing is deleted. A claim that was later found wrong stays where it was, in a
numbered `corrected` box, with the correction beside it.

## Building

```bash
make thesis                 # from the repository root
```

or, by hand:

```bash
cd sources
latexmk -lualatex thesis_unified.tex
```

**LuaLaTeX only.** pdfLaTeX exceeds its main memory on the full source appendix.

## The sources

| File                                    | What                                             |
| --------------------------------------- | ------------------------------------------------ |
| `sources/thesis_unified.tex`            | master: preamble, part structure, `\input` order |
| `sources/ch_unified_*.tex`              | the implementation chapters                      |
| `sources/ch_theory_*.tex`               | the seven theory chapters                        |
| `sources/ch_app_pipeline.tex`           | Appendix B                                       |
| `sources/ch_app_background.tex`         | Appendix C                                       |
| `sources/ch_unified_19_conclusions.tex` | conclusions + Appendix A, D, E                   |
| `sources/refs.bib`                      | 35 entries, all cited                            |
| `sources/code` → `../../code`           | symlink: the thesis reads the same code          |
| `sources/data` → `../../data`           | symlink: the thesis plots the same data          |
| `figures/`                              | diagrams (`*.puml` + `*.png`) and photos         |

The two symlinks are deliberate: the document and the repository cannot drift,
because the thesis includes the very files that are committed.

## Checking the build

```bash
make check
```

Expected: `thesis_unified.pdf is the current, clean build.`
