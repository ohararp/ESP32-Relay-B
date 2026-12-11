# relay_outlet: metered, networked outlet firmware (ESP-IDF)

Firmware that makes the ESP32-Relay-B board (rev B) a general-purpose switched outlet with power metering:

- **Local control**: three side buttons and the lid display (1.3" SH1106, 128 x 64).
- **Web page** on the local network: relay button and countdown timer, live readings, history chart
  (2 hours / day / week), energy per day, weekly schedule, settings, calibration, CSV log download, firmware upload.
- **Metering** with the BL0937B: power, voltage, current, power factor, energy (lifetime and per day), cost.
- **Zero-cross switching**: the relay is driven one operate / release time ahead of a predicted mains zero crossing.
- **Logging** to the microSD card, one CSV per day, and a 15-day history in RAM for the charts.
- **MQTT** with Home Assistant discovery (off until a broker is set).
- **Wi-Fi setup** through the outlet's own access point.
- **Clock** from the optional RTC, from NTP, or from a browser, with a configurable time zone.
- **Behaviours**: state after a power cut, schedules, countdown timer, overload cutoff.

The Qwiic ports are not used. The pin map, the meter scale factors and the hardware bring-up order are in
[`../README.md`](../README.md); the one place for GPIO numbers in the code is `main/board.h`.

> **Status (2026-12-06): written before the boards arrived.** Everything builds, the pure logic is unit-tested on the
> host and the web page has been exercised against a mock device, but **nothing has run on hardware yet**: not the
> display layout, the SD card, Wi-Fi setup, firmware upload, MQTT, or the zero-cross and meter timing. Expect to tune
> at bring-up; the checklist is at the end of this file.

<table align="center">
  <tr>
    <td align="center" valign="top"><img src="../../docs/web-desktop.png" alt="Outlet web page on a desktop browser" width="600"><br><sub>The web page on a desktop browser</sub></td>
    <td align="center" valign="top"><img src="../../docs/web-phone.png" alt="Outlet web page on a phone" width="225"><br><sub>The same page on a phone</sub></td>
  </tr>
</table>

Both images are rendered from the real page files with simulated data (`tools/render_web.sh`, which starts the
mock device and drives headless Chrome); they are not screenshots of a running outlet.

## Build and flash

Developed on **ESP-IDF v6.1.1**; v6.0 or later is accepted (`main/idf_component.yml`) and the same code built
without warnings on v6.0 as well. Both versions can be installed side by side with the Espressif Installation
Manager; v6.0 can stay the selected default for other projects.

```sh
. ~/.espressif/tools/activate_idf_v6.1.1.sh
cd firmware/relay_outlet
idf.py build
idf.py -p /dev/cu.usbmodemXXXX flash monitor  # first flash over USB-C: hold BOOT, tap RESET
```

Later updates go through **Device > Firmware update** on the web page (`build/relay_outlet.bin`). A new image that
does not finish start-up is rolled back by the bootloader. A restart from the web page or after an upload puts the
relay back in its previous state, but it is open for about two seconds while the chip restarts.

To build with a second ESP-IDF version side by side, give it its own build directory:
`idf.py -B build-v6.0 -D SDKCONFIG=build-v6.0/sdkconfig build`. CMake warnings about an unexpected `Icon` file in
`managed_components` come from Google Drive's folder icons and are harmless.

## First start: Wi-Fi

With no network saved the outlet starts an open access point named after its hostname (`relay-b-xxxx`, the last four
digits come from the MAC address, so several outlets can coexist). Join it, open `http://192.168.4.1/`, pick the
network and enter the password. The outlet restarts and is then at `http://relay-b-xxxx.local/`. The display shows
these instructions while in setup mode.

To change the network later: hold **B + C** while powering up, or use the menu item *Wi-Fi setup*.
For bench work the network can be compiled in instead (`idf.py menuconfig` > *Relay Outlet Configuration* >
*Bench only: Wi-Fi network name*); it is used only while nothing has been saved.

## Add the outlet to an iPhone home screen

The web page can sit on the home screen like an app: its own icon (the bolt logo), full screen without Safari's
address bar, and its own entry in the app switcher. Nothing is installed from the App Store; the icon opens the page
that the outlet serves.

1. Connect the iPhone to the **same Wi-Fi network** as the outlet.
2. Open **Safari** and go to the outlet's address, `http://relay-b-xxxx.local/` (the name is on the display's
   Network page; the numeric address shown there works too).
