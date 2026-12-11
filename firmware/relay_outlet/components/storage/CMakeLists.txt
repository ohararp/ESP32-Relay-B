idf_component_register(
    SRCS "storage.c"
    INCLUDE_DIRS "include"
    REQUIRES sd_log live_buf
    PRIV_REQUIRES cores settings esp_timer ds3231 net_wifi esp_driver_tsens
)
