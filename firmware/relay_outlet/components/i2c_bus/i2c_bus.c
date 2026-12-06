#include "i2c_bus.h"

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "esp_log.h"

static const char *TAG = "i2c_bus";

static i2c_master_bus_handle_t s_bus;
static SemaphoreHandle_t s_mutex;

esp_err_t i2c_bus_init(int sda_gpio, int scl_gpio)
{
    if (s_bus) {
        return ESP_OK; // already initialised
    }

    s_mutex = xSemaphoreCreateMutex();
    if (!s_mutex) {
        return ESP_ERR_NO_MEM;
    }

    i2c_master_bus_config_t cfg = {
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .i2c_port = -1, // auto-select a free port
        .sda_io_num = sda_gpio,
        .scl_io_num = scl_gpio,
        .glitch_ignore_cnt = 7,
        .intr_priority = 0,
        .trans_queue_depth = 0, // synchronous (blocking) transactions
        // Board already has 4.7k pull-ups; internal pull-ups left OFF.
        .flags.enable_internal_pullup = false,
    };

    esp_err_t err = i2c_new_master_bus(&cfg, &s_bus);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "i2c_new_master_bus failed: %s", esp_err_to_name(err));
        return err;
    }
    ESP_LOGI(TAG, "I2C master bus up on SDA=%d SCL=%d", sda_gpio, scl_gpio);
    return ESP_OK;
}

esp_err_t i2c_bus_add_device(uint16_t addr7, uint32_t scl_hz,
                             i2c_master_dev_handle_t *out_dev)
{
    i2c_device_config_t dev = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = addr7,
        .scl_speed_hz = scl_hz,
    };
    return i2c_master_bus_add_device(s_bus, &dev, out_dev);
}

i2c_master_bus_handle_t i2c_bus_get(void)
{
    return s_bus;
}

esp_err_t i2c_bus_probe(uint16_t addr7)
{
    i2c_bus_lock();
    esp_err_t err = i2c_master_probe(s_bus, addr7, 50);
    i2c_bus_unlock();
    return err;
}

void i2c_bus_lock(void)
{
    xSemaphoreTake(s_mutex, portMAX_DELAY);
}

void i2c_bus_unlock(void)
{
    xSemaphoreGive(s_mutex);
}
