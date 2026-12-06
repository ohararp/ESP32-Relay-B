// Time-based relay control: the weekly schedule from settings (evaluated once
// per local-time minute, only while the clock is valid) and a countdown timer.
#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

void scheduler_start(void);

// Countdown: switch the relay on now and off after `minutes`. 0 cancels.
// Switching the relay off by any other means cancels the countdown.
void     scheduler_timer_start(uint32_t minutes);
void     scheduler_timer_cancel(void);
uint32_t scheduler_timer_remaining_s(void); // 0 = no countdown running

#ifdef __cplusplus
}
#endif
