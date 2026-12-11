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

> **Status (2026-12-11): written before the boards arrived.** Everything builds, the pure logic is unit-tested on the
> host (13 test programs) and the web page has been exercised against a mock device, but **nothing has run on
> hardware yet**: not the display layout, the SD card, Wi-Fi setup, firmware upload, MQTT, or the zero-cross and
> meter timing. Thirteen of the fourteen open items further down are in the code on the same terms. Expect to tune
> at bring-up: the firmware checks the board itself (*Device > Board checks* on the web page, and in the serial
> log 20 s after start-up), and the staged system tests at the end of this file take it from there.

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

With no network saved the outlet starts an access point named after its hostname (`relay-b-xxxx`, the last four
digits come from the MAC address, so several outlets can coexist). Its password is 8 digits made at random on every
start and shown on the display (and in the serial log, for a board without a display). Join it, open
`http://192.168.4.1/`, pick the network and enter that network's password. The outlet restarts and is then at
`http://relay-b-xxxx.local/`. The display shows these instructions while in setup mode.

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
| **A** | Toggle the relay. After a trip the first press only clears the trip. During the minimum off time it shows the seconds left. | + |
| **B** | Next page. Hold 1.5 s: settings menu; on the Network page: show the access code for the web page. | Next item. Hold 1.5 s: save and leave. |
| **C** | Graph page: next range (1 h / 24 h / 7 d). Other pages: display off. Hold 1.5 s: close the SD card. | - |

Pages: **Power** (watts in large digits, volts, amps, power factor, frequency), **Energy** (today, cost, total,
on-time), **Graph** (mean power as bars), **Network** (name, address, Wi-Fi, time, MQTT, SD card, mains frequency
with the width of the zero-cross pulse).
The top row of the Power page says ON or OFF, or the reason the outlet is off or needs attention: `OVERLOAD 17.2A`,
`OVER-CURRENT`, `METER FAULT`, `CONTACT STUCK`, `NO LOAD`. Its bottom row shows a wait that is running (`On in 12s`
after a power cut, `Off time 25s`), the countdown, who switched last, and with the relay on whether the load draws
(`load drawing` / `no load seen`).
Menu: state after a power cut, restart delay, minimum off time, countdown timer, overload limit, display policy,
Wi-Fi setup. The menu saves and closes after 15 s without a press.

**Display preservation.** The panel switches off 2 minutes after the last button press (the time is a setting;
*Display: Always on* disables it). Any button lights it again: B and C then only wake it, while A also switches the
relay, so the outlet can always be operated blind. A trip or an alarm lights it once; the Wi-Fi setup instructions
stay up for 10 minutes after start-up. While lit, the whole picture moves by one pixel every minute through a
5 x 2 pattern (up to 4 px right, 1 px down) so no pixel shows the same content for long; the pages are laid out
inside 124 x 63 px so nothing is cut off. An open web page no longer keeps the display on.

RGB LED: green = idle and healthy, blue = relay on, yellow = no Wi-Fi, clock or SD card, the card nearly full, or
mains voltage without a zero-cross lock; red blinking = a trip is latched; red steady = contact stuck or no load.
The green LED blinks once a second while the firmware runs.

## Behaviour details

- **After a power cut**: return to the previous state (default, "As before"), switch on, or stay off. An outlet
  whose settings were saved by an earlier firmware keeps the rule it had.
- **Without a network**: the relay, the schedule (with the clock chip), the buttons, the display and the meter
  do not depend on it. Start-up sets the relay before Wi-Fi is started and never waits for it. A lost connection
  is retried at once, then after steps of 1, 2, 4, 8 and 16 s, then every 30 s for as long as it takes; each
  wait is a random 50 to 100 % of its step, so several outlets do not all return to a recovering router in the
  same instant. The setup access point is never opened by itself.
- **Schedule**: up to 8 entries (time, on or off, weekdays), evaluated once per minute of local time and only while
  the clock is set. An entry that falls in the hour skipped by a daylight-saving change does not run that day.
  An entry that passed while the outlet had no power or no clock is caught up once when the clock is known again,
  unless someone has switched the relay since that entry was due.
- **Countdown timer**: switches on now and off after the chosen time; switching off any other way cancels it.
- **After a power cut, the wait**: the rule above acts after the *restart delay* (default 5 s, plus up to 2 s at
  random so several outlets do not close together), counted with the mains present; a second interruption starts
  it again. Someone at the outlet or its page can switch at once; a schedule entry waits. Not applied after a
  restart from the web page or a firmware upload.
- **Minimum off time** (off by default, up to 600 s): after the relay opens it cannot be closed again until the
  time has passed, whoever asks. Button, web page and MQTT are told how long; the schedule and the countdown wait
  and then switch. For motors and compressors. Opening is never delayed.
- **Mains lost while the processor runs** (USB connected, or a short interruption): no zero crossing for 60 ms
  opens the relay drive, so the contact cannot close on returning power at an unknown point of the cycle, and
  saves the energy total at once. When the mains is back the power-up rule and the restart delay apply as after a
  power cut. One missed zero-cross pulse does not count.
- **Trips**: three things open the relay and latch. *Overload*: the current stays above the limit (default 16 A,
  at most 20 A) for the delay (default 10 s). *Over-current*: the meter chip's own signal, about 36 A, no delay.
  *Meter fault*: the relay is on and the meter has stopped reporting for 3 s, so the cutoff would be blind. The
  latch, its cause and the current at the trip are kept in flash: no restart, power cut or firmware upload clears
  a trip. Clear it with button A, on the web page or from Home Assistant; clearing never switches on. This is a
  convenience, not a safety device: the branch breaker protects the wiring, and the 20 A path has no fuse on the
  board.
- **Alarms** (the relay is not switched): *Contact stuck*: the relay is off and the load still draws more than 5 W
  for 5 s; kept through a restart, clears by itself when the power reads zero. *No load*: optional (*Settings >
  Expect a load*), for a load that always draws when on: power below the set minimum for the set time. It cannot
  tell "the relay did not close" from "the load has failed or is unplugged".
- **Has the relay closed?** With the relay on the display and the page say *load drawing* once power flows. The
  voltage cannot show it (it is measured ahead of the contact), so with nothing drawn nothing is known.
- **Watchdog**: the pulse task and the meter task report to the task watchdog; if either stops for 5 s the chip
  restarts, and the rule on repeated restarts below applies.
- **Clock**: three sources, shown on the Network page and under *Device* on the web page.
  - *RTC*: if a DS3231 (U4, with its coin cell) is fitted it is found at start-up and the time is known at once,
    with or without a network. Every NTP sync is written back to it. An RTC whose oscillator-stop flag is set
    (new chip, empty cell) is ignored until NTP or a browser sets it. R5 is not needed.
  - *NTP*: whenever the outlet has internet access.
  - *Browser*: a browser that opens the page while the outlet has no time hands over its own; this works in setup
    mode without internet. *Device > Set clock from this device* does the same on demand.
  While the time is not set, nothing is logged and schedules do not run; switching, the countdown timer and energy
  counting work normally. The time is never guessed from the last known value after a power cut.
