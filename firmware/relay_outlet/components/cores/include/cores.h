// Which processor core does what. The one place for core numbers in this firmware.
//
// Core 1 measures and switches and does nothing else: the meter pulse and
// zero-cross interrupts, the relay timer interrupt, the pulse task and the
// meter task. Core 0 has the rest: Wi-Fi (pinned there by the system), the
// network stack, web server, MQTT, the SD card, schedule, buttons, display.
#pragma once

#include "esp_err.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define CORE_SYSTEM 0
#define CORE_POWER  1

// Run fn once in a short task pinned to `core` and wait for its result. For
// set-up that binds an interrupt to the core it is called on.
esp_err_t cores_run_on(int core, esp_err_t (*fn)(void *arg), void *arg);

// Install the shared GPIO interrupt service on CORE_POWER. Every handler
// added later with gpio_isr_handler_add() then runs there, from RAM, at the
// highest level a C handler can have.
esp_err_t cores_install_gpio_isr(void);

// Core the GPIO interrupt service runs on, -1 before it is installed.
int cores_gpio_isr_core(void);

// Diagnostics: every task with the core it is pinned to (-1 = any core).
typedef struct {
    char     name[16];
    int8_t   core;
    uint8_t  priority;
    uint16_t stack_free; // least free stack so far, bytes
} cores_task_t;

// Fills out[] (sorted by core, then name) and returns the number of tasks written.
int cores_task_list(cores_task_t *out, int max);

#ifdef __cplusplus
}
#endif
