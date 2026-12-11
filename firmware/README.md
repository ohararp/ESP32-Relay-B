# ESP32-Relay-B firmware notes

The board carries a bare ESP32-S3-WROOM-1 (N16R8) with native USB, so anything that targets a DevKitC-1 style
board runs here: the `relay_outlet` ESP-IDF project in this folder (a metered, networked outlet with a web page,
display UI, SD logging and MQTT: see [`relay_outlet/README.md`](relay_outlet/README.md)), ESPHome
(`esphome/esp32-relay-b.yaml`), the `attic_logger` ESP-IDF project, or Arduino.
First flash over USB-C (hold BOOT, tap RESET, release BOOT; both are side buttons at the LV edge, right of the microSD), then OTA.

## Pin map (rev B)

| Function | GPIO | Notes |
|---|---|---|
| Relay drive (K1 via Q1) | 1 | Active high. 10k pull-down keeps the relay off during boot. |
| BL0937B CF (active power pulses) | 14 | Optocoupler U8, emitter follower, non-inverting, 2.2k pull-down. |
| BL0937B CF1 (I/V rms pulses) | 15 | Optocoupler U9, non-inverting. |
| BL0937B SEL | 16 | Optocoupler U10, common emitter: **inverted** (GPIO high = SEL low = current mode). |
| Zero-crossing detector | 18 | LTV-814 across L-N through 2 x 47k. Output high in a ~1.5 ms window centred on each crossing, low otherwise; 120 pulses/s at 60 Hz. 10k pull-up. |
| Buttons A / B / C | 41 / 42 / 40 | Side-actuated, to GND, use internal pull-ups. |
| Status LED (green) | 21 | Active high through 1k. |
| RGB LED SK6805-EC15 | 48 | WS2812 timing, 3.3 V supply. |
| I2C SDA / SCL | 8 / 9 | Qwiic J5/J6, OLED port J7 (GND, 3V3, SCL, SDA), AT24CS32 EEPROM (0x50), DS3231MZ (0x68; populated in the design, left out of fab release 1). 4.7k pull-ups. |
| SPI MOSI / SCK / MISO | 11 / 12 / 13 | microSD (edge mounted, push-push). |
| SD CS / card detect | 10 / 38 | |
| RTC INT/SQW | 17 | Only if U4 is fitted (R5 pull-up footprint, DNP). |
| UART0 TX / RX | 43 / 44 | Test pads TP1 / TP2 (GND on TP3). |
| Spare (header J8, not populated) | 2, 4, 5, 6, 7, 39, 47 | Plus 3V3, GND, VIN. |

Not used: GPIO0 (BOOT button only), 3, 45, 46 (strapping), 35-37 (octal PSRAM), 19/20 (USB D-/D+).

## Metering (BL0937B)

U7 is the **BL0937B** (LCSC C2905202; the original BL0937 C94616 is end-of-life). Same SOP-8 pinout, same pulse
interface and formulas, but the on-chip reference is **1.1 V** instead of 1.218 V, the pulse width is 36 µs instead of
38 µs, the SEL pull-down is 56 kΩ and the over-current pulse is 7.8 kHz (36 A with the 1 mΩ shunt). SEL = 0 selects
current RMS on CF1, SEL = 1 voltage RMS; SEL settles within 10 µs. Shunt 1 mΩ in Neutral, divider 5 x 470 kΩ / 1 kΩ
(ratio 2351).

Pulse scale with this board's values (Vref = 1.1 V):

| Output | Formula (datasheet) | Scale | Example |
|---|---|---|---|
| CF, active power | F = 1721506 · V(V) · V(I) / Vref² | **0.605 Hz per W** (1.652 J per pulse, 2.18 M pulses per kWh) | 100 W lamp: 60.5 Hz; 2400 W: 1452 Hz |
| CF1, voltage (SEL = 1) | F = 15397 · V(V) / Vref | **5.95 Hz per V** | 120 V: 714 Hz |
| CF1, current (SEL = 0) | F = 94638 · V(I) / Vref | **86.0 Hz per A** | 20 A: 1721 Hz |

