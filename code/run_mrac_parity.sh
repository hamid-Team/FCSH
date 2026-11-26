#!/usr/bin/env bash
# Parity test: Pico MRAC vs the Pixhawk reference in UserCode.cpp.
#
# Compiles the *unmodified* src/mrac_math.cpp against a transcription of the
# ArduCopter reference and compares them step by step. No hardware needed.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$HERE"
OUT="/tmp/mrac_parity"

echo "[1/2] compiling..."
g++ -std=c++17 -Wall -Wextra -O2 \
    -I"$SRC" \
    "$SRC/mrac_math.cpp" \
    "$HERE/test_mrac_parity.cpp" \
    -o "$OUT"

echo "[2/2] running..."
"$OUT"
