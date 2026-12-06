idf_component_register(
    SRCS "app_main.c"
    INCLUDE_DIRS "."
    REQUIRES
        nvs_flash
        esp_driver_gpio
        i2c_bus
        rgb
        settings
        net_wifi
        sntp_time
        mdns
        app_update
)
