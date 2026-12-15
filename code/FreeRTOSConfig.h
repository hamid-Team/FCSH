#ifndef FREERTOS_CONFIG_H
#define FREERTOS_CONFIG_H

/* --------------------------------------------------------------------------
 * FreeRTOS configuration for the Pico family.
 *   Pico 2 W : RP2350 (ARMv8-M, non-secure, dual core)  -- original target
 *   Pico / H : RP2040 (ARMv6-M, dual core)              -- ported target
 * Branch on PICO_RP2040, which the Pico SDK defines when the board is RP2040.
 * -------------------------------------------------------------------------- */

/* Hardware */
#ifdef PICO_RP2040
#define configCPU_CLOCK_HZ (125000000UL) /* RP2040 default 125 MHz */
#else
#define configCPU_CLOCK_HZ (150000000UL) /* RP2350 default 150 MHz */
#endif
/* 2 kHz tick, not 1 kHz.
 *
 * The MRAC loop must run at exactly 400 Hz to match UserCode.cpp's
 * dt=0.0025, i.e. a 2.5 ms period. vTaskDelayUntil works in whole ticks, so
 * at 1 kHz the period could only be 2 or 3 ticks (500 Hz or 333 Hz) - never
 * 400 Hz. The loop silently ran at 500 Hz as a result.
 *
 * At 2 kHz a tick is 0.5 ms and 400 Hz is exactly 5 ticks. The cost is one
 * extra SysTick interrupt per ms, which this chip handles trivially.
 * MRAC_TICKS_PER_PERIOD in main.cpp asserts that this divides evenly. */
#define configTICK_RATE_HZ (2000)

/* Scheduling */
#define configUSE_PREEMPTION 1
#define configUSE_TIME_SLICING 1
#define configUSE_PORT_OPTIMISED_TASK_SELECTION 0
#define configUSE_TICKLESS_IDLE 0
#define configMAX_PRIORITIES 5
#define configMINIMAL_STACK_SIZE 256 /* words, not bytes */
#define configMAX_TASK_NAME_LEN 16
#define configUSE_16_BIT_TICKS 0
#define configIDLE_SHOULD_YIELD 1
#define configTASK_NOTIFICATION_ARRAY_ENTRIES 1
#define configQUEUE_REGISTRY_SIZE 0
#define configENABLE_BACKWARD_COMPATIBILITY 0
#define configNUM_THREAD_LOCAL_STORAGE_POINTERS 0
#define configSTACK_DEPTH_TYPE size_t

/* Timers */
#define configUSE_TIMERS 1
#define configTIMER_TASK_PRIORITY (configMAX_PRIORITIES - 1)
#define configTIMER_QUEUE_LENGTH 10
#define configTIMER_TASK_STACK_DEPTH configMINIMAL_STACK_SIZE

/* Event groups / stream buffers */
#define configUSE_EVENT_GROUPS 1
#define configUSE_STREAM_BUFFERS 1

/* Memory allocation (heap_4)
 *
 * The RP2350 (ARM-S) port supplies its own idle/timer task static-memory
 * callbacks (configKERNEL_PROVIDED_STATIC_MEMORY 1), so static allocation can
 * stay on there. The RP2040 port does NOT provide them, and the firmware uses
 * no xTaskCreateStatic/etc., so on RP2040 we run heap-only and avoid the
 * undefined vApplicationGet*TaskMemory callbacks at link time. */
#ifdef PICO_RP2040
#define configSUPPORT_STATIC_ALLOCATION 0
#else
#define configSUPPORT_STATIC_ALLOCATION 1
#endif
#define configSUPPORT_DYNAMIC_ALLOCATION 1
#define configTOTAL_HEAP_SIZE                                                  \
  (128 * 1024) /* 128 KiB; two 16 KiB task stacks + kernel objects */
#define configAPPLICATION_ALLOCATED_HEAP 0

/* Interrupts
 *
 * configMAX_SYSCALL_INTERRUPT_PRIORITY MUST be non-zero on Armv8-M.
 * xPortStartScheduler() computes
 *     ucMaxSysCallPriority = configMAX_SYSCALL_INTERRUPT_PRIORITY &
 * ucMaxPriorityValue and asserts it is non-zero, because BASEPRI=0 masks
 * nothing. With the old value of 0 the assert fired on every boot and the chip
 * spun forever with interrupts disabled - before main() ran, which is why the
 * USB console and the boot banner never appeared.
 *
 * 16 is the value the RP2350_ARM_NTZ port is tested with (see its README).
 */