3. The first time, iOS may ask whether Safari may find devices on the local network: allow it.
4. Tap the **Share** button (the square with the arrow), scroll down and tap **Add to Home Screen**.
5. The name is filled in with the outlet's hostname; change it if you like ("Shop outlet") and tap **Add**.
6. Open it from the new icon. It starts on the relay button and live readings; scroll for the charts, schedule and
   settings.

Good to know:

- **Home network only.** The icon loads the page from the outlet each time, so away from home (or with Wi-Fi off) it
  shows a "cannot connect" page. There are no notifications and nothing works offline.
- **One icon per outlet.** Repeat the steps for each outlet; give them different names.
- **After renaming an outlet** (Settings > Name on the network) its address changes: delete the old icon and add it
  again. Prefer the `.local` name over the numeric address, which can change when the router hands out a new one.
- **Coming back to the app** refreshes the readings at once; iOS pauses the page while it is in the background.
- **To remove it**, press and hold the icon and choose *Remove App*. Nothing is stored on the phone.
- **Android**: Chrome's menu > *Add to Home screen* does the same.

Not yet tried on an iPhone: the page declares itself a full-screen web app and was checked at phone width in Chrome,
but whether iOS opens it without browser bars over plain HTTP is to be confirmed with a running outlet.

The icon source is `components/web_server/www/icon.svg`; regenerate the PNGs with
`rsvg-convert -w 180 -h 180 icon.svg -o apple-touch-icon.png` and `rsvg-convert -w 512 -h 512 icon.svg -o icon-512.png`.

## Buttons and display

| Button | Normal | In the menu |
|---|---|---|
| **A** | Toggle the relay. After an overload trip the first press only clears the trip. | + |
| **B** | Next page. Hold 1.5 s: settings menu. | Next item. Hold 1.5 s: save and leave. |
| **C** | Graph page: next range (1 h / 24 h / 7 d). Other pages: display off. Hold 1.5 s: close the SD card. | - |

Pages: **Power** (watts in large digits, volts, amps, power factor, frequency), **Energy** (today, cost, total,
on-time), **Graph** (mean power as bars), **Network** (name, address, Wi-Fi, time, MQTT, SD card, mains).
Menu: state after a power cut, countdown timer, overload limit, display policy, Wi-Fi setup. The menu saves and
closes after 15 s without a press.

**Display preservation.** The panel switches off 2 minutes after the last button press (the time is a setting;
*Display: Always on* disables it). Any button lights it again: B and C then only wake it, while A also switches the
relay, so the outlet can always be operated blind. An overload trip lights it once; the Wi-Fi setup instructions
stay up for 10 minutes after start-up. While lit, the whole picture moves by one pixel every minute through a
5 x 2 pattern (up to 4 px right, 1 px down) so no pixel shows the same content for long; the pages are laid out
inside 124 x 63 px so nothing is cut off. An open web page no longer keeps the display on.

RGB LED: green = idle and healthy, blue = relay on, yellow = no Wi-Fi, clock or SD card, red blinking = overload trip.
The green LED blinks once a second while the firmware runs.

## Behaviour details

- **After a power cut**: stay off (default), switch on, or return to the previous state.
- **Schedule**: up to 8 entries (time, on or off, weekdays), evaluated once per minute of local time and only while
  the clock is set. An entry that falls in the hour skipped by a daylight-saving change does not run that day.
- **Countdown timer**: switches on now and off after the chosen time; switching off any other way cancels it.
- **Overload cutoff**: opens the relay when the current stays above the limit (default 16 A) for the delay
  (default 10 s) and latches. Clear it with button A or on the web page. This is a convenience, not a safety device:
  the branch breaker protects the wiring, and the 20 A path has no fuse on the board.
- **Clock**: three sources, shown on the Network page and under *Device* on the web page.
  - *RTC*: if a DS3231 (U4, with its coin cell) is fitted it is found at start-up and the time is known at once,
    with or without a network. Every NTP sync is written back to it. An RTC whose oscillator-stop flag is set
    (new chip, empty cell) is ignored until NTP or a browser sets it. R5 is not needed.
  - *NTP*: whenever the outlet has internet access.
  - *Browser*: a browser that opens the page while the outlet has no time hands over its own; this works in setup
    mode without internet. *Device > Set clock from this device* does the same on demand.
  While the time is not set, nothing is logged and schedules do not run; switching, the countdown timer and energy
  counting work normally. The time is never guessed from the last known value after a power cut.
