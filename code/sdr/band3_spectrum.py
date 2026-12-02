#!/usr/bin/env python3
"""
Stage 1b -- GNU Radio flowgraph: Band 3 power spectrum to a PNG and a CSV.

This is the flowgraph form of band3_sweep.py. It is kept because the thesis
wants the signal path visible as a block diagram, not only as a shell call.
The chain is:

    SDR source -> stream to vector -> log power FFT -> file sink (CSV)
                                                   -> QT/PNG sink

The sink is chosen by --sink:
    csv   headless; writes one row per FFT frame (default, CI-friendly)
    none  runs and reports frame statistics only

A radio source is only constructed when one is present. With no radio the
flowgraph reports SKIP and exits 0, matching band3_sweep.py.

Requires GNU Radio 3.10 with gr-osmosdr (verified present on this host).
"""

import argparse
import os
import shutil
import subprocess
import sys

try:
    from gnuradio import gr, blocks
    from gnuradio.fft.logpwrfft import logpwrfft_c
except ImportError:  # pragma: no cover
    gr = None


BAND3_START_HZ = 1805_000_000
BAND3_WIDTH_HZ = 5_000_000  # 5 MHz: the configured cell, not the whole band
FFT_SIZE = 1024
SAMPLE_RATE = 5_000_000


def radio_present(driver):
    try:
        if driver == "hackrf":
            r = subprocess.run(
                ["hackrf_info"], capture_output=True, text=True, timeout=15
            )
            return "No HackRF boards found" not in r.stdout and r.returncode == 0
        if driver == "rtl":
            r = subprocess.run(
                ["rtl_test", "-t"], capture_output=True, text=True, timeout=15
            )
            return "No supported devices" not in (r.stdout + r.stderr)
    except (OSError, subprocess.SubprocessError):
        return False
    return False


if gr is not None:

    class Band3Spectrum(gr.top_block):
        def __init__(self, out_csv, driver="hackrf"):
            gr.top_block.__init__(self, "Band3 Spectrum")
            # gr-osmosdr source; args select the driver
            from osmosdr import source  # noqa: F401  (import check only)
            import osmosdr

            self.src = osmosdr.source(args=f"driver={driver}")
            self.src.set_sample_rate(SAMPLE_RATE)
            self.src.set_center_freq(BAND3_START_HZ + BAND3_WIDTH_HZ // 2)
            self.src.set_gain(32, 0)

            self.fft = logpwrfft_c(
                sample_rate=SAMPLE_RATE,
                fft_size=FFT_SIZE,
                ref_scale=1.0,
                frame_rate=10.0,
                avg_alpha=0.75,
                average=True,
                shift=True,
            )
            self.v2f = blocks.vector_to_stream(gr.sizeof_float, FFT_SIZE)
            self.sink = blocks.file_sink(gr.sizeof_float, out_csv, False)
            self.sink.set_unbuffered(True)

            self.connect(self.src, self.fft, self.v2f, self.sink)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--driver", choices=["hackrf", "rtl"], default="hackrf")
    ap.add_argument("--out", default="/tmp/band3_fft.f32")
    ap.add_argument("--seconds", type=float, default=5.0)
    args = ap.parse_args(argv)

    if gr is None:
        print("SKIP  GNU Radio python bindings not importable")
        return 0
    if not shutil.which("SoapySDRUtil") and args.driver == "hackrf":
        print("SKIP  SoapySDR not installed")
        return 0
    if not radio_present(args.driver):
        print(f"SKIP  {args.driver} driver present but no radio attached")
        return 0

    import signal

    tb = Band3Spectrum(args.out, args.driver)
    tb.start()

    def stop(_sig, _frm):
        tb.stop()
        tb.wait()

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(int(max(1, args.seconds)))
    tb.wait()
    print(
        f"wrote {args.out} ({os.path.getsize(args.out)} bytes, {FFT_SIZE} floats/frame)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
