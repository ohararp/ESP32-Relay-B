idf_component_register(
    SRCS "app_main.c" "ui.c"
    INCLUDE_DIRS "."
    REQUIRES
        nvs_flash
        esp_driver_gpio
        i2c_bus
        rgb
        zcd
        relay_ctrl
        settings
        net_wifi
        sntp_time
        mdns
        app_update
)
