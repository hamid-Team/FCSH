#!/usr/bin/env bash
# Build and run the replay test: real Pixhawk GYR2 data straight through the
# Pico MRAC and the Pixhawk reference implementation.
#
# Requirement: a replay file produced by replay_prepare.py, i.e. a .txt of
# "t_seconds gx_rad_s" resampled to 400 Hz. Pass its path as $1, or set
# MRAC_REPLAY_FILE. Absent the file the test is SKIPPED rather than passed
# vacuously - a green result on no data is worse than no result.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJ="$HERE"
OUT="${TMPDIR:-/tmp}/test_mrac_replay"
REPLAY="${1:-${MRAC_REPLAY_FILE:-}}"

echo "[1/2] compiling..."
g++ -std=c++17 -O2 -I"$PROJ" \
    "$HERE/test_mrac_replay.cpp" "$PROJ/mrac_math.cpp" -o "$OUT"

echo "[2/2] running..."
if [[ -z "$REPLAY" || ! -f "$REPLAY" ]]; then
    echo "=== MRAC replay: SKIPPED ==="
    echo "No replay file. Generate one with:"
    echo "  replay_prepare.py LOG.bin OUT.txt --start 1522 --end 1586"
    echo "then:  ./run_mrac_replay.sh OUT.txt"
    exit 0
fi

"$OUT" "$REPLAY"
echo
echo "--- with a zero command (isolates rate-adaptation only) ---"
"$OUT" "$REPLAY" --zero-cmd