- **Energy total**: kept in the EEPROM (written every 0.01 kWh, at most once a minute, and when the relay opens),
  so a power cut loses at most a minute of energy.
- **Switching rate**: at most one switch per second.
- **Repeated restarts**: if the firmware restarts three times in a row without being asked to (crash, watchdog,
  brown-out), the relay stays off whatever the power-cut setting says, so a fault cannot switch the load every few
  seconds. Button A or the web page switches it on again; the count clears after five minutes of running or a
  power cut.

## SD card

FAT32. Files in `/logs`:

| File | Content |
|---|---|
| `YYYY-MM-DD.csv` | `epoch,iso8601,relay,power_w,voltage_v,current_a,pf,energy_kwh,freq_hz`. A row when the power changes by 1 W or 2 % (at most every 5 s), on every switch, and at least every 5 min. |
| `daily.csv` | `date,energy_kwh,cost,on_minutes`, one line per finished day. |
| `events.csv` | `epoch,iso8601,relay,source` for every switch (button, web, mqtt, schedule, timer, overload, boot). |

The card can be pulled at any time; hold C first for a clean close. A new card is mounted automatically. After a
restart the charts are refilled from the last 7 days on the card.

## Calibration

The meter reads within the tolerance of the shunt, divider and reference (a few percent) out of the box. To
calibrate: connect a steady resistive load (100 W lamp or a heater) and a reference meter, open *Calibration* on
the web page, type what the reference shows for volts, amps and watts, and apply. The three gains are stored.
First check at bring-up: the voltage must read about 120 V. A reading of a few volts means the SEL polarity is
inverted (see `SEL_LEVEL_CURRENT` in `components/bl0937/bl0937.c`).

Zero-cross timing: *Settings > Relay closing time / opening time* are the relay's mechanical delays (defaults 8 ms
and 5 ms). Tune them with a scope on the load side so the contact closes at the voltage zero.

## MQTT and Home Assistant

Set *MQTT broker* on the web page (for example `mqtt://192.168.1.10:1883`), optionally user and password; the outlet
restarts and appears in Home Assistant as one device with a switch, the meter sensors and an overload indicator.

| Topic | |
|---|---|
| `<hostname>/status` | `online` / `offline` (last will), retained |
| `<hostname>/state` | JSON: `relay`, `overload`, `power`, `voltage`, `current`, `power_factor`, `energy`, `energy_today`, `frequency`, `rssi`, `source`; every 10 s and on every switch |
| `<hostname>/relay/set` | `ON`, `OFF` or `TOGGLE` |

## Security

There is no login. Anyone on the local network can switch the relay, change settings and upload firmware, and the
setup access point is open. Requests that change something must carry the header `X-Outlet: 1` and must be addressed
to the outlet itself (its numeric address, its hostname or `hostname.local`), which stops a web page on another site
from driving the outlet through a visitor's browser; it is not authentication. A consequence: a name the router
made up for the outlet (`relay-b-xxxx.lan` and the like) shows the page but cannot change anything; use the `.local`
name or the address. Keep the outlet off untrusted networks. The MQTT password is stored unencrypted in flash.

## Code map

| Component | Role |
|---|---|
| `main/` | `app_main.c` start-up order, `board.h` pins, `ui.c` buttons / display pages / LEDs, `sim_signals.c` bench signals |
| `settings` | Everything changeable, as versioned NVS blobs: network, outlet, calibration, schedule |
| `zcd`, `relay_ctrl` | Zero-cross tracker and the only code that drives the relay |
| `bl0937`, `meter` | Pulse measurement; power, energy, cost, overload, logging decisions |
| `live_buf`, `sd_log`, `eeprom_at24` | Chart history in PSRAM, SD card files, energy checkpoint |
| `scheduler` | Weekly schedule and countdown timer |
| `oled`, `rgb`, `i2c_bus` | Display driver and status LED |
| `net_wifi`, `web_server`, `mqtt_ha` | Network |
| `sntp_time`, `ds3231` | Clock: optional RTC, NTP, browser |

Program flow charts: [`docs/hmi-flow.md`](docs/hmi-flow.md) (start-up, buttons, display pages, LEDs) and
[`docs/power-flow.md`](docs/power-flow.md) (pulse and meter tasks, relay control, scheduler, what is stored and
when). They are drawn from the code: a change to behaviour updates the matching chart in the same change.

