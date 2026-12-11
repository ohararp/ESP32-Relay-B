#include "cores.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "esp_intr_alloc.h"
#include "esp_log.h"
#include <stdlib.h>
#include <string.h>

static const char *TAG = "cores";

static int s_gpio_isr_core = -1;

typedef struct {
    esp_err_t (*fn)(void *arg);
    void *arg;
    esp_err_t result;
    SemaphoreHandle_t done;
} run_t;

static void run_task(void *arg)
{
    run_t *r = arg;
    r->result = r->fn(r->arg);
    xSemaphoreGive(r->done);
    vTaskDelete(NULL);
}

esp_err_t cores_run_on(int core, esp_err_t (*fn)(void *arg), void *arg)
{
    run_t r = { .fn = fn, .arg = arg, .result = ESP_FAIL };
    r.done = xSemaphoreCreateBinary();
    if (!r.done) return ESP_ERR_NO_MEM;
    if (xTaskCreatePinnedToCore(run_task, "core_setup", 4096, &r, 10, NULL, core) != pdPASS) {
        vSemaphoreDelete(r.done);
        return ESP_ERR_NO_MEM;
    }
    xSemaphoreTake(r.done, portMAX_DELAY);
    vSemaphoreDelete(r.done);
    return r.result;
}

static esp_err_t install_gpio_isr(void *arg)
{
    // The service belongs to the core this runs on. IRAM: flash writes
    // (settings, logs, firmware upload) do not delay the handlers. Level 3:
    // they are not held up by the tick or by other level 1 interrupts.
    esp_err_t err = gpio_install_isr_service(ESP_INTR_FLAG_IRAM | ESP_INTR_FLAG_LEVEL3);
    if (err == ESP_OK) s_gpio_isr_core = xPortGetCoreID();
    return err;
}

esp_err_t cores_install_gpio_isr(void)
{
    esp_err_t err = cores_run_on(CORE_POWER, install_gpio_isr, NULL);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "GPIO interrupt service: %s", esp_err_to_name(err));
    } else {
        ESP_LOGI(TAG, "GPIO interrupts on core %d", s_gpio_isr_core);
    }
    return err;
}

int cores_gpio_isr_core(void) { return s_gpio_isr_core; }

static int by_core_then_name(const void *a, const void *b)
{
    const cores_task_t *x = a, *y = b;
    // Pinned cores first (0, 1), "any core" last.
    int cx = x->core < 0 ? 99 : x->core, cy = y->core < 0 ? 99 : y->core;
    if (cx != cy) return cx - cy;
    return strcmp(x->name, y->name);
}

int cores_task_list(cores_task_t *out, int max)
{
    UBaseType_t n = uxTaskGetNumberOfTasks() + 4; // a few may start meanwhile
    TaskStatus_t *st = malloc(n * sizeof(TaskStatus_t));
    if (!st) return 0;
    n = uxTaskGetSystemState(st, n, NULL);
    int count = 0;
    for (UBaseType_t i = 0; i < n && count < max; i++) {
        cores_task_t *t = &out[count++];
        strlcpy(t->name, st[i].pcTaskName, sizeof(t->name));
        BaseType_t core = xTaskGetCoreID(st[i].xHandle);
        t->core = (core == CORE_SYSTEM || core == CORE_POWER) ? (int8_t)core : -1;
        t->priority = (uint8_t)st[i].uxCurrentPriority;
        uint32_t free_b = (uint32_t)st[i].usStackHighWaterMark * sizeof(StackType_t);
        t->stack_free = free_b > UINT16_MAX ? UINT16_MAX : (uint16_t)free_b;
    }
    free(st);
    qsort(out, (size_t)count, sizeof(out[0]), by_core_then_name);
    return count;
}
