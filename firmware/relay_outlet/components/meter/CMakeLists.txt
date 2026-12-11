idf_component_register(
    SRCS "meter.c"
    INCLUDE_DIRS "include"
    REQUIRES live_buf storage bl0937 eeprom_at24 relay_ctrl settings sntp_time zcd esp_timer cores
)
