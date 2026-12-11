// ESP32-Relay-B metered outlet firmware: start-up.
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "sdkconfig.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "mdns.h"
#include "nvs_flash.h"

#include "bl0937.h"
#include "board.h"
#include "bringup.h"
#include "cores.h"
#include "ds3231.h"
#include "eeprom_at24.h"
#include "i2c_bus.h"
#include "live_buf.h"
#include "meter.h"
#include "mqtt_ha.h"
#include "net_wifi.h"
#include "oled.h"
#include "relay_ctrl.h"
#include "scheduler.h"
#include "rgb.h"
#include "sd_log.h"
#include "settings.h"
#include "sim_signals.h"
#include "sntp_time.h"
#include "storage.h"
#include "ui.h"
#include "web_server.h"
#include "zcd.h"

static const char *TAG = "app";

static void gpio_setup(void)
{
    gpio_config_t led = {
        .pin_bit_mask = 1ULL << BOARD_LED_GPIO,
        .mode = GPIO_MODE_OUTPUT,
    };
    gpio_config(&led);

    gpio_config_t btn = {
        .pin_bit_mask = (1ULL << BOARD_BTN_A_GPIO) | (1ULL << BOARD_BTN_B_GPIO) |
                        (1ULL << BOARD_BTN_C_GPIO),
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&btn);
}

static void probe_bus(void)
{
    int found = 0;
    for (uint16_t addr = 0x08; addr <= 0x77; addr++) {
        if (i2c_bus_probe(addr) == ESP_OK) {
            ESP_LOGI(TAG, "I2C device at 0x%02X", addr);
            found++;
        }
    }
    ESP_LOGI(TAG, "I2C scan: %d device(s)", found);
}

// Buttons B + C held at power-up: start the Wi-Fi setup access point.
static bool setup_requested(void)
{
    for (int i = 0; i < 10; i++) { // must stay held for 1 s
        if (gpio_get_level(BOARD_BTN_B_GPIO) != 0 || gpio_get_level(BOARD_BTN_C_GPIO) != 0) {
            return false;
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    return true;
}

static void mdns_start(void)
{
    settings_net_t net;
    settings_get_net(&net);
    if (mdns_init() != ESP_OK) {
        ESP_LOGW(TAG, "mDNS init failed");
        return;
    }
    mdns_hostname_set(net.hostname);
    mdns_instance_name_set("ESP32 Relay B outlet");
    mdns_service_add(NULL, "_http", "_tcp", 80, NULL, 0);
    ESP_LOGI(TAG, "mDNS up: http://%s.local/", net.hostname);
}

// If this is a freshly uploaded image, confirm it so the bootloader keeps it.
// Reaching here means start-up completed without a crash.
static void confirm_ota_image(void)
{
    const esp_partition_t *running = esp_ota_get_running_partition();
    esp_ota_img_states_t state;
    if (esp_ota_get_state_partition(running, &state) == ESP_OK &&
        state == ESP_OTA_IMG_PENDING_VERIFY) {
        if (esp_ota_mark_app_valid_cancel_rollback() == ESP_OK) {
            ESP_LOGI(TAG, "new firmware confirmed (running from %s)", running->label);
        }
    }
}

void app_main(void)
{
    relay_ctrl_init(BOARD_RELAY_GPIO); // relay off before anything else runs

    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);
    ESP_ERROR_CHECK(settings_init());

    gpio_setup();
    // The zero-cross and meter inputs are the only GPIO interrupts. Their
    // service is installed on the power core, away from Wi-Fi and the network;
    // handlers added below run there whichever core adds them.
    ESP_ERROR_CHECK(cores_install_gpio_isr());
    ESP_ERROR_CHECK(zcd_init(BOARD_ZCD_GPIO));
    ESP_ERROR_CHECK(bl0937_init(BOARD_CF_GPIO, BOARD_CF1_GPIO, BOARD_SEL_GPIO));
    sim_signals_start(); // does nothing unless the bench-test option is set

    if (i2c_bus_init(BOARD_I2C_SDA_GPIO, BOARD_I2C_SCL_GPIO) == ESP_OK) {
        probe_bus();
        eeprom_at24_init();
        ds3231_init(); // optional RTC (U4)
        oled_init();
    }
    // With an RTC the time is known from here on, with or without a network.
    sntp_time_setup_tz();
    sntp_time_bootstrap_from_rtc();
    rgb_init(BOARD_RGB_GPIO);

    const sd_log_config_t sd = {
        .mosi = BOARD_SD_MOSI_GPIO,
        .miso = BOARD_SD_MISO_GPIO,
        .sck = BOARD_SD_SCK_GPIO,
        .cs = BOARD_SD_CS_GPIO,
        .cd = BOARD_SD_CD_GPIO,
        .max_freq_khz = CONFIG_OUTLET_SD_MAX_FREQ_KHZ,
    };
    sd_log_init(&sd);
    ESP_ERROR_CHECK(live_buf_init((size_t)CONFIG_OUTLET_LIVE_RING_KB * 1024));
    storage_start(); // mounts the card and does every write to it, on the system core

    ESP_ERROR_CHECK(meter_init()); // before the relay starts: it records every switch
    relay_ctrl_start(); // applies the power-on state
    bl0937_start();
    meter_start();
    scheduler_start();
    ui_start();

    bool setup = settings_take_setup_request(); // from the menu, before the last restart
    ESP_ERROR_CHECK(net_wifi_start(setup_requested() || setup));
    sntp_time_start();
    ESP_ERROR_CHECK(web_server_start());
    mdns_start();
    mqtt_ha_start(); // does nothing until a broker is set on the web page
    confirm_ota_image();
    bringup_start(); // board checks: in the log after 20 s, on the web page at any time

    ESP_LOGI(TAG, "relay_outlet started");
}
