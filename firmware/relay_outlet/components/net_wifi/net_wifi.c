#include "net_wifi.h"
#include "net_retry.h"
#include "settings.h"

#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "esp_wifi.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_timer.h"
#include "sdkconfig.h"
#include "esp_log.h"
#include "esp_random.h"
#include <stdio.h>
#include <string.h>

static const char *TAG = "net_wifi";

#define BIT_CONNECTED BIT0

static EventGroupHandle_t s_events;
static esp_netif_t *s_sta_netif;
static esp_timer_handle_t s_retry_timer;
static int s_retries;
static bool s_setup_mode;
static bool s_have_sta;
static char s_ap_ssid[33];
static char s_ap_pass[9]; // 8 digits, empty = open
static volatile bool s_connected;
static volatile uint32_t s_ip;

static void retry_cb(void *arg)
{
    esp_wifi_connect();
}

static void on_wifi(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (id == WIFI_EVENT_STA_START) {
        if (s_have_sta) esp_wifi_connect();
    } else if (id == WIFI_EVENT_STA_DISCONNECTED) {
        s_connected = false;
        s_ip = 0;
        xEventGroupClearBits(s_events, BIT_CONNECTED);
        if (!s_have_sta) return;
        // At once, then steps of 1, 2, 4 ... 30 s, each wait a random 50 to
        // 100 % of its step so several outlets do not return to a recovering
        // router together. Retried for ever. Never block the event task.
        uint32_t delay_ms = net_retry_delay_ms((uint32_t)s_retries, esp_random());
        s_retries++;
        if (s_retries <= 8 || s_retries % 10 == 1) {
            ESP_LOGW(TAG, "disconnected, reconnecting in %lu ms (attempt %d)",
                     (unsigned long)delay_ms, s_retries);
        }
        if (delay_ms == 0) {
            esp_wifi_connect();
        } else {
            esp_timer_stop(s_retry_timer);
            esp_timer_start_once(s_retry_timer, (uint64_t)delay_ms * 1000);
        }
    } else if (id == WIFI_EVENT_AP_STACONNECTED) {
        ESP_LOGI(TAG, "a client joined the setup access point");
    }
}

static void on_ip(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *e = (ip_event_got_ip_t *)data;
        s_ip = e->ip_info.ip.addr;
        s_retries = 0;
        s_connected = true;
        xEventGroupSetBits(s_events, BIT_CONNECTED);
        ESP_LOGI(TAG, "got IP " IPSTR, IP2STR(&e->ip_info.ip));
    }
}

esp_err_t net_wifi_start(bool force_setup)
{
    settings_net_t net;
    settings_get_net(&net);
    s_have_sta = net.ssid[0] != 0;
    s_setup_mode = force_setup || !s_have_sta;

    s_events = xEventGroupCreate();
    const esp_timer_create_args_t targs = { .callback = retry_cb, .name = "wifi_retry" };
    ESP_ERROR_CHECK(esp_timer_create(&targs, &s_retry_timer));

    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    s_sta_netif = esp_netif_create_default_wifi_sta();
    esp_netif_set_hostname(s_sta_netif, net.hostname);
    if (s_setup_mode) esp_netif_create_default_wifi_ap();

    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));

    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, &on_wifi, NULL, NULL));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, &on_ip, NULL, NULL));

    // Station + access point in setup mode, so the saved network (if any) keeps
    // working and the setup page can scan for networks.
    ESP_ERROR_CHECK(esp_wifi_set_mode(s_setup_mode ? WIFI_MODE_APSTA : WIFI_MODE_STA));

    if (s_have_sta) {
        wifi_config_t wc = {0};
        strlcpy((char *)wc.sta.ssid, net.ssid, sizeof(wc.sta.ssid));
        strlcpy((char *)wc.sta.password, net.password, sizeof(wc.sta.password));
        wc.sta.threshold.authmode = WIFI_AUTH_OPEN; // open .. WPA3
        wc.sta.pmf_cfg.capable = true;
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    }
    if (s_setup_mode) {
        strlcpy(s_ap_ssid, net.hostname, sizeof(s_ap_ssid));
        wifi_config_t ap = {0};
        strlcpy((char *)ap.ap.ssid, s_ap_ssid, sizeof(ap.ap.ssid));
        ap.ap.ssid_len = (uint8_t)strlen(s_ap_ssid);
        ap.ap.channel = 1;
        ap.ap.max_connection = 4;
#if CONFIG_OUTLET_SETUP_AP_OPEN
        ap.ap.authmode = WIFI_AUTH_OPEN; // bench only
#else
        // The setup page can switch the relay and save a network: whoever joins
        // must be able to read the display.
        snprintf(s_ap_pass, sizeof(s_ap_pass), "%08lu", (unsigned long)(esp_random() % 100000000u));
        strlcpy((char *)ap.ap.password, s_ap_pass, sizeof(ap.ap.password));
        ap.ap.authmode = WIFI_AUTH_WPA2_PSK;
#endif
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &ap));
    }

    ESP_ERROR_CHECK(esp_wifi_start());
    if (s_setup_mode) {
        ESP_LOGW(TAG, "setup access point \"%s\", password %s, page at http://" NET_WIFI_SETUP_IP "/",
                 s_ap_ssid, s_ap_pass[0] ? s_ap_pass : "(none: open)");
    }
    if (s_have_sta) {
        ESP_LOGI(TAG, "connecting to \"%s\"", net.ssid);
    }
    return ESP_OK;
}

bool net_wifi_in_setup_mode(void) { return s_setup_mode; }

const char *net_wifi_ap_ssid(void) { return s_ap_ssid; }

const char *net_wifi_ap_password(void) { return s_ap_pass; }

bool net_wifi_is_connected(void) { return s_connected; }

bool net_wifi_wait_connected(uint32_t timeout_ms)
{
    if (!s_have_sta) return false;
    EventBits_t bits = xEventGroupWaitBits(s_events, BIT_CONNECTED, pdFALSE,
                                           pdTRUE, pdMS_TO_TICKS(timeout_ms));
    return (bits & BIT_CONNECTED) != 0;
}

void net_wifi_ip_str(char *buf, size_t len)
{
    if (!len) return;
    if (s_ip) {
        esp_ip4_addr_t a = { .addr = s_ip };
        esp_ip4addr_ntoa(&a, buf, (int)len);
    } else if (s_setup_mode) {
        strlcpy(buf, NET_WIFI_SETUP_IP, len);
    } else {
        buf[0] = 0;
    }
}

int net_wifi_rssi(void)
{
    wifi_ap_record_t ap;
    if (s_connected && esp_wifi_sta_get_ap_info(&ap) == ESP_OK) {
        return ap.rssi;
    }
    return 0;
}

int net_wifi_scan(net_wifi_ap_t *out, int max)
{
    if (esp_wifi_scan_start(NULL, true) != ESP_OK) return 0;
    uint16_t n = 20;
    static wifi_ap_record_t recs[20]; // sorted by signal strength
    if (esp_wifi_scan_get_ap_records(&n, recs) != ESP_OK) return 0;
    int count = 0;
    for (int i = 0; i < n && count < max; i++) {
        const char *ssid = (const char *)recs[i].ssid;
        if (!ssid[0]) continue;
        bool dup = false;
        for (int j = 0; j < count; j++) dup |= strcmp(out[j].ssid, ssid) == 0;
        if (dup) continue;
        strlcpy(out[count].ssid, ssid, sizeof(out[count].ssid));
        out[count].rssi = recs[i].rssi;
        out[count].secure = recs[i].authmode != WIFI_AUTH_OPEN;
        count++;
    }
    return count;
}
