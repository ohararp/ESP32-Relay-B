#include "live_buf.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "esp_heap_caps.h"
#include "esp_log.h"

static const char *TAG = "live_buf";

static meter_rec_t *s_ring;
static size_t s_cap;   // capacity in samples
static size_t s_head;  // next write index
static size_t s_count; // valid samples
static SemaphoreHandle_t s_lock;

static uint16_t clamp_u16(double v)
{
    if (!(v > 0)) return 0;
    return v > 65535.0 ? 65535 : (uint16_t)(v + 0.5);
}

meter_rec_t meter_rec_make(uint32_t epoch, float power_w, float voltage_v, float current_a,
                           float pf, double energy_kwh, int relay_on)
{
    double wh = energy_kwh * 1000.0;
    meter_rec_t r = {
        .epoch = epoch,
        .power_dw = clamp_u16(power_w * 10.0),
        .volt_dv = clamp_u16(voltage_v * 10.0),
        .curr_ma = clamp_u16(current_a * 1000.0),
        .flags = relay_on ? METER_REC_RELAY_ON : 0,
        .pf_pct = (uint8_t)(pf <= 0 ? 0 : (pf >= 1 ? 100 : (int)(pf * 100.0f + 0.5f))),
        .energy_wh = wh <= 0 ? 0 : (wh > 4294967295.0 ? 0xFFFFFFFFu : (uint32_t)wh),
    };
    return r;
}

esp_err_t live_buf_init(size_t bytes)
{
    s_lock = xSemaphoreCreateMutex();
    if (!s_lock) return ESP_ERR_NO_MEM;

    size_t cap = bytes / sizeof(meter_rec_t);
    if (cap < 64) cap = 64;

    // Prefer PSRAM; fall back to a modest internal-RAM ring if absent.
    s_ring = heap_caps_malloc(cap * sizeof(meter_rec_t), MALLOC_CAP_SPIRAM);
    if (s_ring) {
        ESP_LOGI(TAG, "%u samples in PSRAM (%u KB)", (unsigned)cap,
                 (unsigned)(cap * sizeof(meter_rec_t) / 1024));
    } else {
        cap = 4096; // 64 KB internal fallback: about 11 h at one sample per 10 s
        s_ring = heap_caps_malloc(cap * sizeof(meter_rec_t), MALLOC_CAP_8BIT);
        if (!s_ring) return ESP_ERR_NO_MEM;
        ESP_LOGW(TAG, "PSRAM unavailable; using %u samples in internal RAM", (unsigned)cap);
    }
    s_cap = cap;
    s_head = 0;
    s_count = 0;
    return ESP_OK;
}

void live_buf_push(const meter_rec_t *rec)
{
    if (!s_ring) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    s_ring[s_head] = *rec;
    s_head = (s_head + 1) % s_cap;
    if (s_count < s_cap) s_count++;
    xSemaphoreGive(s_lock);
}

size_t live_buf_count(void) { return s_count; }
size_t live_buf_capacity(void) { return s_cap; }

uint32_t live_buf_oldest_epoch(void)
{
    uint32_t e = 0;
    if (!s_ring) return 0;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    if (s_count) {
        size_t idx = (s_head + s_cap - s_count) % s_cap;
        e = s_ring[idx].epoch;
    }
    xSemaphoreGive(s_lock);
    return e;
}

void live_buf_query(uint32_t start, uint32_t end, live_rec_cb cb, void *ctx)
{
    if (!s_ring || !cb) return;
    xSemaphoreTake(s_lock, portMAX_DELAY);
    size_t idx = (s_head + s_cap - s_count) % s_cap; // oldest
    for (size_t i = 0; i < s_count; i++) {
        const meter_rec_t *r = &s_ring[idx];
        if (r->epoch >= start && r->epoch < end) cb(ctx, r);
        idx = (idx + 1) % s_cap;
    }
    xSemaphoreGive(s_lock);
}