`i2c_bus`, `rgb`, and parts of `eeprom_at24`, `net_wifi`, `sntp_time`, `sd_log`, `oled`, `live_buf` and `web_server`
come from the [attic-logger](https://github.com/ohararp/attic-logger) firmware.

## Tests and tools

```sh
make -C test/host test            # unit tests of the pure logic, plain C on the host
python3 tools/mock_device.py      # the web page with simulated data at http://localhost:8080/
tools/render_web.sh               # re-render docs/web-desktop.png and docs/web-phone.png (needs Google Chrome)
```

Host tests cover the meter scale factors against `../README.md`, frequency measurement, the zero-cross tracker,
energy checkpoint selection and corruption, overload timing, the SD logging decision, schedule evaluation, the
display's burn-in shift, and the web server's form decoding and Host header check.

**Bench build without the board** (`sdkconfig.sim`): generates 120 V / 8.333 A / 1000 W / 60 Hz on the meter and
zero-cross inputs from inside the chip, so the firmware can run on a bare ESP32-S3 module or the YD-ESP32-S3
breakout (same pin map). **Never flash it to the ESP32-Relay-B board**: the pins would drive against the
optocouplers. On a board that runs attic_logger it overwrites part of that firmware's EEPROM sample history.

```sh
idf.py -B build-sim -D SDKCONFIG=build-sim/sdkconfig -D "SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.sim" build
```

## Open items for the next firmware pass

**1. Assign the processor cores (first thing to do when this firmware is next worked on).** Today no task names a
core: every `xTaskCreate` in this project leaves the choice to the system. The meter pulse and zero-cross
interrupts and the relay timer interrupt all sit on core 0, because `app_main` installs them there, and core 0 is
also where the Wi-Fi driver is pinned. The goal (set 2026-12-10): the power interrupts are kept apart from all
networking and, as far as the system allows, from the operating system's task scheduler; SD card writes happen on
core 0, handed over through a firmware write queue.

| Core 1: power only | Core 0: everything else |
|---|---|
| GPIO interrupts for CF, CF1 and the zero-cross detector | Wi-Fi driver, lwIP, system events, mDNS (Wi-Fi is already there) |
| Relay timer interrupt (`relay_zc`) | Web server (`httpd`), MQTT client and `mqtt_pub` |
| Pulse task `bl0937`, meter task `meter` (calculation only) | **Storage writer task (new): every SD card write** |
| | `sched`, `ui`, `oled`, `rtc_wb` |

**The task scheduler.** FreeRTOS schedules each core separately and its tick interrupt (100 Hz) runs on both, so
it cannot be taken off core 1. What can be done is to leave it nothing to do there: with only the pulse and meter
tasks pinned to core 1, no other task can be switched in, and the two that remain are short and periodic. The
power interrupts already preempt tasks; what can still delay them is a critical section or the tick on the same
core. To be checked at that point: the interrupt level the GPIO service and the relay timer are allocated at
(a higher level is held off by less), and that nothing pinned to core 1 holds a long critical section.

**Scheduled SD writes.** The meter task stops touching the card. It decides, as now, which rows are due (a row
when the power changes, at most every 5 s) and posts each to a queue; it never waits for the card. A storage
writer task pinned to core 0 keeps the rows in RAM and appends them to the day file in one go on a fixed period.
Asked for on 2026-12-10: periodic appends to the daily log, about every 10 minutes, balancing how fresh the file
is against wear on the card; and the board must work fully with no card fitted, logging simply being off.

- **Period: 10 minutes by default (decided 2026-12-10), as a setting.** One append and one `fsync` per period:
  144 card writes a day instead of up to 17 000 today. The row rule stays, so the file keeps its detail; only the
  moment of writing changes. At most 120 rows wait in RAM (about 10 kB).
- **1 to 5 minutes is also acceptable** when fresher files matter more: 1 440 to 288 writes a day. Rough
  worst-case estimate, not a measurement: if a poor card rewrites a whole 4 MB block per sync, 1 minute is about
  6 GB a day, or some 7 years on a 16 GB card good for 1 000 rewrite cycles; 10 minutes is decades. Do not go
  below 1 minute. Past that point the period is chosen by how much log a power cut may lose, not by wear, and
  fewer writes also mean fewer chances of a cut during a write, the usual way FAT cards fail. For an outlet that
  runs for years use a "high endurance" or industrial card.
- **What a power cut costs:** up to 10 minutes of day-log rows, and so up to 10 minutes at the end of the charts
  after the restart (they are reloaded from the card). The energy total is not affected: it is in the EEPROM.
- **No card, card closed or card full: logging is off and nothing else changes.** The queue is emptied and its
  rows dropped (counted, shown on the web page), the meter task is never held up, and metering, switching,
  schedules, the display, the web page and MQTT carry on. This is already how the firmware behaves without a card
  and must stay true with the queue. A card put in later is mounted and logging resumes at the next period.
- **Early flush:** hold C ("close the SD card"), before a restart or firmware upload, at the day change (so each
  day file is complete and `daily.csv` gets its line), and when the buffer is nearly full.
- **Switch events** (`events.csv`) are rare. Proposal: write them with the next periodic append, plus an early
  flush on an overload trip, so the reason for a trip is on the card at once.
- Mounting a new card, the 7-day reload after start-up, and file downloads / deletes from the web page go
  through the same task or at least run on core 0, so core 1 never waits on the card. A download asks for a
  flush first, so the file handed out is current.
- The EEPROM energy checkpoint is an I2C write on a bus shared with the display and the RTC. The same queue can
  carry it (suggestion, not yet decided); a forced checkpoint on switch-off must still be written promptly.

How to move the rest, as far as it has been worked out (nothing of this is done or tested):

- The GPIO interrupt service runs on the core that calls `gpio_install_isr_service()`. Call it, `zcd_init()` and
  `bl0937_init()` from a short task pinned to core 1 instead of from `app_main`.
- The relay timer uses the `esp_timer` interrupt dispatch, whose core is `CONFIG_ESP_TIMER_ISR_AFFINITY` (CPU0 now).
  Moving it moves every `esp_timer` interrupt callback; check what else depends on it first.
- Tasks: `xTaskCreatePinnedToCore()` in `bl0937.c`, `meter.c`, `scheduler.c`, `ui.c`, `mqtt_ha.c`, `sntp_time.c`;
  `config.core_id` for the web server; `CONFIG_LWIP_TCPIP_TASK_AFFINITY` and `CONFIG_MQTT_TASK_CORE_SELECTION` in
  `sdkconfig.defaults`.
- The meter task and the web server share locks (latest reading, history ring, relay events). Keep those
  sections short so a web request on core 0 cannot hold up the meter task on core 1.
- Afterwards update figure 15 of the system flow page and the flow charts in `docs/` (the meter task loop and the
  storage table change), extend the host tests to the queue policy (period, early flush, no card), and add a check to the bring-up list: pulse
  and zero-cross timing jitter with a firmware upload, a busy web page and a slow SD card.

**2. Running without a network (asked for on 2026-12-10).** The requirement: with no network the relay keeps
working from its saved settings, and the outlet keeps re-checking the saved network, because after a power cut
the router may come up minutes after the outlet. The firmware already does this by design: start-up sets the relay
from the saved power-up rule before Wi-Fi is started and never waits for it; settings, schedule and calibration
are read from flash; the schedule runs from the RTC; a lost connection is retried at once, then after 1, 2, 4, 8
and 16 s, then every 30 s without limit; MQTT reconnects by itself. Two changes to make:

- **Default power-up rule "As before"** instead of "Stay off" (`POWER_ON_RESTORE` in `components/settings`), so
  that after a power cut the relay returns to its last state unless the user chose otherwise. Outlets that
  already have saved settings keep theirs. The hold-off after three unplanned restarts stays as it is. Update the
  README text, the settings page default and figure 4 of the system flow page with it.
- **Random jitter on the Wi-Fi retry** (`components/net_wifi/net_wifi.c`): spread each delay by a random part,
  for example 50 to 100 % of the step, so several outlets do not all hit a recovering router at the same moment.
  Keep the 30 s ceiling and keep retrying for ever.

Deliberately not done: opening the setup access point by itself when the network stays away (it is open and can
switch the relay; it still needs B + C at power-up or the menu item), and restarting after a long time offline
(every restart opens the relay for about two seconds).

**3. Overload and over-current (decided on 2026-12-10).** The outlet is meant for a 20 A branch circuit. Today the
cutoff is one stage (RMS current above the limit for the delay) and the latch is a flag in RAM. Changes to make:

- **Limit**: the default stays 16 A for 10 s. The limit is settable up to 20 A and no higher, on the device menu
  (already off, 5 to 20 A) and on the web page (now accepts 30 A: cap it at 20 A, in `settings.c` as well).
- **Second stage from the chip's over-current flag.** Above about 36 A (fixed by the chip and the 1 mΩ shunt, not
  settable) the BL0937B replaces its pulses with a steady 7.8 kHz square wave. Normal CF stays below about 1.5 kHz
  at 20 A and 120 V, so a pulse spacing that means more than about 5 kHz can only be the flag. Detect it in the
  pulse interrupt from a few edges in a row and trip at once, without the delay. Check first in the BL0937B
  datasheet on which pin the flag appears (CF as remembered, not verified) and what it does when the current
  falls again. Pulses seen while the flag is up are not energy and must not be counted. The first stage has a
  blind spot this stage does not: CF1 is shared, so the current is measured for 3 s out of every 6 s.
