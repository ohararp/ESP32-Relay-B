idf_component_register(
    SRCS "access.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_timer
    PRIV_REQUIRES esp_hw_support
)
