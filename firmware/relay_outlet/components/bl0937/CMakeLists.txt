idf_component_register(
    SRCS "bl0937.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_driver_gpio esp_timer settings cores
)
