idf_component_register(
    SRCS "relay_ctrl.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_system esp_driver_gpio esp_timer settings zcd cores esp_driver_gptimer
)
