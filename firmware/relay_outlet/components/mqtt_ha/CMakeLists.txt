idf_component_register(
    SRCS "mqtt_ha.c"
    INCLUDE_DIRS "include"
    REQUIRES mqtt esp_app_format settings relay_ctrl meter net_wifi cores storage zcd
)
