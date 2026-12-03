# Changelog

Newest first. Dates are commit dates. The document's page count and chapter
count are stated per release because they change.

---

## 1.2.0 — 2026-12-03

**322 pages · 41 chapters · 6 appendices (A–F) · 35 cited sources · 24 corrections.**

### The replay script could not run, and read the wrong axis

- **c24 added** (`ch_unified_16_picosrc.tex`, errata row in Appendix E).
  `replay_prepare.py` imported its `parse_gyr2` helper from a hard-coded
  `/tmp/opencode` path. That module existed nowhere -- not in the repository,
  not in any archive -- so the script that Appendix A documents could not run.
- **The axis was wrong.** The script read `v[2]` of a `GYR2` record and named
  it `gx`. In `TimeUS, GyrX, GyrY, GyrZ`, index 2 is **pitch**. The replay was
  of pitch while every surrounding sentence said roll. Index is now 1, with a
  test that pins the axis.
- **`parse_gyr2.py` is now part of `code/`**: a reader for the ArduPilot
  DataFlash format (FMT block, records, format-string decoding with the
  scale letters), written to `LogStructure.h` and covered by 18 tests built
  on a synthetic log.
- The `137.4 deg/s` peak quoted in Appendix A is marked **unverified**: it
  cannot be confirmed either way until the replay is regenerated.

### Tests: every module now covered

- 90 → **155 tests**; coverage 46 % → **59 %**; no module is excluded any more.
- New suites: `parse_gyr2` + replay, `golden_ref` (the ratchet laws),
  `quadcopter_sim` (6-DOF plant), `mavlink_bridge_pi` (config and import safety).
- Coverage gate raised to 55 %. `quadcopter_sim` tests are marked `slow`
  because they import numpy/scipy/matplotlib, which are now in the test extra.

## 1.1.0 — 2026-12-02

**321 pages · 41 chapters · 6 appendices (A–F) · 35 cited sources · 23 corrections.**

### Appendix D — the repository

- **New Appendix D** (`app:repository`). Eight sections: why the repository
  exists, its layout, building from a clone, the three gates, testing
  without hardware, committing a change, continuous integration, and what
  the repository does *not* prove. Every transcript in it was taken by
  running the commands on a fresh clone while the appendix was written.
- Errata relettered to **E**, the LTE appendix to **F**. The front matter
  and `thesis/README.md` list all six.
- Title page date moved from November to December 2026.

---

## 1.0.0 — 2026-12-02

**316 pages · 41 chapters · 4 appendices · 35 cited sources · 23 corrections.**

First release of this repository layout. The thesis itself is the result of
37 commits over six days; the significant ones are grouped below.

### SDR and OpenRAN

- **Real SDR captures** (`299f6ae`). A HackRF One produced a Band 3 sweep
  showing an operator carrier at 1840 MHz, +24 dB, stable to 1 dB; srsRAN
  started the project's cell at 1805 MHz on the same radio; and the radio could
  not then be opened for receive, demonstrating the half-duplex limit that
  Appendix C.15 had argued from the specification.
- **Stage 1–3 tooling** (`c9795e1`). Spectrum sweep, GNU Radio flowgraph,
  aerial-UE benchmark, and a MAPE-K autonomic manager that records in every log
  row that it is not a near-RT RIC.
- **Appendix C.17** (`50542db`). What each SDR/OpenRAN path would take and earn,
  citing the two AERPAW papers as the only peer-reviewed precedent.
- **Appendix C.14–C.16** (`d5a6537`). Sampling and quantisation; FDD vs TDD
  and why one HackRF cannot be a cell; OpenRAN stated as planned and not built.

### Appendix C — background theory

- **C.9–C.13** (`b1eedce`). Discretisation, anti-windup, mixer saturation,
  parameter identification, the body frame — each anchored to what ArduPilot
  3.6.12 actually does.
- **C.1 and C.14 index** (`8775926`). A symbol table naming the three genuine
  notation collisions, and a claim-to-equation index.
- **Original seven sections** (`9999a01`). LQR, sensitivity functions,
  rotorcraft theory, the Allan curve, noise as priors, MAPE-K, the cell model.

### Corrections

- **Stale references and double periods** (`7aaae70`). Six of ten rows in the
  D1–D10 table pointed at the wrong chapter; every photo credit ended in `..`.
- **Four defects in Appendix C** (`8775926`). A false "precursor" claim, three
  wrong MAPE-K table rows, a wrong chapter reference, and a loose transfer
  function statement.

### Appendix B — firmware evidence

- **The gyro-to-parameter pipeline** (`9b3505f`). A gyro sample traced through
  filters, INS, loop, PID and mixer, and a parameter write traced back to
  flash, every constant quoted from the 3.6.12 tree.

### Literature

- **Parts VI–VIII** (`22a52f5`, `cf97d77`, `36b1ab6`, `973668b`, `361d861`,
  `f877883`, `75f38df`). The theory insertions that closed the lopsided
  citation balance: the vehicle and control chapters had two and one
  citations respectively.
- **Unsafe citation removed** (`9c8ae87`). `cyb2024` replaced by Shmaliy &
  Zhao (2022).
- **Never-cited entries pruned** (`22a52f5`). `ai2024`, `joseph2018ros`,
  `lee2015mavlink`.

### Structure

- **Retraction boxes numbered c1–c23** (`b1a276a`). Numbered in their headings,
  indexed in the errata appendix, contiguity enforced by a script.
- **Diagrams constrained to the text block** (`1f47404`). This also removed the
  duplicate labels that had made `\ref` ambiguous.

---

## Conventions

- **Page and chapter counts** are measured from the built PDF, never estimated.
- **Every correction** appears as a `corrected` box and in the errata index;
  nothing is silently edited.
- **Every check** either verifies or prints `SKIP`. A gate that cannot run does
  not pass.