- **Latch kept through a restart.** Save the latch in the ESP32 flash (NVS in `components/settings`, next to the
  last relay state; not the I2C EEPROM, so it does not depend on the bus shared with the display and the clock
  chip and is read before that bus is up) with its cause (overload or over-current) and the
  current at the trip, and restore it at start-up before the power-up rule runs, so a power cut, a firmware
  upload, a restart or a crash cannot clear a trip or switch a tripped outlet back on.
- **Show the cause**: for example "Overload 17.2 A" or "Over-current" on the display, the web page, the MQTT
  state and in `events.csv`.
- **Clearing** stays a deliberate act with no automatic retry, and clearing never switches the relay on. It is
  allowed at the device (button A) and remotely: the web page has it, MQTT does not, so add a "Clear overload"
  button entity for Home Assistant.
- **Board temperature**: read the DS3231 sensor (`ds3231_temperature()` exists, nothing calls it) and the ESP32-S3
  internal sensor, and for now only log them: two new columns in the daily SD log, one per sensor. No warning and
  no trip on temperature. Both sit on the low-voltage side, far from the relay and the terminals: they show a case
  that is hot overall, not one hot contact. The logged values at 16 A and 20 A are what a later decision on a
  warning or a trip would be based on.

Afterwards extend the host tests (flag detection from pulse spacing, latch save and restore, limit cap), update
"Behaviour details" above, `docs/power-flow.md`, `docs/hmi-flow.md` and the system flow page, and add to the
bring-up list: the flag on a real over-current, and a trip that survives a power cut.