V(V) = Vmains / 2351, V(I) = I · 0.001 Ω. For the old BL0937 (1.218 V) the scales are 0.494 Hz/W, 5.38 Hz/V, 77.7 Hz/A.

ESPHome `hlw8012` (model `BL0937`) hardcodes the 1.218 V reference, so feed it scaled parameters instead of the physical
ones: `voltage_divider: 2123` (2351 · 1.1 / 1.218) and `current_resistor: 0.001107` (0.001 · 1.218 / 1.1); the power
multiplier then scales by (1.1 / 1.218)² automatically. SEL: ESPHome drives the pin high for current mode (HLW8012
polarity); the BL0937B wants SEL low for current, and U10 already inverts, so the pin is **not** inverted in the YAML
(a directly wired BL0937 would need `inverted: true`). Check at bring-up: the voltage sensor must read about 120, not
a few volts, otherwise the modes are swapped. Calibrate against a resistive load (100 W incandescent lamp and a
reference meter) with `calibrate_linear`; the three gains absorb the shunt, divider and reference tolerances.

Custom firmware: timestamp CF / CF1 rising edges in a GPIO ISR, frequency = (edges − 1) / (t_last − t_first) per
window, energy = lifetime CF count · 1.652 J (persist the count), toggle SEL on a timer and discard the first second
after each toggle.

## Zero-cross switching

The ZCD gives a symmetric pulse around every mains zero crossing. Firmware recipe (ESP-IDF, `esp_timer` + GPIO ISR):

1. ISR on both edges of GPIO18: record t_rise and t_fall; crossing time t0 = (t_rise + t_fall) / 2; period T from
   successive crossings (8.333 ms at 60 Hz). Keep a running average; ignore glitches shorter than 300 µs.
2. To switch at a crossing: compute the next crossing t_n = t0 + k·T that satisfies t_n - now > lead, then arm a
   one-shot timer for t_n - lead and toggle GPIO1 in the callback.
3. `lead` is the relay's mechanical delay: HF105F-1 operate ≤ 15 ms / release ≤ 10 ms typical, so start with
   lead_on = 8 ms, lead_off = 5 ms and tune with a scope (or minimise the inrush spike seen on the CF pulse rate).
4. Lamps / resistive loads: close at the voltage zero. Motors: closing near the voltage peak gives less inrush; opening
   near the current zero (which lags) minimises arcing. Expose the target phase as a setting.

ESPHome: the stock `gpio` switch does not do this; wrap steps 1-3 in a small external component that exposes a
`switch` and subscribe `relay` to it. The `pulse_counter` sensor in the YAML only checks that the ZCD is alive.

## relay_outlet (ESP-IDF)

`relay_outlet/` implements the two recipes above (pulse timestamps in GPIO interrupts with SEL cycling, and
zero-cross timed switching with separate closing / opening lead times) together with the web page, display, SD card
logs, schedules and MQTT. It was written before the boards arrived and has not run on hardware yet. It checks the
board itself at start-up (*Device > Board checks* on its web page, and the serial log), which covers most of the
bring-up order below; its README has those checks, the staged system tests and `tools/system_test.py`.

## attic_logger (ESP-IDF)

`CONFIG_ATTIC_FAN_GPIO` defaults to 1, matching the relay. Add metering by counting edges on GPIO14/15 with the
`pulse_cnt` driver and toggling GPIO16 (inverted); add the ZCD ISR on GPIO18 as above.

## Bring-up order

1. USB only, no mains: flash, relay clicks when toggled (coil runs from the USB 5 V through the ORing diode), buttons,
   LEDs, I2C scan (0x50 EEPROM, 0x3C OLED if connected), SD card.
2. Mains connected, no load, lid on: 5 V rail at C14 (≈4.6 V after the diode is normal), Wi-Fi, voltage reading
   (~120 V), ZCD rate ≈ 120 Hz.
3. Resistive load (lamp), then a motor with RS1/RS2/CS1 populated.
