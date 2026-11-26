# Distributed Drone Architecture and Flight Control Engineering

The consolidated thesis, its sources, and a tutorial that tells a reader how to
build every topic in it.

    thesis_unified.pdf              215 pages -- read this first
    thesis_unified_tutorial.pdf     build guide, 25 pages
    thesis_unified_tutorial.tex     source of the build guide
    sources/                        thesis LaTeX (build with LuaLaTeX)
    code/                           every program the thesis quotes
    data/                           plotted series, for redrawing figures
    scripts/                        helper scripts for this repository

## Read in this order

1. `thesis_unified.pdf` -- the record of what was done and what it proved.
2. `thesis_unified_tutorial.pdf` -- how to do it again, rung by rung.
3. Appendix B of the thesis (`Errata`) -- before quoting any number.

## Build

LuaLaTeX is required; pdfTeX runs out of main memory on the full source
appendix.

    cd sources && latexmk -lualatex thesis_unified.tex
    latexmk -lualatex thesis_unified_tutorial.tex

If `latexmk` says "Nothing to do" after an edit, run `latexmk -C` first.
That is a stale lock, not a build failure.

## Quick checks

    ./scripts/verify.sh

Compiles and runs the parity test (no hardware needed) and confirms the
repository is internally consistent.

## Safety

Nothing here has been cleared for flight.

- The MRAC controller runs in **shadow mode**: it computes and never
  actuates. It has never commanded the aircraft.
- The recorded Pixhawk configuration is **not safe**: `ARMING_CHECK = 0` and
  `BATT_MONITOR = 0`. Chapter 26, Table 26.3 gives the values to use instead.

## Provenance

Every number in the thesis comes from running the code in `code/` against real
flight data, or from reading it off the physical hardware. Nothing is
illustrative. `code/` is a verbatim copy of the working tree at the time of
writing, with two path fixes to the Mrac scripts so they run from a flat
`code/` directory.

## Licence and attribution

This repository is the author's own work for a university thesis. Third-party
components referenced but not redistributed here: ArduPilot (GPLv3), Zephyr
(Apache 2.0), FreeRTOS (MIT), the Pico SDK (BSD-3), Open5GS and srsRAN (AGPL).
Consult each before reuse.
