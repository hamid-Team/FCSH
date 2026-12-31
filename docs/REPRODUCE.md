# Reproducing each claim

Every quantitative claim in the thesis maps to a file you can regenerate. This
is that map. Where a claim cannot be regenerated here, it says so.

## Propulsion and power

| Claim | Regenerate with | Data |
|---|---|---|
| Hover thrust, figure of merit, power ledger | `python3 code/hover_analysis.py` | — |
| Motor mixing and ESC output | `python3 code/motor_mixing.py` | — |
| Propulsion sizing | `python3 code/propulsion_sizing.py` | — |
| 6-DOF trajectory, energy over a mission | `python3 code/quadcopter_sim.py` | `data/fig_*.dat` |

## The custom controller

| Claim | Regenerate with | Data |
|---|---|---|
| MRAC parity with the ArduPilot implementation (22 checks) | `bash code/run_mrac_parity.sh` | — |
| Adaptation ratchet, σ and rail time | `python3 code/replay_prepare.py` | `data/fig_sigma*.dat`, `data/fig_rail_time.dat` |
| Replay of log 247 (25 548 samples) | `python3 code/replay_prepare.py` | `data/fig_replay.dat` |

## Links

| Claim | Regenerate with | Data |
|---|---|---|
| Band 3 spectrum, 1840 MHz carrier at +24 dB | `python3 code/sdr/band3_sweep.py --backend hackrf` | `data/sdr/band3_20261202_065950.csv` |
| srsRAN cell starts at 1805 MHz on the HackRF | `srsenb enb_hackrf.conf` (Appendix E) | `data/sdr/README.md` |
| Half-duplex: one radio cannot transmit and observe itself | the same session | `data/sdr/README.md` |
| LTE RTT and goodput vs distance | `python3 code/sdr/aerial_ue_bench.py --iface ppp0` | not yet captured (needs a live LTE context) |
| Autonomic manager decisions | `python3 code/sdr/link_manager.py --once` | `mapek.csv` written at run time |

## Parameter transfer to a simulator

| Claim | Regenerate with | Data |
|---|---|---|
| The aircraft's 3.6.12 parameters projected onto 4.6.3 (644 carried, 187 lost) | `python3 tools/param_port.py` | `params/sitl_4.6_from_aircraft.parm` |
| The simulator-side overlay the projection requires (compass slot, ground model, X servo order) | `python3 tools/sitl_launch_param.py -o /tmp/sitl_launch.parm` | written at run time |
| The whole replay, launch command included | `docs/SITL_REPLAY.md` | — |

The projection and the overlay are separate by design: the first is the
aircraft's settings, the second is what the simulator's own hardware requires.
Merging them would hide which values were the aircraft's and which were the
simulator's.

## What cannot be reproduced from this repository

These are stated as gaps rather than hidden:

* **Flight data.** The thesis analyses a recorded flight; the raw log is not
  committed (size and privacy). The *derived* series in `data/` are.
* **The Pico's rate loop flying the aircraft.** It was never connected to an
  ESC. The parity test proves the arithmetic matches; nothing here proves
  flight.
* **Aerial-UE characterisation.** The tool exists (`aerial_ue_bench.py`) but
  the measurement needs a live `ppp0` with an LTE context, which was not
  available when this repository was assembled.
* **OpenRAN E2/RIC.** srsRAN 4G has no E2 interface. The thesis says so; there
  is nothing to reproduce.

## Conventions used in `data/`

* `*.dat` — whitespace-separated columns, no header, described in the chapter
  that plots them.
* `data/sdr/*.csv` — tool-native output, described in `data/sdr/README.md`.
* Every capture file carries its origin in the README beside it, never in a
  comment inside the data.
