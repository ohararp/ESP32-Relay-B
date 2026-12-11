#include "settings.h"

#include "sdkconfig.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "nvs.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

static const char *TAG = "settings";

#define NVS_NS "outlet"

// Bump a version when its struct changes: the stored blob is then replaced by defaults.
#define VER_NET    1
#define VER_OUTLET 3 // 2: log_period_min; 3: restart delay, minimum off time, expect a load
#define VER_CAL    1
#define VER_SCHED  1

typedef struct {
    uint16_t version;
    uint16_t size;
} blob_hdr_t;

#define MAX_LISTENERS 8

static SemaphoreHandle_t s_lock;
static settings_net_t s_net;
static settings_outlet_t s_outlet;
static settings_cal_t s_cal;
static settings_sched_t s_sched;
static struct { settings_cb_t cb; void *ctx; } s_listeners[MAX_LISTENERS];
static int s_n_listeners;
static uint8_t s_missing; // bit per settings_group_t: no valid record at start-up

// ---------------------------------------------------------------------------
// Defaults and clamping
// ---------------------------------------------------------------------------
static void net_defaults(settings_net_t *n)
{
    memset(n, 0, sizeof(*n));
    uint8_t mac[6] = {0};
    esp_read_mac(mac, ESP_MAC_WIFI_STA);
    // Unique per board, so several outlets can share one network.
    snprintf(n->hostname, sizeof(n->hostname), "%s-%02x%02x", CONFIG_OUTLET_HOSTNAME, mac[4], mac[5]);
    strlcpy(n->tz, CONFIG_OUTLET_TZ, sizeof(n->tz));
    strlcpy(n->ntp, CONFIG_OUTLET_NTP_SERVER, sizeof(n->ntp));
    strlcpy(n->ssid, CONFIG_OUTLET_WIFI_SSID, sizeof(n->ssid));
    strlcpy(n->password, CONFIG_OUTLET_WIFI_PASSWORD, sizeof(n->password));
}

static void terminate(char *s, size_t size) { s[size - 1] = 0; }

