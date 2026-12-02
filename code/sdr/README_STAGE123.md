# Stage 1-3: SDR, aerial-UE and the autonomic manager

Three pieces, each able to run on this host and each able to say **SKIP**
rather than produce a number it did not measure.

## What each one is, and what it is not

| Script                        | Is                                                                                 | Is not                                                                                       |
| ----------------------------- | ---------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `gnu-radio/band3_sweep.py`    | A Band 3 PSD sweep (RTL-SDR or HackRF), timestamped for joining to the flight log  | A base station. A half-duplex 8-bit HackRF cannot be an FDD eNB front end (Appendix C, C.15) |
| `gnu-radio/band3_spectrum.py` | The same measurement as a GNU Radio flowgraph (SDR → FFT → CSV)                    | A demodulator. It records power, not symbols                                                 |
| `aerial_ue_bench.py`          | RTT / loss / offered goodput through `ppp0`, one CSV row per distance and altitude | A control-link proof. It measures the link that existed                                      |
| `link_manager.py`             | A MAPE-K autonomic manager over the three links                                    | An O-RAN near-RT RIC. There is no E2, no xApp, no service model                              |

## Running

```bash
# Stage 1 -- spectrum
cd ~/srsran_lab/gnu-radio
./band3_sweep.py --minutes 5 --out band3.csv          # SKIPs with no radio
./band3_sweep.py --selftest                           # synthetic, for the pipeline
./band3_spectrum.py --driver hackrf --seconds 5       # GNU Radio form

# Stage 2 -- aerial UE, once the LTE context is up (ppp0 has an address)
cd ~/srsran_lab
./aerial_ue_bench.py --iface ppp0 --distance-m 50 --altitude-m 5
./aerial_ue_bench.py --iface ppp0 --sweep 10,20,50,100 --altitude-m 5

# Stage 3 -- autonomic manager
./link_manager.py --config links.yaml --once
./link_manager.py --config links.yaml --interval 2 --iterations 60 --log mapek.csv
```

## Verified on 2026-12-02

- `band3_sweep.py --selftest` → peak at **1805.000 MHz** (the configured
  EARFCN 1200), proving the parse and peak logic.
- `band3_sweep.py` with tools present but no radio → `SKIP`, rc=0.
- `aerial_ue_bench.py` on `lo` → rtt median 0.07 ms, 4604 kbps offered,
  proving the ping/UDP path without inventing LTE numbers.
- `aerial_ue_bench.py` on absent `ppp0` → `SKIP`, rc=0.
- `link_manager.py` decision matrix (five cases): LTE **never** takes the
  control role, even at the thesis's measured 34.7 ms.

## What the thesis may claim from these

Stage 1 gives a spectrum-versus-position figure if the radio is flown. Stage 2
gives goodput and RTT versus distance. Stage 3 gives an autonomic manager whose
policy is explicit and whose non-RIC status is recorded in every log row.

None of the three is evidence of an OpenRAN deployment, and the output says so.
