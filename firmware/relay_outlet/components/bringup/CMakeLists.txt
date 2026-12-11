idf_component_register(
    SRCS "bringup.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_timer
    PRIV_REQUIRES cores zcd bl0937 meter relay_ctrl sd_log eeprom_at24 ds3231 oled net_wifi sntp_time
                  settings nvs_flash esp_hw_support spi_flash esp_system esp_driver_tsens
)
