#!/usr/bin/env bash
# run_actuation_guard.sh -- the four safety questions of Chapter 29, as tests.
#
# The guard is pure C++ with no hardware dependency, so this runs anywhere
# g++ is present. It asserts the policy that must hold before the Pico is
# allowed to command an actuator:
#
#   Q1  link loss drops authority to exactly zero and raises a failsafe flag
#   Q2  the guard requests nothing when disarmed or warming up
#   Q3  a runaway or NaN law is clamped to a bounded increment
#   Q4  authority ramps in and stops at a small configured limit
#
# Exit code 0 only if every check passes.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${TMPDIR:-/tmp}/actuation_guard_test"

if ! command -v g++ >/dev/null; then
    echo "SKIP  g++ not installed"
    exit 0
fi

if ! g++ -std=c++17 -Wall -Wextra -O2 \
        "$HERE/test_actuation_guard.cpp" -o "$OUT"; then
    echo "FAIL  the guard test did not compile"
    exit 1
fi

"$OUT"
