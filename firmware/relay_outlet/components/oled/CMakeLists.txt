idf_component_register(
    SRCS "oled.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_driver_i2c i2c_bus esp_timer nvs_flash
)
