#include "sntp_time.h"
#include "cores.h"
#include "ds3231.h"
#include "settings.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_netif_sntp.h"
#include "esp_sntp.h"
#include "esp_log.h"
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

static const char *TAG = "clock";

#define EPOCH_MIN 1767225600u // 2026-01-01: anything earlier is not a real time

static volatile bool s_valid;
static volatile clock_source_t s_source = CLOCK_NONE;
static volatile uint32_t s_last_sync;
static SemaphoreHandle_t s_sync_sem;
static char s_server[64]; // the SNTP client keeps the pointer
static char s_tz[48];

void sntp_time_setup_tz(void)
{
    settings_net_t net;
    settings_get_net(&net);
    if (strcmp(net.tz, s_tz) == 0) return;
    strlcpy(s_tz, net.tz, sizeof(s_tz));
    setenv("TZ", s_tz, 1);
    tzset();
    ESP_LOGI(TAG, "TZ=%s", s_tz);
}

static void on_settings(settings_group_t group, void *ctx)
{
    if (group == SETTINGS_NET) sntp_time_setup_tz();
    // A changed NTP server takes effect at the next restart.
}

static void log_time(const char *what, time_t t)
{
    char buf[32];
    struct tm lt;
    localtime_r(&t, &lt);
    strftime(buf, sizeof(buf), "%Y-%m-%d %H:%M:%S", &lt);
    ESP_LOGI(TAG, "%s: %s", what, buf);
}

void sntp_time_bootstrap_from_rtc(void)
{
    if (!ds3231_present()) return;
    bool invalid = true;
    time_t epoch = 0;
    if (ds3231_time_invalid(&invalid) != ESP_OK || invalid) return;
    if (ds3231_get_epoch(&epoch) != ESP_OK || epoch < (time_t)EPOCH_MIN) {
        ESP_LOGW(TAG, "RTC time implausible, ignored");
        return;
    }
    struct timeval tv = { .tv_sec = epoch };
    settimeofday(&tv, NULL);
    s_source = CLOCK_RTC;
    s_valid = true;
    log_time("clock set from the RTC", epoch);
}

// NTP corrections are written to the RTC here: the sync callback runs in the
// network stack and must not wait for I2C.
static void rtc_writeback_task(void *arg)
{
    for (;;) {
        xSemaphoreTake(s_sync_sem, portMAX_DELAY);
        if (ds3231_set_epoch(time(NULL)) != ESP_OK) ESP_LOGW(TAG, "RTC write failed");
    }
}

static void on_sync(struct timeval *tv)
{
    // lwip has already applied the time to the system clock.
    s_last_sync = (uint32_t)tv->tv_sec;
    if (s_source != CLOCK_NTP) ESP_LOGI(TAG, "clock set by NTP (epoch %ld)", (long)tv->tv_sec);
    s_source = CLOCK_NTP;
    s_valid = true;
    if (s_sync_sem) xSemaphoreGive(s_sync_sem);
}

void sntp_time_start(void)
{
    settings_net_t net;
    settings_get_net(&net);
    strlcpy(s_server, net.ntp, sizeof(s_server));
    settings_on_change(on_settings, NULL);

    if (ds3231_present()) {
        s_sync_sem = xSemaphoreCreateBinary();
        xTaskCreatePinnedToCore(rtc_writeback_task, "rtc_wb", 3072, NULL, 4, NULL, CORE_SYSTEM);
    }

    esp_sntp_config_t cfg = ESP_NETIF_SNTP_DEFAULT_CONFIG(s_server);
    cfg.sync_cb = on_sync;
    cfg.start = true;
    esp_err_t err = esp_netif_sntp_init(&cfg);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "sntp init failed: %s", esp_err_to_name(err));
        return;
    }
    ESP_LOGI(TAG, "SNTP started (server %s)", s_server);
}

esp_err_t sntp_time_set_manual(uint32_t epoch, bool force)
{
    if (epoch < EPOCH_MIN) return ESP_ERR_INVALID_ARG;
    if (s_valid && !force) return ESP_ERR_INVALID_STATE;
    struct timeval tv = { .tv_sec = (time_t)epoch };
    settimeofday(&tv, NULL);
    s_source = CLOCK_BROWSER;
    s_valid = true;
    log_time("clock set from a browser", (time_t)epoch);
    if (ds3231_present() && ds3231_set_epoch((time_t)epoch) != ESP_OK) {
        ESP_LOGW(TAG, "RTC write failed");
    }
    return ESP_OK;
}

bool sntp_time_valid(void) { return s_valid; }
clock_source_t sntp_time_source(void) { return s_source; }
uint32_t sntp_time_last_sync(void) { return s_last_sync; }

const char *sntp_time_source_str(void)
{
    switch (s_source) {
    case CLOCK_RTC:     return "RTC";
    case CLOCK_NTP:     return "NTP";
    case CLOCK_BROWSER: return "browser";
    default:            return "not set";
    }
}
