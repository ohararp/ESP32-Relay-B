// ESP32-Relay-B rev B pin map. The one place for every GPIO in this firmware.
// Source of truth: firmware/README.md ("Pin map (rev B)").
#pragma once

// Relay K1 through Q1. Active high; a 10k pull-down keeps it off during boot.
#define BOARD_RELAY_GPIO        1

// BL0937B power meter, through optocouplers U8 / U9 / U10.
#define BOARD_CF_GPIO           14  // active power pulses, non-inverting
#define BOARD_CF1_GPIO          15  // current or voltage RMS pulses, non-inverting
#define BOARD_SEL_GPIO          16  // INVERTED by U10: GPIO high = SEL low = current mode

// Zero-crossing detector (LTV-814): high for ~1.5 ms centred on each crossing.
#define BOARD_ZCD_GPIO          18

// Side buttons, to GND, internal pull-ups.
#define BOARD_BTN_A_GPIO        41
#define BOARD_BTN_B_GPIO        42
#define BOARD_BTN_C_GPIO        40

// LEDs
#define BOARD_LED_GPIO          21  // green status LED, active high
#define BOARD_RGB_GPIO          48  // SK6805-EC15, WS2812 timing

// I2C: Qwiic J5 / J6, OLED port J7, AT24CS32 EEPROM. 4.7k pull-ups on the board.
#define BOARD_I2C_SDA_GPIO      8
#define BOARD_I2C_SCL_GPIO      9
#define BOARD_EEPROM_ADDR       0x50
#define BOARD_OLED_ADDR         0x3C

// microSD on SPI
#define BOARD_SD_MOSI_GPIO      11
#define BOARD_SD_SCK_GPIO       12
#define BOARD_SD_MISO_GPIO      13
#define BOARD_SD_CS_GPIO        10
#define BOARD_SD_CD_GPIO        38  // card detect, low = card present