#define configKERNEL_INTERRUPT_PRIORITY 16
#define configMAX_SYSCALL_INTERRUPT_PRIORITY 16
#define configMAX_API_CALL_INTERRUPT_PRIORITY 16

/* Hooks */
#define configUSE_IDLE_HOOK 0
#define configUSE_TICK_HOOK 0
#define configUSE_MALLOC_FAILED_HOOK 0
#define configUSE_DAEMON_TASK_STARTUP_HOOK 0
#define configCHECK_FOR_STACK_OVERFLOW 2

/* Run-time stats */
#define configGENERATE_RUN_TIME_STATS 0
#define configUSE_TRACE_FACILITY 0
#define configUSE_STATS_FORMATTING_FUNCTIONS 0

/* Co-routines */
#define configUSE_CO_ROUTINES 0

/* Asserts */
#define configASSERT(x)                                                        \
  if ((x) == 0) {                                                              \
    portDISABLE_INTERRUPTS();                                                  \
    for (;;) {                                                                 \
    }                                                                          \
  }

/* SMP (dual core) */
#define configNUMBER_OF_CORES 2
#define configTICK_CORE 0
#define configRUN_MULTIPLE_PRIORITIES 0
#define configUSE_CORE_AFFINITY 1
#define configUSE_TASK_PREEMPTION_DISABLE 0
#define configUSE_PASSIVE_IDLE_HOOK 0

#ifdef PICO_RP2040
/* RP2040 (ARMv6-M) port. The RP2040 FreeRTOS port has no TrustZone, MPU or
 * FPU switches; leaving the RP2350-only defines out is what makes it build.
 * Interrupt priorities are handled by the port (Cortex-M0 uses the simpler
 * NVIC priority model, so the Armv8-M configMAX_SYSCALL rules do not apply). */
/* Features */
#else
/* RP2350 (ARM-S) port: MPU off, FPU on (MRAC uses floats).
 *
 * configRUN_FREERTOS_SECURE_ONLY MUST be 1 here.
 *
 * The build uses the RP2350_ARM_NTZ port; its import script selects the
 * non_secure/ subdirectory. With SECURE_ONLY = 0 the RP2350 hard-faulted
 * during scheduler start: the core took an exception, TinyUSB stopped being
 * serviced, and the device disappeared from the USB bus completely (no
 * enumeration at all). Bisected against a plain SDK build, which ran fine.
 *
 * 1 (with configENABLE_TRUSTZONE 0) is "combination 1" from the port README
 * and the only one that fork documents as tested. Verified working:
 * the scheduler starts and tasks run. */
#define configENABLE_TRUSTZONE 0
#define configRUN_FREERTOS_SECURE_ONLY 1
#define configENABLE_MPU 0
#define configENABLE_FPU 1
#define configKERNEL_PROVIDED_STATIC_MEMORY 1
#endif /* PICO_RP2040 */

/* Port: no handler-installation checks (the port sets up its own) */
#define configCHECK_HANDLER_INSTALLATION 0

/* Features */
#define configUSE_TASK_NOTIFICATIONS 1
#define configUSE_MUTEXES 1
#define configUSE_RECURSIVE_MUTEXES 1
#define configUSE_COUNTING_SEMAPHORES 1
#define configUSE_QUEUE_SETS 0
#define configUSE_APPLICATION_TASK_TAG 0
#define configUSE_POSIX_ERRNO 0

/* API includes */
#define INCLUDE_vTaskPrioritySet 1
#define INCLUDE_uxTaskPriorityGet 1
#define INCLUDE_vTaskDelete 1
#define INCLUDE_vTaskSuspend 1
#define INCLUDE_xResumeFromISR 1
#define INCLUDE_vTaskDelayUntil 1
#define INCLUDE_vTaskDelay 1
#define INCLUDE_xTaskGetSchedulerState 1
#define INCLUDE_xTaskGetCurrentTaskHandle 1
#define INCLUDE_uxTaskGetStackHighWaterMark 1
#define INCLUDE_xEventGroupSetBitFromISR 1
#define INCLUDE_xTimerPendFunctionCall 1
#define INCLUDE_xTaskResumeFromISR 1

#endif /* FREERTOS_CONFIG_H */
