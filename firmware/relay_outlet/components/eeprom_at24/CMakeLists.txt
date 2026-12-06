idf_component_register(
    SRCS "eeprom_at24.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_driver_i2c i2c_bus
)