static void net_clamp(settings_net_t *n)
{
    terminate(n->ssid, sizeof(n->ssid));
    terminate(n->password, sizeof(n->password));
    terminate(n->hostname, sizeof(n->hostname));
    terminate(n->tz, sizeof(n->tz));
    terminate(n->ntp, sizeof(n->ntp));
    terminate(n->mqtt_uri, sizeof(n->mqtt_uri));
    terminate(n->mqtt_user, sizeof(n->mqtt_user));
    terminate(n->mqtt_pass, sizeof(n->mqtt_pass));

    // Hostname: letters, digits and '-' only (it is used in DNS names and MQTT topics).
    size_t len = 0;
    for (char *p = n->hostname; *p; p++) {
        char c = *p;
        if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
        bool ok = (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '-';
        if (ok) n->hostname[len++] = c;
    }
    n->hostname[len] = 0;
    if (len == 0 || !n->tz[0] || !n->ntp[0]) {
        settings_net_t d;
        net_defaults(&d);
        if (len == 0) strlcpy(n->hostname, d.hostname, sizeof(n->hostname));
        if (!n->tz[0]) strlcpy(n->tz, d.tz, sizeof(n->tz));
        if (!n->ntp[0]) strlcpy(n->ntp, d.ntp, sizeof(n->ntp));
    }
}

static void outlet_defaults(settings_outlet_t *o)
{
    memset(o, 0, sizeof(*o));
    // As before: after a power cut the relay returns to its last state unless
    // the user chose otherwise (decided 2026-12-10). Saved settings keep theirs.
    o->power_on = POWER_ON_RESTORE;
    o->zc_enable = 1;
    o->zc_lead_on_us = 8000;  // HF105F-1 operate time, to be tuned on a scope
    o->zc_lead_off_us = 5000; // release time
    o->overload_a = 16.0f;    // 80 % of a 20 A branch circuit
    o->overload_s = 10;
    o->price_per_kwh = 0.15f;
    o->log_period_min = SETTINGS_LOG_PERIOD_DEFAULT;
    o->restart_delay_s = SETTINGS_RESTART_DELAY_DEFAULT;
    o->min_off_s = 0;
    o->expect_w = 0;
    o->expect_s = SETTINGS_EXPECT_S_DEFAULT;
}

// Version 1 of the outlet settings: everything before log_period_min.
typedef struct {
    uint8_t  power_on;
    uint8_t  zc_enable;
    uint16_t overload_s;
    uint32_t zc_lead_on_us;
    uint32_t zc_lead_off_us;
    float    overload_a;
    float    price_per_kwh;
} settings_outlet_v1_t;

// Version 2: version 1 plus the log period.
typedef struct {
    settings_outlet_v1_t v1;
    uint16_t log_period_min;
    uint16_t reserved;
} settings_outlet_v2_t;

static float clampf(float v, float lo, float hi, float fallback)
{
    if (!isfinite(v)) return fallback;
    return v < lo ? lo : (v > hi ? hi : v);
}

static void outlet_clamp(settings_outlet_t *o)
{
    if (o->power_on > POWER_ON_RESTORE) o->power_on = POWER_ON_OFF;
    o->zc_enable = o->zc_enable ? 1 : 0;
    if (o->zc_lead_on_us > 30000) o->zc_lead_on_us = 30000;
    if (o->zc_lead_off_us > 30000) o->zc_lead_off_us = 30000;
    o->overload_a = clampf(o->overload_a, 0.0f, SETTINGS_OVERLOAD_MAX_A, 16.0f);
    if (o->overload_s < 1) o->overload_s = 1;
    if (o->overload_s > 600) o->overload_s = 600;
    o->price_per_kwh = clampf(o->price_per_kwh, 0.0f, 100.0f, 0.0f);
    if (o->log_period_min < 1) o->log_period_min = 1;
    if (o->log_period_min > 60) o->log_period_min = 60;
    if (o->restart_delay_s > 600) o->restart_delay_s = 600;
    if (o->min_off_s > 600) o->min_off_s = 600;
    if (o->expect_w != 0 && o->expect_w < 5) o->expect_w = 5;
    if (o->expect_w > 2000) o->expect_w = 2000;
    if (o->expect_s < 5) o->expect_s = 5;
    if (o->expect_s > 600) o->expect_s = 600;
    o->reserved = 0;
}

static void cal_defaults(settings_cal_t *c)
{
    c->v_gain = c->i_gain = c->p_gain = 1.0f;
}

static void cal_clamp(settings_cal_t *c)
{
    c->v_gain = clampf(c->v_gain, 0.5f, 2.0f, 1.0f);
    c->i_gain = clampf(c->i_gain, 0.5f, 2.0f, 1.0f);
    c->p_gain = clampf(c->p_gain, 0.5f, 2.0f, 1.0f);
}

static void sched_defaults(settings_sched_t *s) { memset(s, 0, sizeof(*s)); }

static void sched_clamp(settings_sched_t *s)
{
    for (int i = 0; i < SETTINGS_SCHED_MAX; i++) {
        sched_entry_t *e = &s->e[i];
        e->enabled = e->enabled ? 1 : 0;
        e->days &= 0x7F;
        if (e->hour > 23) e->hour = 23;
        if (e->minute > 59) e->minute = 59;
        e->action = e->action ? 1 : 0;
    }
}

// ---------------------------------------------------------------------------
// NVS blobs: [header][payload]
// ---------------------------------------------------------------------------
#define MAX_PAYLOAD sizeof(settings_net_t)

static esp_err_t blob_save(const char *key, uint16_t version, const void *data, size_t size)
{
    uint8_t buf[sizeof(blob_hdr_t) + MAX_PAYLOAD];
    blob_hdr_t hdr = { .version = version, .size = (uint16_t)size };
    memcpy(buf, &hdr, sizeof(hdr));
    memcpy(buf + sizeof(hdr), data, size);

    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NS, NVS_READWRITE, &h);
    if (err == ESP_OK) {
        err = nvs_set_blob(h, key, buf, sizeof(hdr) + size);
        if (err == ESP_OK) err = nvs_commit(h);
        nvs_close(h);
    }
    if (err != ESP_OK) ESP_LOGW(TAG, "saving '%s' failed: %s", key, esp_err_to_name(err));
    return err;
}

