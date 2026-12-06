idf_component_register(
    SRCS "app_main.c" "ui.c" "sim_signals.c"
    INCLUDE_DIRS "."
    REQUIRES
        nvs_flash
        esp_driver_gpio
        i2c_bus
        rgb
        zcd
        relay_ctrl
        bl0937
        eeprom_at24
        ds3231
        meter
        live_buf
        sd_log
        oled
        scheduler
        web_server
        mqtt_ha
        esp_timer
        esp_driver_ledc
        settings
        net_wifi
        sntp_time
        mdns
        app_update
)
