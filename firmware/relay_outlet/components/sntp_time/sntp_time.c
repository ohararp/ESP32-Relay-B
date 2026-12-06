#include "sntp_time.h"
#include "settings.h"

#include "esp_netif_sntp.h"
#include "esp_sntp.h"
#include "esp_log.h"
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

static const char *TAG = "sntp_time";

static volatile bool s_valid;
static volatile uint32_t s_last_sync;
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

static void on_sync(struct timeval *tv)
{
    // lwip has already applied the time to the system clock.
    s_last_sync = (uint32_t)tv->tv_sec;
    if (!s_valid) ESP_LOGI(TAG, "first NTP sync (epoch %ld)", (long)tv->tv_sec);
    s_valid = true;
}

void sntp_time_start(void)
{
    settings_net_t net;
    settings_get_net(&net);
    strlcpy(s_server, net.ntp, sizeof(s_server));
    settings_on_change(on_settings, NULL);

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

bool sntp_time_valid(void) { return s_valid; }
uint32_t sntp_time_last_sync(void) { return s_last_sync; }