static bool blob_load(const char *key, uint16_t version, void *data, size_t size)
{
    uint8_t buf[sizeof(blob_hdr_t) + MAX_PAYLOAD];
    size_t len = sizeof(buf);
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READONLY, &h) != ESP_OK) return false;
    esp_err_t err = nvs_get_blob(h, key, buf, &len);
    nvs_close(h);
    if (err != ESP_OK || len != sizeof(blob_hdr_t) + size) return false;
    blob_hdr_t hdr;
    memcpy(&hdr, buf, sizeof(hdr));
    if (hdr.version != version || hdr.size != size) return false;
    memcpy(data, buf + sizeof(hdr), size);
    return true;
}

static void notify(settings_group_t group)
{
    for (int i = 0; i < s_n_listeners; i++) s_listeners[i].cb(group, s_listeners[i].ctx);
}

// ---------------------------------------------------------------------------
// Public API
// ---------------------------------------------------------------------------
esp_err_t settings_init(void)
{
    s_lock = xSemaphoreCreateMutex();
    if (!s_lock) return ESP_ERR_NO_MEM;

    if (blob_load("net", VER_NET, &s_net, sizeof(s_net))) {
        net_clamp(&s_net);
    } else {
        ESP_LOGI(TAG, "network settings: defaults");
        net_defaults(&s_net);
        s_missing |= 1u << SETTINGS_NET;
    }
    settings_outlet_v1_t v1;
    settings_outlet_v2_t v2;
    if (blob_load("outlet", VER_OUTLET, &s_outlet, sizeof(s_outlet))) {
        outlet_clamp(&s_outlet);
    } else if (blob_load("outlet", 2, &v2, sizeof(v2))) {
        // Saved by an older firmware: keep what was set, defaults for what is new.
        outlet_defaults(&s_outlet);
        memcpy(&s_outlet, &v2.v1, sizeof(v2.v1));
        s_outlet.log_period_min = v2.log_period_min;
        outlet_clamp(&s_outlet);
    } else if (blob_load("outlet", 1, &v1, sizeof(v1))) {
        outlet_defaults(&s_outlet);
        memcpy(&s_outlet, &v1, sizeof(v1));
        outlet_clamp(&s_outlet);
    } else {
        outlet_defaults(&s_outlet);
        s_missing |= 1u << SETTINGS_OUTLET;
    }
    if (blob_load("cal", VER_CAL, &s_cal, sizeof(s_cal))) {
        cal_clamp(&s_cal);
    } else {
        cal_defaults(&s_cal);
        s_missing |= 1u << SETTINGS_CAL;
    }
    if (blob_load("sched", VER_SCHED, &s_sched, sizeof(s_sched))) {
        sched_clamp(&s_sched);
    } else {
        sched_defaults(&s_sched);
        s_missing |= 1u << SETTINGS_SCHED;
    }
    ESP_LOGI(TAG, "hostname %s, Wi-Fi %s", s_net.hostname, s_net.ssid[0] ? s_net.ssid : "(not set up)");
    return ESP_OK;
}

#define GETTER(name, type, var)                         \
    void settings_get_##name(type *out)                 \
    {                                                   \
        xSemaphoreTake(s_lock, portMAX_DELAY);          \
        *out = var;                                     \
        xSemaphoreGive(s_lock);                         \
    }

#define SETTER(name, type, var, key, ver, group)                    \
    esp_err_t settings_set_##name(const type *in)                   \
    {                                                               \
        type v = *in;                                               \
        name##_clamp(&v);                                           \
        xSemaphoreTake(s_lock, portMAX_DELAY);                      \
        var = v;                                                    \
        esp_err_t err = blob_save(key, ver, &v, sizeof(v));         \
        xSemaphoreGive(s_lock);                                     \
        notify(group);                                              \
        return err;                                                 \
    }

