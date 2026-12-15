cmake_minimum_required(VERSION 3.13)

# 1. Pico SDK import (before project)
include($ENV{PICO_SDK_PATH}/external/pico_sdk_import.cmake)

# 2. Project declaration: loads ARM toolchain
project(pico_mrac_controller C CXX ASM)

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 17)

# 3. Initialize SDK (RP2350 platform)
pico_sdk_init()

# 4. FreeRTOS-Kernel: use the RPi fork's import script.
#    The RP2040/GCC/.../FreeRTOS_Kernel_import.cmake script is the canonical
#    auto-selector: it picks the RP2040 port for PICO_PLATFORM=rp2040 and the
#    RP2350_ARM_NTZ port for rp2350, so the same CMakeLists builds for both the
#    Pico (RP2040) and the Pico 2 W (RP2350).
#    FREERTOS_CONFIG_FILE_DIRECTORY tells FreeRTOS-Kernel where FreeRTOSConfig.h lives.
set(FREERTOS_CONFIG_FILE_DIRECTORY
    ${CMAKE_CURRENT_LIST_DIR}
    CACHE PATH "Directory containing FreeRTOSConfig.h" FORCE)

include($ENV{FREERTOS_KERNEL_PATH}/portable/ThirdParty/GCC/RP2040/FreeRTOS_Kernel_import.cmake)

# 5. freertos_config target (required by FreeRTOS V11+)
add_library(freertos_config INTERFACE)
target_include_directories(freertos_config SYSTEM INTERFACE
    ${FREERTOS_CONFIG_FILE_DIRECTORY}
)
target_compile_definitions(freertos_config INTERFACE
    projCOVERAGE_TEST=0
)

# 6. Executable
add_executable(pico_mrac_controller
    src/main.cpp
    src/mrac_math.cpp
    src/mavlink_uart.cpp
)

target_include_directories(pico_mrac_controller PRIVATE
    ${CMAKE_CURRENT_LIST_DIR}/src
)

# Bench test-signal mode. OFF = flight configuration (cmd_rate from RC7).
#   cmake ... -DMRAC_BENCH_TEST_CMD=1
# Injects a deterministic swept roll-rate command instead of RC7 so the
# reference model and command adaptation can be exercised on a bench with
# no transmitter. The Pico stays in shadow mode either way: u is computed
# and published, never actuated.
option(MRAC_BENCH_TEST_CMD "Inject a swept test cmd_rate instead of RC7" OFF)
if(MRAC_BENCH_TEST_CMD)
    message(STATUS "MRAC bench test-signal mode: ENABLED (shadow mode unchanged)")
    target_compile_definitions(pico_mrac_controller PRIVATE
        MRAC_BENCH_TEST_CMD=1)
endif()

# Stage 3 of docs/BENCH.md: arm the guard without transmitting. Lets the four
# safety questions be watched on the aircraft (including FAILSAFE on cable
# pull) while MRAC_TRANSMIT_ENABLED stays 0.
#   cmake ... -DMRAC_BENCH_GUARD=1
option(MRAC_BENCH_GUARD "Arm the actuation guard for bench observation; never transmits" OFF)
if(MRAC_BENCH_GUARD)
    message(STATUS "MRAC bench guard mode: ENABLED (transmit unchanged)")
    target_compile_definitions(pico_mrac_controller PRIVATE
        MRAC_BENCH_GUARD=1)
endif()

# Host-side tests (test/) are deliberately NOT part of the firmware build.
# The test/pico_stub headers exist only for the Ubuntu host test runner.

target_link_libraries(pico_mrac_controller PRIVATE
    pico_stdlib
    pico_multicore
    hardware_uart
    hardware_clocks
    freertos_config
    FreeRTOS-Kernel
    FreeRTOS-Kernel-Heap4
)

pico_enable_stdio_uart(pico_mrac_controller 0)
pico_enable_stdio_usb(pico_mrac_controller 1)

pico_add_extra_outputs(pico_mrac_controller)
