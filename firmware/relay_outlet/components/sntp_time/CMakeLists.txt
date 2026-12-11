idf_component_register(
    SRCS "sntp_time.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_netif lwip settings ds3231 cores
)
