#include "access.h"
#include "access_logic.h"

#include "freertos/FreeRTOS.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"

static const char *TAG = "access";

static access_t s_access;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;

void access_code_new(void)
{
    uint32_t r = esp_random();
    access_t a;
    access_new(&a, r, esp_timer_get_time());
    portENTER_CRITICAL(&s_mux);
    s_access = a;
    portEXIT_CRITICAL(&s_mux);
    ESP_LOGW(TAG, "access code %s, good for 5 minutes", a.code);
}

uint32_t access_code_get(char *buf, size_t len)
{
    portENTER_CRITICAL(&s_mux);
    access_t a = s_access;
    portEXIT_CRITICAL(&s_mux);
    uint32_t left = access_left_s(&a, esp_timer_get_time());
    if (buf && len) strlcpy(buf, left ? a.code : "", len);
    return left;
}

bool access_code_check(const char *given)
{
    portENTER_CRITICAL(&s_mux);
    bool ok = access_check(&s_access, given, esp_timer_get_time());
    portEXIT_CRITICAL(&s_mux);
    return ok;
}
