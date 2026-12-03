# Band 3 captures, 2026-12-02

Real captures from a HackRF One (serial 0000000000000000453c64c8262d518f,
firmware 2024.02.1), recorded with `code/sdr/band3_sweep.py`. Indoors, laptop
plus HackRF, no external antenna.

| File                           | When     | eNodeB state                   |
| ------------------------------ | -------- | ------------------------------ |
| `band3_20261202_065950.csv`    | 06:59:50 | not running (baseline)         |
| `band3_20261202_after_enb.csv` | 07:04    | stopped after a failed attempt |

## Setup

|           |                                      |
| --------- | ------------------------------------ |
| Band      | 1805--1880 MHz (LTE Band 3 downlink) |
| Bin width | 97.7 kHz (`-w 100000`)               |
| Gain      | LNA 32 dB, VGA 32 dB                 |
| Location  | indoors                              |

Each row is `date, time, hz_low, hz_high, hz_bin_width, num_samples, dB...`.

## Result 1: the instrument works, and sees another operator's carrier

| Feature                      | Frequency        | Level vs floor   | Stable?                   |
| ---------------------------- | ---------------- | ---------------- | ------------------------- |
| Noise floor (5th percentile) | --               | 0 dB (reference) | --                        |
| Strongest carrier            | **1840.000 MHz** | **+24 dB**       | 1 dB spread over 6 sweeps |
| Band-edge feature            | 1880.000 MHz     | +19 dB           | yes                       |
| Configured cell, EARFCN 1200 | 1805--1810 MHz   | **+5 to +7 dB**  | same as surrounding band  |

The carrier at 1840.000 MHz is steady to 1 dB across the whole capture, which
a noise feature is not: it is a real downlink from some operator, inside the
Band 3 allocation. **It is not this project's cell.**

## Result 2: srsRAN will transmit this project's cell from the HackRF

A configuration matching Appendix E (`dl_earfcn = 1200`, `n_prb = 25`,
`device_name = soapy`, `device_args = driver=hackrf`) was accepted, and the
eNodeB reported:

```
==== eNodeB started ====
Setting frequency: DL=1805.0 MHz, UL=1710.0 MHz for cc_idx=0 nof_prb=25
```

So the cell _can_ be brought up on this hardware, on the configured frequency,
at the configured bandwidth.

## Result 3 -- the finding: one HackRF cannot transmit and observe itself

With the eNodeB running, `hackrf_sweep` failed immediately: the device was held
for transmission and could not be opened for receive. Zero rows were produced.
Stopping the eNodeB restored it at once, and the next sweep succeeded.

This is the practical demonstration of what Appendix C, Section C.15 argues:
the HackRF is half-duplex. A single unit cannot host the cell and measure it,
just as it cannot host an FDD cell.

**Consequence for the thesis:** the comparison the "what would make this a
result" section asked for needs **two radios** -- one transmitting, one
receiving. With one HackRF the only honest statement is that the cell was
configured and started, and the instrument separately works, but the two were
never observed together.

## What these captures do not prove

- **They do not show this project's cell transmitting.** The eNodeB was not
  running for either capture. The absence of a plateau at 1805--1810 MHz in
  `band3_20261202_065950.csv` is consistent with that and says nothing else.
- **They do not characterise a link.** No modem was attached; there is no
  throughput, no latency and no range in these files.
- **They do not show a duplex cell.** Result 3 shows the opposite: one radio
  could not transmit and receive at once, which is why no transmit-and-observe
  capture exists here.
- **They are not calibrated.** Levels are relative to an uncalibrated
  HackRF front end at a stated gain, indoors; the dB figures compare features
  within a capture, not across instruments.

A second, receive-only SDR is what would turn these into a measurement of the
cell rather than of the band.

## What this changes in the thesis

The SDR path is now **evidence, not plan**, for three claims:

1. a receiver-side instrument works and can see a real Band 3 downlink (+24 dB);
2. the project's cell can be started on the configured EARFCN from this radio;
3. the half-duplex limit blocks self-observation exactly as predicted.

Two captures that would close the loop need a second SDR (an RTL-SDR is
sufficient, being receive-only and cheap):

```bash
# terminal 1: the cell, transmitting
srsenb enb_hackrf.conf
# terminal 2: the observation, on a different radio
python3 code/sdr/band3_sweep.py --backend rtl --minutes 0.5 --out with_cell.csv
```

The difference between that file and `band3_20261202_065950.csv` is the
measurement. Either alone is not.

## Reproducing what is here

```bash
python3 code/sdr/band3_sweep.py --backend hackrf --minutes 0.2 --out baseline.csv
python3 code/sdr/band3_spectrum.py --driver hackrf --seconds 3 --out fft.f32
```
