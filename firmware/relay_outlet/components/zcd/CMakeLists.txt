idf_component_register(
    SRCS "zcd.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_driver_gpio esp_timer
)
