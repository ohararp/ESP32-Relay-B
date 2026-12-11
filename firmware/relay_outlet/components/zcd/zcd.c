#include "zcd.h"
#include "zc_track.h"

#include "sdkconfig.h"
#include "freertos/FreeRTOS.h"
#include "driver/gpio.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_timer.h"

static const char *TAG = "zcd";

static DRAM_ATTR zc_track_t s_track;
static DRAM_ATTR int s_gpio = -1;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;

static void IRAM_ATTR zcd_isr(void *arg)
{
    int64_t now = esp_timer_get_time();
    bool level = gpio_get_level(s_gpio) != 0;
    portENTER_CRITICAL_ISR(&s_mux);
    zc_track_edge(&s_track, level, now);
    portEXIT_CRITICAL_ISR(&s_mux);
}

static zc_track_t snapshot(void)
{
    portENTER_CRITICAL(&s_mux);
    zc_track_t t = s_track;
    portEXIT_CRITICAL(&s_mux);
    return t;
}

esp_err_t zcd_init(int gpio)
{
    zc_track_init(&s_track);
    s_gpio = gpio;
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << gpio,
#if CONFIG_OUTLET_SIM_SIGNALS
        .mode = GPIO_MODE_INPUT_OUTPUT, // the signal simulator drives this pin
#else
        .mode = GPIO_MODE_INPUT,        // 10k pull-up on the board
#endif
        .intr_type = GPIO_INTR_ANYEDGE,
    };
    esp_err_t err = gpio_config(&io);
    if (err == ESP_OK) err = gpio_isr_handler_add(gpio, zcd_isr, NULL);
    if (err != ESP_OK) ESP_LOGE(TAG, "init failed: %s", esp_err_to_name(err));
    return err;
}

bool zcd_mains_present(void)
{
    zc_track_t t = snapshot();
    return zc_track_locked(&t, esp_timer_get_time());
}

float zcd_freq_hz(void)
{
    zc_track_t t = snapshot();
    return zc_track_freq_mhz(&t, esp_timer_get_time()) / 1000.0f;
}

int64_t zcd_next_crossing(int64_t after_us)
{
    zc_track_t t = snapshot();
    return zc_track_next(&t, esp_timer_get_time(), after_us);
}

uint32_t zcd_count(void)
{
    return snapshot().count;
}

int64_t zcd_crossing_age_us(void)
{
    zc_track_t t = snapshot();
    if (t.last_cross == 0) return INT64_MAX;
    return esp_timer_get_time() - t.last_cross;
}

void zcd_get_stats(zcd_stats_t *out)
{
    zc_track_t t = snapshot();
    out->locked = zc_track_locked(&t, esp_timer_get_time());
    out->count = t.count;
    out->width_us = t.width_us;
    out->refused = t.refused;
    out->refused_width_us = t.refused_width_us;
}
