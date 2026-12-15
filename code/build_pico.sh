#!/usr/bin/env bash
# build_pico.sh -- build the Pico firmware, in either configuration.
#
#   ./build_pico.sh              # flight configuration (cmd from RC7)
#   ./build_pico.sh --bench      # bench test signal (swept sinusoid)
#   ./build_pico.sh --flash      # build flight, then flash if in BOOTSEL
#   ./build_pico.sh --bench --flash
#   ./build_pico.sh --board pico # build for Pico / Pico H (RP2040)
#
# Board: --board 2w (default, Pico 2 W / RP2350) or --board pico
# (Pico / Pico H, RP2040). The FreeRTOS import script auto-selects the port.
#
# Why a script. The CMakeLists expects src/<files>, while this repository keeps
# the sources flat in code/ (so the thesis listings can reference code/main.cpp).
# Rather than restructure and break those references, the script assembles a
# build tree in a temporary directory and compiles there.
#
# MRAC_SHADOW_MODE is 1 in both configurations: the firmware computes and
# publishes, and never actuates. Bench mode changes only where cmd_rate comes
# from, not whether the output is sent.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$HERE"
BUILD_ROOT="${PICO_BUILD_DIR:-/tmp/pico-mrac-build}"

MODE=flight
FLASH=0
GUARD=0
BOARD=2w
next_is_board=0
for arg in "$@"; do
    if [ "$next_is_board" = 1 ]; then BOARD="$arg"; next_is_board=0; continue; fi
    case "$arg" in
        --bench)  MODE=bench ;;
        --guard)  GUARD=1 ; MODE=bench ;;
        --flight) MODE=flight ;;
        --flash)  FLASH=1 ;;
        --board)  next_is_board=1 ;;
        --board=*) BOARD="${arg#--board=}" ;;
        -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

# Board selection. 2w = Pico 2 W (RP2350, original target); pico = Pico / Pico H
# (RP2040). The FreeRTOS import script auto-selects the matching port.
case "$BOARD" in
    2w|pico2_w|pico2w) PICO_BOARD=pico2_w; PICO_PLATFORM=rp2350 ;;
    pico|h|pico_h|pico1) PICO_BOARD=pico; PICO_PLATFORM=rp2040 ;;
    *) echo "unknown --board '$BOARD' (use: 2w | pico)" >&2; exit 2 ;;
esac

for v in PICO_SDK_PATH FREERTOS_KERNEL_PATH; do
    if [ -z "${!v:-}" ]; then
        echo "FAIL  $v is not set"
        echo "      export PICO_SDK_PATH=~/pico/pico-sdk"
        echo "      export FREERTOS_KERNEL_PATH=~/pico/FreeRTOS-Kernel"
        exit 1
    fi
done

# Sources the firmware needs. actuation_guard.h and flight_policy.h are
# headers only; they are copied so the include path sees them.
SOURCES="main.cpp mrac_math.cpp mrac_math.h mavlink_uart.cpp mavlink_uart.h
         actuation_guard.h flight_policy.h"

TREE="$BUILD_ROOT/src"
rm -rf "$TREE"
mkdir -p "$TREE"
cp "$SRC/CMakeLists.txt" "$SRC/FreeRTOSConfig.h" "$BUILD_ROOT/"
for f in $SOURCES; do
    cp "$SRC/$f" "$TREE/"
done

BUILD="$BUILD_ROOT/build-$MODE"
rm -rf "$BUILD"
mkdir -p "$BUILD"

DEFINE=""
[ "$MODE" = bench ] && DEFINE="-DMRAC_BENCH_TEST_CMD=1"
[ "$GUARD" -eq 1 ] && DEFINE="$DEFINE -DMRAC_BENCH_GUARD=1"

echo "== configuring ($MODE, board $PICO_BOARD / $PICO_PLATFORM)"
cd "$BUILD" || exit 1
cmake -G Ninja -DPICO_BOARD=$PICO_BOARD -DPICO_PLATFORM=$PICO_PLATFORM $DEFINE "$BUILD_ROOT" \
    >/tmp/pico-cmake.log 2>&1 || { echo "FAIL  cmake failed"; tail -20 /tmp/pico-cmake.log; exit 1; }

grep -q "bench test-signal mode: ENABLED" /tmp/pico-cmake.log \
    && echo "   bench mode: ENABLED (shadow mode unchanged)" \
    || echo "   bench mode: off (command from RC7)"
grep -q "bench guard mode: ENABLED" /tmp/pico-cmake.log \
    && echo "   guard: ARMED for observation (transmit unchanged)" \
    || echo "   guard: not armed"

echo "== building"
ninja >/tmp/pico-ninja.log 2>&1 || { echo "FAIL  build failed"; tail -20 /tmp/pico-ninja.log; exit 1; }

UF2="$BUILD/pico_mrac_controller.uf2"
[ -f "$UF2" ] || { echo "FAIL  no UF2 produced"; exit 1; }
echo "== ok: $UF2 ($(stat -c %s "$UF2") bytes)"

# A quick check that the right configuration was produced: bench mode pulls in
# sinf/fmodf for the sweep, flight mode does not.
if command -v arm-none-eabi-nm >/dev/null; then
    n=$(arm-none-eabi-nm "$BUILD/pico_mrac_controller.elf" | grep -c "sinf\|fmodf")
    if [ "$MODE" = bench ] && [ "$n" -eq 0 ]; then
        echo "   WARNING: bench build has no sinf/fmodf -- the sweep may not be linked"
    elif [ "$MODE" = flight ] && [ "$n" -gt 0 ]; then
        echo "   WARNING: flight build contains sweep code"
    else
        echo "   verified: $MODE configuration as intended"
    fi
fi

if [ "$FLASH" -eq 1 ]; then
    echo "== flashing (the Pico must be in BOOTSEL: hold BOOTSEL, tap RESET)"
    if ! picotool info >/dev/null 2>&1; then
        echo "FAIL  no RP-series device in BOOTSEL mode found"
        echo "      hold BOOTSEL, tap RESET, then re-run with --flash"
        exit 1
    fi
    picotool load -f "$UF2" || { echo "FAIL  picotool load failed"; exit 1; }
    picotool reboot || true
    echo "== flashed and rebooted"
else
    echo "   to flash: hold BOOTSEL, tap RESET, then"
    echo "   picotool load -f $UF2 && picotool reboot"
fi
