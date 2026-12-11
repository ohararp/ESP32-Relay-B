#include "scheduler.h"
#include "sched_logic.h"

#include "cores.h"
#include "relay_ctrl.h"
#include "settings.h"
#include "sntp_time.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_log.h"
#include "esp_timer.h"
#include <time.h>

static const char *TAG = "sched";

static volatile int64_t s_timer_end_us; // 0 = no countdown

static void on_relay_change(const relay_event_t *ev, void *ctx)
{
    // Switched off by hand, schedule or overload: the countdown no longer applies.
    if (!ev->on && ev->src != RELAY_SRC_TIMER) s_timer_end_us = 0;
}

void scheduler_timer_start(uint32_t minutes)
{
    if (minutes == 0) {
        scheduler_timer_cancel();
        return;
    }
    if (relay_ctrl_request(true, RELAY_SRC_TIMER) != ESP_OK) {
        ESP_LOGW(TAG, "timer not started: the relay could not be switched on");
        return;
    }
    s_timer_end_us = esp_timer_get_time() + (int64_t)minutes * 60 * 1000000;
    ESP_LOGI(TAG, "countdown: off in %lu min", (unsigned long)minutes);
}

void scheduler_timer_cancel(void)
{
    s_timer_end_us = 0;
}

uint32_t scheduler_timer_remaining_s(void)
{
    int64_t end = s_timer_end_us;
    if (!end) return 0;
    int64_t left = end - esp_timer_get_time();
    return left > 0 ? (uint32_t)(left / 1000000) + 1 : 0;
}

static void scheduler_task(void *arg)
{
    int last_minute = -1; // minute of the week already evaluated
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(500));

        int64_t end = s_timer_end_us;
        if (end && esp_timer_get_time() >= end) {
            s_timer_end_us = 0;
            // Retry next round if the 1 s switching limit is in the way.
            if (relay_ctrl_request(false, RELAY_SRC_TIMER) == ESP_ERR_NOT_FINISHED) {
                s_timer_end_us = end;
            }
        }

        if (!sntp_time_valid()) continue;
        time_t now = time(NULL);
        struct tm lt;
        localtime_r(&now, &lt);
        int minute = lt.tm_wday * 1440 + lt.tm_hour * 60 + lt.tm_min;
        if (minute == last_minute) continue;
        last_minute = minute;

        settings_sched_t sched;
        settings_get_sched(&sched);
        int action = sched_eval(&sched, lt.tm_wday, lt.tm_hour, lt.tm_min);
        if (action < 0) continue;
        esp_err_t err = relay_ctrl_request(action == 1, RELAY_SRC_SCHEDULE);
        if (err == ESP_ERR_NOT_FINISHED) {
            last_minute = -1; // switched less than 1 s ago: try again
        } else if (err != ESP_OK) {
            ESP_LOGW(TAG, "schedule could not switch %s (overload trip)", action ? "on" : "off");
        }
    }
}

void scheduler_start(void)
{
    relay_ctrl_on_change(on_relay_change, NULL);
    xTaskCreatePinnedToCore(scheduler_task, "sched", 3072, NULL, 4, NULL, CORE_SYSTEM);
}