GETTER(net, settings_net_t, s_net)
GETTER(outlet, settings_outlet_t, s_outlet)
GETTER(cal, settings_cal_t, s_cal)
GETTER(sched, settings_sched_t, s_sched)

SETTER(net, settings_net_t, s_net, "net", VER_NET, SETTINGS_NET)
SETTER(outlet, settings_outlet_t, s_outlet, "outlet", VER_OUTLET, SETTINGS_OUTLET)
SETTER(cal, settings_cal_t, s_cal, "cal", VER_CAL, SETTINGS_CAL)
SETTER(sched, settings_sched_t, s_sched, "sched", VER_SCHED, SETTINGS_SCHED)

uint8_t settings_missing_groups(void) { return s_missing; }
void settings_restored(void) { s_missing = 0; }

void settings_on_change(settings_cb_t cb, void *ctx)
{
    if (!cb || s_n_listeners >= MAX_LISTENERS) return;
    s_listeners[s_n_listeners].cb = cb;
    s_listeners[s_n_listeners].ctx = ctx;
    s_n_listeners++;
}

// Small values next to the blobs, written on their own.
static uint32_t get_u32(const char *key, uint32_t fallback)
{
    uint32_t v = fallback;
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READONLY, &h) != ESP_OK) return fallback;
    nvs_get_u32(h, key, &v);
    nvs_close(h);
    return v;
}

// Writes only when the value changes (flash wear).
static void set_u32(const char *key, uint32_t v)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) != ESP_OK) return;
    uint32_t old = ~v;
    if (nvs_get_u32(h, key, &old) != ESP_OK || old != v) {
        nvs_set_u32(h, key, v);
        nvs_commit(h);
    }
    nvs_close(h);
}

bool settings_get_relay_last(void)
{
    uint8_t v = 0;
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READONLY, &h) != ESP_OK) return false;
    nvs_get_u8(h, "relay", &v);
    nvs_close(h);
    return v != 0;
}

uint32_t settings_get_relay_last_epoch(void) { return get_u32("relay_t", 0); }

void settings_set_relay_last(bool on, uint32_t epoch)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) != ESP_OK) return;
    uint8_t old = 0xFF;
    nvs_get_u8(h, "relay", &old);
    if (old != (on ? 1 : 0)) nvs_set_u8(h, "relay", on ? 1 : 0);
    nvs_set_u32(h, "relay_t", epoch);
    nvs_commit(h);
    nvs_close(h);
}

void settings_get_trip(uint8_t *cause, float *amps)
{
    uint32_t c = get_u32("trip_c", 0);
    uint32_t bits = get_u32("trip_a", 0);
    float a;
    memcpy(&a, &bits, sizeof(a));
    if (c > 255) c = 0;
    if (!isfinite(a) || a < 0.0f || a > 1000.0f) a = 0.0f;
    if (cause) *cause = (uint8_t)c;
    if (amps) *amps = a;
}

void settings_set_trip(uint8_t cause, float amps)
{
    uint32_t bits;
    memcpy(&bits, &amps, sizeof(bits));
    set_u32("trip_a", cause ? bits : 0);
    set_u32("trip_c", cause); // the cause last: it is what makes the latch
}

bool settings_get_stuck(void) { return get_u32("stuck", 0) != 0; }
void settings_set_stuck(bool stuck) { set_u32("stuck", stuck ? 1 : 0); }

void settings_set_setup_request(void)
{
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) != ESP_OK) return;
    nvs_set_u8(h, "setup", 1);
    nvs_commit(h);
    nvs_close(h);
}

bool settings_take_setup_request(void)
{
    uint8_t v = 0;
    nvs_handle_t h;
    if (nvs_open(NVS_NS, NVS_READWRITE, &h) != ESP_OK) return false;
    if (nvs_get_u8(h, "setup", &v) == ESP_OK && v) {
        nvs_erase_key(h, "setup");
        nvs_commit(h);
    }
    nvs_close(h);
    return v != 0;
}