- **Energy total**: kept in the EEPROM (written every 0.01 kWh, at most once a minute, when the relay opens, and
  the moment the mains is lost while the supply still holds). How much of the last minute a power cut costs
  depends on the supply's hold-up time, to be measured (ST-9c).
- **Measuring**: power is measured all the time. Current and voltage share one output of the meter chip: voltage
  gets 1 s in every 30 s, current the rest. While the voltage has its turn the overload cutoff uses power divided
  by voltage as a floor for the current.
- **Switching rate**: at most one switch per second.
- **Repeated restarts**: if the firmware restarts three times in a row without being asked to (crash, watchdog,
  brown-out), the relay stays off whatever the power-cut setting says, so a fault cannot switch the load every few
  seconds. Button A or the web page switches it on again; the count clears after five minutes of running or a
  power cut.

## SD card

FAT32. Files in `/logs`:

| File | Content |
|---|---|
| `YYYY-MM-DD.csv` | `epoch,iso8601,relay,power_w,voltage_v,current_a,pf,energy_kwh,freq_hz,temp_rtc_c,temp_chip_c,uptime_s,rssi_dbm`. A row when the power changes by 1 W or 2 % (at most every 5 s), on every switch, and at least every 5 min. The last four columns are board temperature (clock chip, ESP32-S3), uptime and Wi-Fi signal (empty when not connected); a day file started by an older firmware keeps its nine columns to its end. |
| `daily.csv` | `date,energy_kwh,cost,on_minutes`, one line per finished day. |
| `events.csv` | `epoch,iso8601,relay,source` for every switch (button, web, mqtt, schedule, timer, boot, overload, over-current, meter-fault), for the mains going and returning (mains-lost, mains-back) and for the alarms (contact-stuck, no-load). |
| `settings.json` | The outlet settings, calibration and schedule (never the Wi-Fi or MQTT settings), rewritten whenever they are saved. |

Rows are made by the rule in the table but reach the card together, once per log period (*Settings > Write the
log to the SD card every*, 10 minutes by default, 1 to 60): fewer, larger writes wear the card less and leave
fewer moments at which a power cut can catch a write. A day change, a download of a log file, a restart from the
web page and an overload trip write at once. A power cut loses the rows still in memory, at most one period; the
energy total is not affected.

The card can be pulled at any time; hold C first, which writes what is waiting and closes the card. A new card
is mounted automatically. Without a card everything else works and nothing is logged; the rows that could not be
written are counted under *Device* on the web page. After a restart the charts are refilled from the last 7 days
on the card.

The card must be FAT32. A card sold as exFAT (most cards over 32 GB) has to be reformatted; until then the board
checks say "card detected but not readable".

**Nearly full.** Below 50 MB free (or below 5 % on a card smaller than 1 GB) logging stops before a write can
fail half way: rows are dropped and counted, the RGB LED turns yellow, *Device* on the web page and the MQTT state
say so, and logging resumes by itself when files are deleted.

**Settings file.** `settings.json` is a backup and a way to copy settings: *Device > Download settings* gives the
same text without a card, *Restore* takes it (access code needed). At start-up a group of settings that has no
valid record in flash (a new outlet, damaged flash) is taken from the file on the card; settings that are valid
in flash are never overwritten.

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
restarts and appears in Home Assistant as one device with a switch, the meter sensors, problem indicators (tripped,
contact stuck, no load, SD card nearly full), a "load drawing" indicator, the trip cause, and a *Clear trip* button.

| Topic | |
|---|---|
| `<hostname>/status` | `online` / `offline` (last will), retained |
| `<hostname>/state` | JSON: `relay`, `overload` (a trip is latched), `trip_cause`, `trip_amps`, `contact_stuck`, `no_load`, `load`, `sd_low`, `power`, `voltage`, `current`, `power_factor`, `energy`, `energy_today`, `frequency`, `zc_width_us`, `zc_refused`, `start_wait_s`, `rssi`, `source`; every 10 s and on every switch |
| `<hostname>/relay/set` | `ON`, `OFF` or `TOGGLE` |
| `<hostname>/trip/clear` | Any message clears a latched trip. It never switches the relay on. |

## Security

There is no login. Anyone on the local network can switch the relay, read everything and change the outlet's own
settings. Three things are held back for someone who has been at the device:

- **The setup access point** is WPA2. Its 8-digit password is made at random on every start and shown on the
  display and in the serial log. (`OUTLET_SETUP_AP_OPEN` in menuconfig leaves it open, for the bench only.)
- **A firmware upload, a settings restore, a change of the Wi-Fi network, of the name, time server or MQTT
  settings, and locking in the board record** ask for an access code: hold B on the display's Network page, and
  type the 6 digits under *Device* on the web page. The code is good for 5 minutes and is also written to the
  serial log; five wrong tries cancel it. In setup mode no code is asked for, since the user joined with the
  password from the display.
- This is not a login for the page; that is still undecided.

Requests that change something must carry the header `X-Outlet: 1` and must be addressed
to the outlet itself (its numeric address, its hostname or `hostname.local`), which stops a web page on another site
from driving the outlet through a visitor's browser; it is not authentication. A consequence: a name the router
made up for the outlet (`relay-b-xxxx.lan` and the like) shows the page but cannot change anything; use the `.local`
name or the address. Keep the outlet off untrusted networks. The MQTT password is stored unencrypted in flash.

## Code map