**4. Logging additions (decided on 2026-12-10, ideas taken from the SparkFun DataLogger IoT documentation).** Do
these together with the storage task of item 1, since they change the same code.

- **Health columns in the day log**: add uptime in seconds and Wi-Fi signal strength in dBm (empty when not
  connected) to each row of `YYYY-MM-DD.csv`, next to the two temperature columns of item 3, so a log explains a
  restart or a network dropout by itself. New columns go at the end of the row. A day file that was started with
  the old header keeps its old columns until the next day; the reload of the last 7 days must accept both.
- **Settings backup on the card**: write the outlet settings, schedule and calibration to `/logs/settings.json`
  when they are saved, and offer the same file as a download and an upload on the web page, which also copies the
  settings to a second outlet. Leave the Wi-Fi and MQTT passwords out of the file. Restore from it at start-up
  only if the settings in flash fail their check, never over valid settings. With no card nothing is written and
  nothing else changes.
- **Free card space**: the web page already shows free and total space under *Device*. Add a warning there, a
  yellow RGB state and an MQTT value when the card is nearly full (for example under 5 % or 50 MB), and stop
  logging cleanly before the card is full: rows are dropped and counted as with no card, and logging resumes by
  itself when space is freed.

Also say under "SD card" above that a card sold as exFAT (most cards over 32 GB) has to be reformatted as FAT32.
Not taken: a password on the log download (the page has no login anywhere; decide that for the whole page).

## Bring-up checklist (not done yet)

1. USB only, no mains: boots, display pages (auto-off, wake on any button, the picture stepping one pixel a minute), buttons, relay clicks from button A, I2C scan shows 0x50 and 0x3C,
   SD card mounts, Wi-Fi setup, web page, firmware upload and a rollback with a deliberately bad image.
2. Mains, no load, lid on: voltage about 120 V, mains frequency 60 Hz on the Network page, relay switches are
   logged as "zero-cross".
3. 100 W lamp: power, current, power factor; calibrate; pull the plug and check the energy total survives.
4. Scope on the load: tune the closing and opening times.
5. Leave it running for a day: day file, `daily.csv` at midnight, week chart after a restart, Home Assistant entities.

## Licence

MIT, see [`../LICENSE`](../LICENSE). Chart.js (`components/web_server/www/chart.min.js`) is MIT under its own notice;
the display font is public domain.
