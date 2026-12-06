idf_component_register(
    SRCS "sd_log.c"
    INCLUDE_DIRS "include"
    REQUIRES live_buf fatfs esp_driver_sdspi esp_driver_spi esp_driver_gpio sdmmc
)