| Component | Role |
|---|---|
| `main/` | `app_main.c` start-up order, `board.h` pins, `ui.c` buttons / display pages / LEDs, `sim_signals.c` bench signals |
| `settings` | Everything changeable, as versioned NVS blobs: network, outlet, calibration, schedule; the trip latch and the last relay state; the settings file's text format |
| `cores` | Which core does what: the core numbers, the GPIO interrupt service on the power core, the task list for the web page |
| `zcd`, `relay_ctrl` | Zero-cross tracker and the only code that drives the relay: request rules, trip latch, and a supervisor task for the restart delay, the mains going, and a silent meter (`relay_logic.h` has the rules) |
| `bl0937`, `meter` | Pulse measurement and the over-current signal; power, energy, cost, overload, the two alarms, logging decisions |
| `access` | The 6-digit access code |
| `bringup` | Board checks at start-up and on the web page, and the locked-in board record |
| `live_buf`, `sd_log`, `eeprom_at24` | Chart history in PSRAM, SD card files, energy checkpoint |
| `storage` | The task that writes the SD card: queue, log period, early writes, dropped-row count |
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
tools/system_test.py <address>    # guided system tests on a real outlet, stage by stage (see the end of this file)
```

Host tests cover the meter scale factors against `../README.md`, frequency measurement, the over-current signal,
the zero-cross tracker and its pulse-width limits, energy checkpoint selection and corruption, the Wi-Fi retry
timing, overload timing and the current floor, the two alarms, the SD logging decision, the storage writer's write
rules (period, early write, full buffer, no card, card nearly full), schedule evaluation and catch-up, the relay's
rules (requests, power-up state, restart delay, mains loss, meter supervision), the settings file, the access
code, the board checks, the display's burn-in shift, and the web server's form decoding and Host header check.

**Board checks.** The firmware checks what only the hardware can settle and says pass, warning or fail in plain
words: parts found (memory, EEPROM, clock chip, display, card), each power interrupt and meter task on its core,
the zero-cross detector (locked, pulse width, refused pulses), mains frequency, the meter's voltage (a reading of
a few volts points at the SEL polarity), that it reads zero with the relay off, power pulses with a load, the
relay switched at a zero crossing, clock, Wi-Fi, temperature, the last restart, and whether this is a release
build. They are in the serial log 20 s after every start-up and under *Device > Board checks* on the web page;
`tools/system_test.py <address> --checks` prints them. A check that cannot be judged yet says what it waits for
("needs mains", "switch on with a load"). Once a board passes on mains with the relay off, *Lock in these values*
stores its zero-cross pulse width, no-load reading and voltage as that board's record; later runs are compared
with it, so a pulse that has widened by more than 30 % is flagged.

**Test-hook build** (`sdkconfig.test`): the release firmware plus `POST /api/test` (`stall=pulse` or
`stall=meter`), which stops one of the two meter tasks on purpose for system tests ST-5a to ST-5c. The board
checks flag such a build.

```sh
idf.py -B build-test -D SDKCONFIG=build-test/sdkconfig -D "SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.test" build
```

**Bench build without the board** (`sdkconfig.sim`): generates 120 V / 8.333 A / 1000 W / 60 Hz on the meter and
zero-cross inputs from inside the chip, so the firmware can run on a bare ESP32-S3 module or the YD-ESP32-S3
breakout (same pin map). **Never flash it to the ESP32-Relay-B board**: the pins would drive against the
optocouplers. On a board that runs attic_logger it overwrites part of that firmware's EEPROM sample history.

```sh
idf.py -B build-sim -D SDKCONFIG=build-sim/sdkconfig -D "SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.sim" build
```

## Open items for the next firmware pass

**Where they stand (2026-12-11).** Items 1 to 10 and 12 to 14 are in the code; item 11 (coil hold) is not, on
purpose: its numbers can only be found on a board. All of it builds on ESP-IDF v6.1.1 and its decisions are
host-tested, and none of it has run on hardware. The text of each item below is the plan as it was written;
where the code differs, this table says how. "Behaviour details", "SD card", "MQTT" and "Security" above describe
the firmware as it is.

| Item | State | As built, where it differs from the plan text |
|---|---|---|
| 1 Cores, storage writer | In the code | See the item. |
| 2 No network | In the code | See the item. |
| 3 Overload, over-current | In the code | The over-current detector runs on both CF and CF1, because which pin carries the signal is still not confirmed from the datasheet; it trips only after the signal has been there for 20 ms, since a trip has to be cleared by hand. Open hardware question: whether a 7.8 kHz signal passes the optocouplers at all (ST-3g). The temperatures are columns of the day log (item 4). |
| 4 Logging | In the code | "Nearly full" is below 50 MB free, or below 5 % on a card under 1 GB. The settings file is also read on a new outlet, not only after damaged flash: any group with no valid record in flash is taken from it. The restore happens when the card is mounted, a moment after the relay's power-up state has been decided. |
| 5 Supervision | In the code | The stale-reading check runs in the relay's supervisor task on core 0. The task watchdog now restarts the chip (it only warned before) and watches these two tasks alone; the system's idle-task check is off, so a busy moment on core 0 cannot restart the outlet. The test hook is a web request in a separate build, not a console command. |
| 6 Schedule catch-up | In the code | An entry counts as missed when nobody has switched the relay since it was due; the time of the last switch is kept in flash for this. It runs once, when the clock is first known after start-up, whatever set the clock. |
| 7 Restart delay, minimum off | In the code | A request by hand (button, web page, MQTT, countdown) overrides the restart delay; the schedule waits for it. Both are also in the display menu. |
| 8 Welded contact | In the code | Clears after the power has read under 1 W for 5 s with the relay off. |
| 9 Mains loss | In the code | "Gone" is no zero crossing for 60 ms, not the tracker losing its lock: the lock drops for a single missed pulse, and the load would have been dropped for the restart delay over a glitch. The remembered relay state is not changed by an interruption. |
| 10 Overload blind spot | In the code | Voltage 1 s in every 30 s (2 s with its settling time), current the other 28 s. |
| 11 Coil hold | Not started | Needs a board. |
| 12 Access | In the code | The code is good for 5 minutes and can be used more than once in that time; five wrong tries cancel it. It is also asked for when the board record is locked in. Not asked for in setup mode. |
| 13 Zero-cross width | In the code | See the item. |
| 14 Relay closed? | In the code | See the item. |
| `relay_ctrl` host tests | Done | The rules are in `relay_logic.h`. |

Added beyond the plan: the board checks and the locked-in board record, the guided script `tools/system_test.py`
and the test-hook build (all under "Tests and tools").

**1. Assign the processor cores.** The goal (set 2026-12-10): the power interrupts are kept apart from all
networking and, as far as the system allows, from the operating system's task scheduler; SD card writes happen on
core 0, handed over through a firmware write queue.

*Done in the code on 2026-12-10, built but not run (no board yet):* the core split of the table below and the
storage writer with its queue. Every task of this project names its core (`components/cores/include/cores.h` is the one
place for the numbers), the GPIO interrupt service is installed on core 1 at interrupt level 3, the relay's
timed edge comes from its own hardware timer (GPTimer) whose interrupt is on core 1 at level 3, and the
system's free-running tasks (network stack, MQTT client, FreeRTOS timer task) are set to core 0 in
`sdkconfig.defaults`. *Device* on the web page lists the power interrupts and every task with its core
(system test ST-1a).

The storage writer (`components/storage`, task `storage` on core 0) is the only code that mounts or writes the
card. The meter task and whoever switches the relay post to its queue and never wait. It writes once per log
period (*Settings > Write the log to the SD card every*, 10 minutes by default, 1 to 60), and earlier on a day
change, hold C, a restart from the web page or the menu, a download of a log file, an overload trip, or a
buffer three quarters full. With no card, a closed card or a failed write the waiting rows are dropped and
counted. *Device* on the web page shows the period, the rows waiting, the last write and the dropped count. The
history reload at start-up runs on the same task. Details and the task loop: `docs/power-flow.md`, chart 5.

*Still open:* system tests ST-1a to ST-1f on a board (the system flow page shows the new state since
2026-12-11: figures 6, 8, 10 and 15, tables 1 to 4); and from the list below, not done on purpose: the EEPROM energy checkpoint is still written by the meter task (it was a
suggestion, and item 9 changes that write anyway), file downloads and deletes are still done by the web server
itself (on core 0, as the plan allows), and a firmware upload flushes the log before the restart, not before the
upload starts.

An existing local `sdkconfig` (it is not in the repository) keeps its old values: delete it, or build into a
new directory, so the new defaults are taken.

| Core 1: power only | Core 0: everything else |
|---|---|
| GPIO interrupts for CF, CF1 and the zero-cross detector | Wi-Fi driver, lwIP, system events, mDNS (Wi-Fi is already there) |
| Relay timer interrupt (GPTimer in `relay_ctrl`) | Web server (`httpd`), MQTT client and `mqtt_pub` |
| Pulse task `bl0937`, meter task `meter` (calculation only) | **Storage writer task (new): every SD card write** |
| | `sched`, `ui`, `oled`, `rtc_wb` |

**The task scheduler.** FreeRTOS schedules each core separately and its tick interrupt (100 Hz) runs on both, so
it cannot be taken off core 1. What can be done is to leave it nothing to do there: with only the pulse and meter
tasks pinned to core 1, no other task can be switched in, and the two that remain are short and periodic. The
power interrupts already preempt tasks; what can still delay them is a critical section or the tick on the same
core. Both power interrupts are now at level 3, the highest a C handler can have, so the tick and other
level 1 interrupts no longer hold them off; a critical section on core 1 still does. Still to be checked on a
board: that nothing pinned to core 1 holds a long critical section. Not avoidable: while the ESP32 writes its
own flash (settings, the relay's last state, a firmware upload) the tasks of both cores pause for the length of
the write; the interrupt handlers run from RAM and keep time through it.

**Scheduled SD writes (the design as it was planned; now in the code, see above).** The meter task stops touching the card. It decides, as now, which rows are due (a row
when the power changes, at most every 5 s) and posts each to a queue; it never waits for the card. A storage
writer task pinned to core 0 keeps the rows in RAM and appends them to the day file in one go on a fixed period.
Asked for on 2026-12-10: periodic appends to the daily log, about every 10 minutes, balancing how fresh the file
is against wear on the card; and the board must work fully with no card fitted, logging simply being off.

- **Period: 10 minutes by default (decided 2026-12-10), as a setting.** One append and one `fsync` per period:
  144 card writes a day instead of up to 17 000 before. The row rule stays, so the file keeps its detail; only the
  moment of writing changes. At most 120 rows wait in RAM at the default (about 3 kB; the buffer holds 256 and
  is written early at 192, which is what bounds a 60-minute period under a busy load).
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

How the core split was done, and what is left:

- The GPIO interrupt service runs on the core that installs it. `cores_install_gpio_isr()` installs it from a
  short task pinned to core 1; `zcd_init()` and `bl0937_init()` then add their handlers from `app_main` as
  before, and the driver enables them on the service's core.
- The relay timer no longer uses `esp_timer`. Moving the `esp_timer` interrupt to core 1 is an option ESP-IDF
  marks experimental ("may break other features") and it would have moved every other timer callback with it.
  `relay_ctrl` has its own GPTimer instead, created from a short task on core 1. If it cannot be created the
  relay still works and switches untimed, with an error in the log.
- Tasks: `xTaskCreatePinnedToCore()` everywhere, `config.core_id` for the web server,
  `CONFIG_LWIP_TCPIP_TASK_AFFINITY_CPU0`, `CONFIG_MQTT_USE_CORE_0` and `CONFIG_FREERTOS_TIMER_TASK_AFFINITY_CPU0`
  in `sdkconfig.defaults`. What stays on core 1 besides the two meter tasks is the system's own per-core
  housekeeping (`IDLE1`, `ipc1`), which cannot be moved.
- The meter task and the web server share locks (latest reading, history ring, relay events). Keep those
  sections short so a web request on core 0 cannot hold up the meter task on core 1.
- Afterwards update figure 15 of the system flow page and the flow charts in `docs/` (the meter task loop and the
  storage table change), extend the host tests to the queue policy (period, early flush, no card), and add a check to the bring-up list: pulse
  and zero-cross timing jitter with a firmware upload, a busy web page and a slow SD card.

**2. Running without a network (asked for on 2026-12-10).** *Both changes below are in the code since
2026-12-11, built and host-tested (`test_net_retry.c`) but not run on a board; open: system tests ST-2a to
ST-2e. Figures 3 and 4 of the system flow page show it.* The requirement: with no network the relay keeps
working from its saved settings, and the outlet keeps re-checking the saved network, because after a power cut
the router may come up minutes after the outlet. The firmware already does this by design: start-up sets the relay
from the saved power-up rule before Wi-Fi is started and never waits for it; settings, schedule and calibration
are read from flash; the schedule runs from the RTC; a lost connection is retried at once, then after 1, 2, 4, 8
and 16 s, then every 30 s without limit; MQTT reconnects by itself. The two changes that were made:

- **Default power-up rule "As before"** instead of "Stay off" (`POWER_ON_RESTORE` in `components/settings`), so
  that after a power cut the relay returns to its last state unless the user chose otherwise. Outlets that
  already have saved settings keep theirs. The hold-off after three unplanned restarts stays as it is. Update the
  README text, the settings page default and figure 4 of the system flow page with it.
- **Random jitter on the Wi-Fi retry** (`components/net_wifi/net_wifi.c`): spread each delay by a random part,
  for example 50 to 100 % of the step, so several outlets do not all hit a recovering router at the same moment.
  Keep the 30 s ceiling and keep retrying for ever. As built: `net_retry.h` holds the rule, the wait is drawn
  from the chip's random number generator, and the log shows each wait for the first eight attempts and then
  every tenth.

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

**Items 5 to 14 (asked for on 2026-12-10, from the project review of that day; item 14 from a question the same
day about confirming that the relay has closed).** None of this is in the code.
The requirement in each item is what was asked for; the numbers and the method are proposals until tried. Each
item has a system test in the next section, and an item is not done until its test has passed on the board.
The same holds for items 1 to 4.

**5. Supervision of the pulse and meter tasks.** Nothing watches these two tasks today. If the meter task stops,
the overload cutoff stops with it and nothing shows it.

- Put both tasks under the task watchdog (`esp_task_wdt_add()`), fed once per loop. A stalled task then restarts
  the chip, and the existing hold after three unplanned restarts keeps the relay off if it keeps happening.
- Stale readings: the pulse task stamps each reading with its time. If the newest reading is older than 3 s while
  the relay is on, open the relay and latch a fault with its own cause ("Meter fault"), shown and cleared like an
  overload trip (item 3). This check must not live in the meter task alone, or it stops with it: run it from the
  relay timer or the scheduler task as well.
- The SD card must be out of the meter task first (item 1), so a slow card cannot look like a stalled task.

**6. Schedule catch-up.** The scheduler acts only in the minute an entry names. An entry that passes while the
outlet has no power or no clock is lost: after a power cut across an "off" entry, with the "As before" rule of
item 2, the load stays on until the next day.

- When the clock becomes valid after start-up, find the most recent entry before now (looking back up to 7 days)
  and apply its action, once. Pure logic next to `sched_eval()` in `sched_logic.h`, host-tested.
- It does not override a switch made by hand since start-up, a running countdown, or a trip.
- A catch-up that switches the relay on waits for the restart delay of item 7.
- The same search runs after the clock is set from a browser and after a daylight-saving change is skipped over.

**7. Restart delay and minimum off time.** The relay closes about 200 ms after start-up, and a second switch is
allowed after 1 s. A motor (the attic fan) or a compressor should not be restarted that quickly, and several
outlets should not all close in the same instant when power returns.

- *Restart delay* (new setting, default 5 s, 0 to 600 s): after a power cut or an unplanned restart the power-up
  rule waits this long, plus a random 0 to 2 s, with the zero-cross tracker locked the whole time; a mains
  interruption during the wait starts it again. Not applied after a restart from the web page or a firmware
  upload, where the relay was open for only two seconds.
- *Minimum off time* (new setting, default 0 = only the existing 1 s limit, up to 600 s): after the relay opens
  it cannot be closed again until the time has passed, whoever asks. Button A, the web page and MQTT answer with
  the seconds left; the schedule and the countdown wait and then switch. Opening is never delayed.
- The display, the web page and the MQTT state show "On in 12 s" while either time is running.

**8. Welded contact alarm.** If the relay is told to open and the load still draws power, the contact has stuck.

- Relay off and active power above 5 W for 5 s in a row (well clear of the 4.5 mA the snubber leaks, which is
  about 0.5 VA and almost no active power): raise "Contact stuck".
- It is an alarm, not a trip: there is nothing left to open. Red on the RGB LED, the display lights and says so,
  the web page and MQTT carry it (a Home Assistant problem sensor), and a line goes into `events.csv`.
- The firmware does not pulse the coil to try to free the contact. The alarm clears by itself when the power
  falls to zero and is kept in flash with the trip latch of item 3 so a restart does not hide it.

**9. Save on mains loss.** The zero-cross tracker knows within 50 ms that the mains has gone. The 5 V supply
holds the processor up for longer than that (to be measured), and an EEPROM write takes about 5 ms.

- When the tracker loses the mains, write the energy checkpoint and the relay state at once, ahead of anything
  else on the I2C bus, and flush the SD write queue of item 1 if the supply lasts. The stated loss on a power cut
  goes from "at most a minute" to "the last second".
- Mains gone but the processor still running (USB connected, or a short interruption): open the relay drive, so
  the contact does not close on returning power at an unknown point of the cycle, and treat the return as a
  start-up: power-up rule, restart delay of item 7, zero-cross closing.
- The same event is logged ("mains lost", "mains back") in `events.csv`.

**10. Overload blind spot.** CF1 is shared, so the current is measured for 3 s out of every 6 s (item 3 notes it).

- Between current measurements use active power divided by the last voltage as a floor for the current: CF is
  never switched away, and the real current cannot be below it. The first stage of the cutoff runs on the larger
  of the measured current and this floor.
- Measure the voltage less often: 1 s in every 30 s in place of 1 s in every 3, since it barely moves. The
  current is then measured about 90 % of the time. A voltage reading older than 60 s is not used for the floor.
- The power factor is calculated only from a current and a voltage of the same cycle of the multiplexer.

**11. Coil hold (optional, last).** The coil takes about 0.9 W all the time the relay is on, in a closed box
next to the power supply.

- Drive the gate of Q1 from the LEDC timer: full on for 200 ms to pull in, then about 50 % at 20 kHz or more to
  hold. D1 already lets the coil current circulate. Off stays a plain low level.
- To be found on the bench before any of it is kept: the duty at which the relay just holds at the lowest supply
  (USB only, hot coil), with a margin of two on top; that the release time has not changed the zero-cross
  opening (retune *opening time*); no audible noise; no effect on Wi-Fi.
- A setting switches it off (plain drive, as now), and that is the default until the bench work is done.

**12. Access.** There is no login and the setup access point is open (see "Security").

- The setup access point becomes WPA2 with an 8-digit password made at random on each start and shown on the
  display with the network name. A board without a display falls back to a password printed on the serial
  console; the open access point remains only as a build option for the bench.
- A firmware upload, a settings restore and a change of the Wi-Fi or MQTT settings ask for a 6-digit code that
  the display shows after button B is held from the Network page, good for 5 minutes. Switching the relay and
  reading the page stay as they are, so whoever uploads firmware has been at the device.
- A full login for the page is still undecided (item 4 leaves it open as well).

**13. Zero-cross pulse width.** The tracker accepts pulses of 0.3 to 4 ms. With a weak optocoupler (LTV-814 at
the low end of its gain) the pulse can be wider than 4 ms, every pulse is then refused, the tracker never locks
and the relay switches without timing, with nothing to show why.

- Accept up to 6 ms (`ZC_PULSE_MAX_US`); the crossing is still the middle of the pulse.
- Keep the last pulse width and the count of refused pulses, and show them with the mains frequency on the
  Network page, under *Device* on the web page and in the MQTT state.
- A warning (yellow RGB, a line on the web page) when the mains is clearly there (voltage reads above 90 V) but
  the tracker has not locked for 10 s.

**14. Confirming that the relay has closed.** "On" is today the commanded state: the coil was driven. Nothing
checks the contact. The voltage divider and the zero-cross detector sit ahead of the contact and read the mains
whether it is open or closed, so the voltage cannot tell. The shunt can: current flows through it only when the
contact is closed and the load draws. That gives a certain answer in two of four cases (on and drawing: closed;
off and drawing: stuck, item 8) and none when nothing is drawn. A check of the contact with no load connected
would need a sense connection on the switched output, which the board does not have.

- **Load seen.** After a switch-on, and all the time the relay is on, report one of "On, load drawing" (active
  power at or above the threshold) and "On, no load seen", on the display, the web page and in the MQTT state.
  This is information, not a fault. It uses active power from CF, which is never switched away, not the
  current, which is measured part of the time. Threshold 2 W as a first value: it must sit above what the board
  itself reads with nothing plugged in, which is measured at bring-up (ST-14a).
- **Expect a load (new setting, off by default).** For a load that always draws when it is on, such as the
  attic fan: a minimum power (5 to 2000 W) and a delay (5 to 600 s, default 10 s). Relay on, mains present, and
  the power below the minimum for the whole delay raises the alarm "No load": the relay did not close, or the
  load has failed, is switched off or unplugged. The firmware cannot tell these apart and says so.
- It is an alarm, not a trip: the relay stays on, since a fan behind a thermal cut-out should run again when
  the cut-out closes. Red on the RGB LED, the display lights and says so, the web page and MQTT carry it (a Home
  Assistant problem sensor), a line goes into `events.csv`. It clears by itself when the power comes back above
  the minimum or the relay is switched off.
- The delay starts when the relay is actually driven (after the restart delay of item 7), not at the request,
  and starts again after a mains interruption. Without mains there is no alarm: the display already says the
  mains is missing.
- Not for loads that switch themselves (a heater on its thermostat, a refrigerator): they would raise it every
  time they rest. The setting's text on the web page says so.
- Shares its measurement with item 8 (the same power reading, the opposite relay state) and depends on item 5:
  a stalled meter must show as "Meter fault", not as "No load".

Afterwards, for each of items 5 to 14: host tests of the new pure logic (also of `relay_ctrl`, whose trip, 1 s
limit, power-up rules and restart hold have none today: move its decisions into a header as the other components
do), "Behaviour details" and "Security" above, the flow charts in `docs/` and the system flow page.

## System tests for items 1 to 14 (none run yet: no board)

A system test runs the finished firmware on the real board and checks what it does from outside: the load, the
web page's requests, MQTT, the serial log, the files on the card and, where timing matters, a scope. The host
tests check a decision; these check that the decision reaches the relay. All of them are done on an assembled
ESP32-Relay-B in its case (decided 2026-12-10: no simulator rig; the `sdkconfig.sim` build stays a development
aid and proves nothing here). They are run once per board revision, before a firmware release, and again for an
item after any change to it.

**Equipment**

- The board in its case with both cords, on a power strip with a switch ("the mains switch" below).
- Loads: a 100 W incandescent lamp and a 1500 W heater (about 12.5 A); for the 16 A and 20 A runs a second
  heater or equal.
- A phone hotspot or spare access point as the outlet's saved network, so the network can be switched off and on.
- An MQTT broker, a second assembled outlet, a spare microSD card (one small or filled in advance on a computer).
- A two-channel scope. Probe only the low-voltage side, with the lid off the low-voltage half only and the
  mains strip covered: the zero-cross signal (GPIO18 at RZ3), the relay drive (GPIO1 at R25) and the 5 V rail
  (C14). Load-side measurements (ST-11b) need a differential probe.
- A function generator, 3.3 V square wave through 220 ohm, for the three tests that put a signal on a meter or
  zero-cross input. For those the mains cord is unplugged and the board runs from USB only, so the mains side
  and the optocouplers are dead and the generator is the only source on the pin.
- A short 14 AWG jumper for ST-8a.

**Rules**

- Lid closed whenever the mains cord is plugged in, except for the scope tests above. Jumpers, wires and
  generator leads are fitted with the mains cord unplugged.
- "Pull the plug" means the mains switch, with no USB cable connected unless the test says so, because USB keeps
  the processor and the relay coil alive.
- Fault thresholds are brought within reach of a real load through the settings (for example a 5 A limit with
  the heater), not by simulating the fault.
- Three tests need a task to be stalled on purpose. The test-hook build (`sdkconfig.test`, "Tests and tools")
  adds one web request for that, `POST /api/test` with `stall=pulse` or `stall=meter`, and nothing else. Every
  other test runs on the release build.
- The guided script `tools/system_test.py <address>` walks the tests in the stage order below. It first prints
  the board checks; it checks by itself what can be checked over the network (ST-1a, ST-2d, ST-3a, ST-12b in
  part, ST-12c, ST-13a, ST-14d); for every other test it names the test, waits while it is done by hand from this
  table, and asks for the result and a note. It stops before the next stage if a test has failed, and writes a
  dated report. `--stage N` runs one stage, `--test ST-13a` one test.
- A few decisions cannot be provoked on real hardware at will (a stuck contact that frees itself after 3 s, a
  wide zero-cross pulse together with mains voltage). They are named in the table and left to the host tests.

| Test | Item | Needs | Steps | Passes when |
|---|---|---|---|---|
| ST-1a | 1 | | Open *Device* on the web page, which lists every task with its core (new, kept in the release build). | The power interrupts (meter and zero-cross, relay timer) are on core 1. The core 1 row holds `bl0937`, `meter` and the system's own `IDLE1` and `ipc1`, nothing else; Wi-Fi, network stack, web server, MQTT, storage writer, scheduler, buttons and display are on core 0; the "any core" row is empty or holds only short-lived system tasks, which are noted here. |
| ST-1b | 1 | lamp, scope | Lamp on. Switch the relay 20 times and note where the relay drive edge falls against the zero-cross pulse; log frequency and energy for 5 minutes. Repeat during a firmware upload, with four browsers on the page, and during a card flush on a slow card. | Under each load the frequency stays within 0.02 Hz of the quiet run, the 5-minute energy within 1 %, and the drive edge within 200 us of its quiet position. |
| ST-1c | 1 | lamp, card | Switch the lamp from the web page every 20 s for 25 minutes; read the day file's size in the file list once a minute (the list, not a download: a download writes first). | The file grows only once per 10 minutes, counted from the last write, and holds a row for every switch; *Device* shows the rows waiting in between. |
| ST-1d | 1 | lamp, cards | No card for 15 minutes. Put a card in. Swap it for a full card. | Without a card and with a full card the dropped-row count rises and metering, switching, schedule, page and MQTT are unchanged; logging starts at the next period after a good card goes in. |
| ST-1e | 1 | lamp, card | Let rows wait, then in turn: hold C, restart from the web page, run across midnight, download the day file, trip the overload (ST-3f). | Each one writes the waiting rows at once; the day file is complete, `daily.csv` has its line, and the trip is in `events.csv` before the next period. |
| ST-1f | 1 | lamp, card | Write period set to 1 minute. Pull the plug 50 s after a flush, ten times. | Never more than one period of rows missing, the card mounts and every file reads back on a computer, the energy total is unaffected, the charts reload. |
| ST-2a | 2 | hotspot | Hotspot off. Pull the plug and restore it with each power-up rule, with a schedule entry due two minutes later. | The relay follows the rule without waiting for Wi-Fi, the schedule entry runs on time from the clock chip, and the setup access point does not open. |
| ST-2b | 2 | hotspot, broker | Same start; switch the hotspot on after 5 minutes. Then stop and start the broker. | The outlet joins within 35 s of the network appearing; MQTT reconnects by itself and publishes the current state. |
| ST-2c | 2 | hotspot, second outlet, USB log | Keep the hotspot off for 10 minutes and read the retry times from both outlets' serial logs ("reconnecting in ... ms", shown for the first eight attempts and then every tenth). | Each delay lies between 50 and 100 % of its step, never above 30 s, the retries never stop, and the two outlets' times differ. |
| ST-2d | 2 | | Erase the flash, load the firmware and start. Separately, update an outlet whose saved rule is "Stay off". | The fresh outlet shows "As before" on the menu and the web page; the updated one still says "Stay off". |
| ST-2e | 2 | hotspot | 24 hours with the hotspot off, a lamp on a schedule. | No restart (uptime column), no access point, the relay moves only by schedule or button. |
| ST-3a | 3 | | Ask for a 30 A limit on the web page; step through the menu item. | 20 A is stored and shown; the menu offers off and 5 to 20 A; a fresh outlet has 16 A for 10 s. |
| ST-3b | 3 | generator, USB only | Mains cord unplugged. Relay on from button A. Put 7.8 kHz on the CF input (at R20) for 1 s. | The relay drops within 100 ms, cause "Over-current", latched; the energy total does not move while the signal is there. |
| ST-3c | 3 | generator, USB only | Same set-up, 1450 Hz on CF (what 20 A at 120 V gives), switched on and off once a minute for 10 minutes. | No over-current trip; the page reads about 2400 W. |
| ST-3d | 3 | heater | Trip on overload as in ST-3f, then in turn: RESET button, pull the plug, restart from the web page, firmware upload. Repeat with the over-current trip of ST-3b and the rule "Switch on". | The outlet starts tripped every time with the relay off, and shows the cause and the current at the trip. |
| ST-3e | 3 | heater, broker | Clear a trip with button A, on the web page and with the new MQTT button. Publish `ON` while tripped. | Each clears the latch and none switches the relay on; `ON` is refused while tripped; the cause is on the display, the page, in the MQTT state and in `events.csv`. |
| ST-3f | 3 | heater | Limit 5 A for 10 s. Switch the heater on through the outlet. | The relay opens 10 to 12 s later, "Overload 12.x A" with the measured current; after a 2 s pull of the plug it is still tripped. |
| ST-3g | 3 | low-voltage current source | About 40 A through the shunt from a low-voltage current source only, if one is to hand. | The chip puts out its flag, the firmware trips at once, and what the flag does when the current falls is written here. Without such a source this test is marked not done, not passed; ST-3b then stands for the firmware's part. |
| ST-3h | 3 | heaters | One hour at 16 A and one hour at 20 A, lid closed. | Both temperature columns are in the day log and rise with the load; no warning and no trip comes from temperature. Note the end values here. |
| ST-4a | 4 | hotspot, card | Log for 10 minutes connected, then 10 minutes with the hotspot off. | Each row ends with the two temperatures, uptime and signal strength; signal strength is empty while not connected; uptime restarts from 0 after a restart. |
| ST-4b | 4 | card | On a computer, put a day file with the old header on the card for today and files with both headers for the last week. Start the outlet. | Today's file keeps the old columns until midnight and the next day's has the new header; the week chart shows all seven days. |
| ST-4c | 4 | card, second outlet | Save settings, schedule and calibration. Download `settings.json` and upload it to the second outlet. Repeat with no card. | The file matches what was saved and holds no Wi-Fi or MQTT password; the second outlet takes the settings and keeps its own network; with no card saving works and nothing is written. |
| ST-4d | 4 | card, USB | Overwrite the settings partition with random data (`esptool write-flash 0x9000`) and start with the file on the card. Separately, start with valid settings and an older file on the card. | The damaged outlet comes up with the settings from the file; the valid one keeps its own. |
| ST-4e | 4 | card filled in advance | Start with a card under the limit (5 % or 50 MB free). Then delete files from the web page. | Warning on the page, yellow RGB, the MQTT value; logging stops without a failed write, dropped rows are counted, and it resumes by itself when space is freed. |
| ST-5a | 5 | lamp, test-hook build | Relay on. `POST /api/test` with `stall=meter`. | The chip restarts within the watchdog time, the restart reason is "task watchdog", the lamp comes back per the power-up rule and the restart delay. |
| ST-5b | 5 | lamp, test-hook build | `stall=meter` three times in a row, each as soon as the outlet is up. | After the third restart the relay stays off and the page says why. |
| ST-5c | 5 | lamp, test-hook build | Relay on. `stall=pulse`. | The lamp goes out within 4 s, cause "Meter fault", latched; it cannot be switched on until cleared. |
| ST-6a | 6 | lamp | Rule "As before", lamp on. Add a schedule entry "off" three minutes from now. Pull the plug before it and restore it two minutes after it. | The lamp comes on per the rule and goes off as soon as the clock is read; `events.csv` has one line, source schedule. |
| ST-6b | 6 | lamp | Straight after ST-6a, switch on with button A and restart from the web page. | The lamp returns to on: the missed entry is not applied a second time. |
| ST-6c | 6 | heater | Latch an overload trip (ST-3f). Add an entry "on" three minutes from now and pull the plug across it. | The relay stays off; the trip is not cleared. |
| ST-7a | 7 | lamp, stopwatch or scope | Rule "Switch on", restart delay 10 s. Pull the plug for 5 s. | The lamp lights 10 to 12 s after start-up, once; the display counts down; on the scope the drive edge sits at its usual place before a zero crossing. |
| ST-7b | 7 | lamp, USB connected | Same settings with USB keeping the processor up. Switch the mains off for 5 s, on, and off again for 1 s five seconds later. | The wait starts again from the second return of the mains. |
| ST-7c | 7 | lamp, broker | Minimum off time 30 s. Switch off, then ask for on with button A, the web page and MQTT; add a schedule entry "on" inside the 30 s. | Each request is refused with the seconds left; the schedule entry switches on when the time ends; off is never delayed. |
| ST-8a | 8 | lamp, jumper | Mains cord unplugged: fit the jumper from the Line terminal of J3 to the Line terminal of J4, across the relay contact. Plug in, relay off. | The lamp is lit; within 6 s "Contact stuck" is on the display, the page, in MQTT and in `events.csv`; red RGB; the relay is not driven. |
| ST-8b | 8 | lamp | Jumper removed. Relay off for an hour with the lamp plugged in; on a board with the snubber fitted, also with a phone charger as the load. | No alarm. (The case of power that stops after 3 s is left to the host tests.) |
| ST-8c | 8 | lamp, jumper | Raise the alarm as in ST-8a, restart from the web page, then unplug the lamp from the outlet. | The alarm survives the restart and clears by itself once the power reads zero. |
| ST-9a | 9 | heater | Heater on, no USB. Read the energy total from the page once a second; pull the plug at ten random moments. | After each start-up the total is within 1 Wh of the last value read before the cut, and never lower; no checkpoint is refused as corrupt. |
| ST-9b | 9 | lamp, USB connected, scope | Relay on. Switch the mains off for 5 s. | The relay drive goes low within 100 ms of the last zero-cross pulse; after the return it follows the power-up rule and the restart delay; `events.csv` has "mains lost" and "mains back". |
| ST-9c | 9 | heater, scope | Once per board revision: scope the 5 V rail and the zero-cross signal while pulling the plug at full load with the relay on. | Write the hold-up time here (last zero-cross pulse to 5 V falling below 4.5 V). It must be longer than the 50 ms detection plus the checkpoint write, with margin. |
| ST-10a | 10 | lamp, heater | Limit 5 A for 10 s, lamp on. Switch the heater on at the outlet's output ten times at random moments, clearing the trip in between. | Every trip comes 10 to 12 s after the heater starts, never 13 to 16 s. |
| ST-10b | 10 | heater | Limit 14 A, heater on for 10 minutes. | No trip; the current on the page shows no step when the multiplexer changes. |
| ST-10c | 10 | heater, multimeter | Heater on for 10 minutes. With a variable transformer, if there is one, step the supply from 120 V to 110 V. | The power factor stays at 0.98 or above throughout; the voltage on the page agrees with the multimeter and follows a step within 31 s. |
| ST-11a | 11 | USB only | Coil hold on. Switch on and off 100 times, then leave on for 1 hour and tap the case. | The relay pulls in every time and never drops out; no sound from the coil. |
| ST-11b | 11 | lamp, scope, differential probe | Scope the load and the relay drive. | Opening is still at the zero crossing after retuning; the drive shows the chosen duty; Wi-Fi signal and page response are unchanged with the hold on. |
| ST-11c | 11 | heater | One hour at 10 A with the hold off, then on, lid closed. | The logged board temperatures (item 3) are lower with the hold on; note both here. |
| ST-12a | 12 | phone | Hold B + C at power-up. | The access point is WPA2, the password is on the display and on the console, it differs after a restart, and a wrong password cannot join. |
| ST-12b | 12 | | Upload firmware, restore settings and change the MQTT broker without a code, with a wrong code, with an expired code. | All refused with a clear message; nothing changed. With the right code each works once. |
| ST-12c | 12 | | Switch the relay and read every page without a code. | All work as before. |
| ST-13a | 13 | lamp | First mains power-up of each board. | Locked at 60 Hz, switching is logged as "zero-cross", and the Network page shows the pulse width. Write that board's width here; it must be under 5 ms. |
| ST-13b | 13 | generator, USB only | Mains cord unplugged. Put 120 pulses a second on the zero-cross input (at RZ3), 1.5 ms, 3.9 ms and 5.5 ms wide. | Locked at 60.00 Hz each time and the page shows the width set. |
| ST-13c | 13 | generator, USB only | Same, 7 ms wide. | Not locked, the refused count rises, the relay still switches (untimed). (The warning needs mains voltage as well and is left to the host tests.) |
| ST-14a | 14 | lamp | Nothing plugged in: note the power the page shows, relay off and on. Then plug the lamp in and switch on; unplug the lamp with the relay on. | Write the no-load reading here; it must be under half the threshold. "On, load drawing" within 2 s of switching the lamp on, "On, no load seen" within 6 s of unplugging it, on the display, the page and in MQTT; no alarm. |
| ST-14b | 14 | lamp, broker | Expect a load: 20 W, 10 s. Switch on with the lamp unplugged from the outlet. Then plug it in. | "No load" 10 to 12 s after the switch, on the display, the page, in MQTT and in `events.csv`; red RGB; the relay stays on. The alarm clears by itself within 2 s of the lamp lighting. |
| ST-14c | 14 | lamp | Same setting. Switch on with the lamp in; pull the lamp for 5 s and put it back; switch off and leave it off for a minute; with restart delay 10 s, pull the plug for 5 s. | No alarm in any of these: a gap shorter than the delay, the relay being off, and the wait of the restart delay do not count. |
| ST-14d | 14 | USB only | Same setting, mains cord unplugged. Switch the relay on with button A and leave it for a minute. | No "No load" alarm; the display and the page say the mains is missing. |

**Order of testing: lowest risk and least effort first (decided 2026-12-10).** Risk here is the risk of doing
the test, to the person and to the board: none without mains, low with the lid closed on a small load, higher
with a large current, an open lid, a laptop connected while on mains, or a deliberate fault. Effort is the
equipment, preparation and time. A stage is started only when the one before it has passed; inside a stage the
tests are listed in the order to run them. A test whose item is not in the code yet is skipped and picked up
when the item arrives, starting again from the lowest stage that has a test for it.

| Stage | Risk | Effort | Set-up | Tests, in order |
|---|---|---|---|---|
| 1 | None | Low | USB only, mains cord unplugged, lid on or off. A browser, a card, the second outlet. | ST-1a, ST-3a, ST-2d, ST-12a, ST-12b, ST-12c, ST-14d, ST-4b, ST-4c, ST-4e, ST-4d, ST-11a |
| 2 | None | Medium | USB only, mains cord unplugged. Generator leads soldered to R20 and RZ3. | ST-13b, ST-13c, ST-3c, ST-3b |
| 3 | Low | Low to medium | Mains, lid closed, 100 W lamp, no USB cable and nothing probed. The three ST-5 tests need the test-hook build, so they come last. | ST-13a, ST-14a, ST-14b, ST-14c, ST-7a, ST-7c, ST-6a, ST-6b, ST-8b, ST-1c, ST-1d, ST-1f, ST-4a, ST-2a, ST-2b, ST-2c, ST-2e, ST-5a, ST-5b, ST-5c |
| 4 | Medium | Medium | Mains, lid closed, the 1500 W heater (12.5 A). Feel the cords, the plug and the case for heat after each run. | ST-3f, ST-3e, ST-3d, ST-6c, ST-1e, ST-10b, ST-10a, ST-10c, ST-9a, ST-11c |
| 5 | Higher | High | Mains with the scope on the low-voltage side, or a USB cable connected while on mains. Before the first of these, measure with a multimeter that nothing on the low-voltage side connects to Line or Neutral (cord unplugged, USB shell to each mains terminal: open circuit). | ST-7b, ST-9b, ST-9c, ST-1b |
| 6 | Highest | High | A deliberate fault or the full rated current. One test at a time, never left alone, on a circuit whose breaker is known to work. | ST-8a, ST-8c, ST-3h, ST-11b, ST-3g |

Notes on the order:

- Stages 1 and 2 need no mains at all: 16 of the 55 tests, among them everything about access codes, the
  settings file and the over-current signal.
- Stage 3 begins with ST-13a because it is the first time the board sees mains, and it records the zero-cross
  pulse width that later timing tests rely on. ST-14a follows at once: it records what the meter reads with
  nothing plugged in, which the thresholds of items 8 and 14 rest on.
- Tests that run for a long time without attention are placed at the end of their stage: ST-11a (1 hour),
  ST-2e (24 hours), ST-11c (2 hours), ST-3h (2 hours, attended).
- In stage 4, ST-3f comes first: it proves the overload cutoff works before the heater is used for anything else.
- In stage 6, ST-3h at 20 A is above the rating of a NEMA 5-15 plug and cord; use a cord set rated for the
  current or stop at 15 A. ST-3g is done only with a low-voltage current source and is otherwise recorded as
  not done.
- The stages follow the same path as the bring-up checklist below (USB, then mains without load, then a lamp,
  then the scope), so the first pass through them is also the bring-up of a new board.

## Bring-up checklist (not done yet)

The board checks (*Device > Board checks*, or the serial log 20 s after start-up) cover most of steps 1 and 2 by
themselves and name the part to look at when one fails; start there.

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
