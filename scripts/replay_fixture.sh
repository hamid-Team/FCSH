#!/usr/bin/env bash
# Provide the committed replay fixture at the path the replay test looks for.
#
# data/replay/replay309.txt.gz is a 10 s window of real GYR2 (roll rate) from
# Pixhawk log 00000309, resampled to 400 Hz by code/replay_prepare.py --auto.
# It is committed because it is small (30 kB) and because a parity test that
# always skips proves nothing; the full 1.3 GB log is not.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(dirname "$HERE")"
SRC="$ROOT/data/replay/replay309.txt.gz"
DST="${MRAC_REPLAY_FILE:-/tmp/replay309.txt}"

if [[ ! -f "$SRC" ]]; then
    echo "missing $SRC" >&2
    exit 1
fi
gunzip -c "$SRC" > "$DST"
echo "replay fixture -> $DST ($(grep -vc '^#' "$DST") samples)"
