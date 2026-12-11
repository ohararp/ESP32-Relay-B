idf_component_register(
    SRCS "scheduler.c"
    INCLUDE_DIRS "include"
    REQUIRES settings relay_ctrl sntp_time esp_timer cores
)
