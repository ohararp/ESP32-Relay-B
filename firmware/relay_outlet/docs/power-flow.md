# Power monitoring and switching: program flow

How meter chip pulses become readings, stored energy and log files, and how the relay is switched. The diagrams
are Mermaid: GitHub renders them, as does VS Code with a Mermaid preview extension.

**Keep in step with the code.** These charts are drawn from the files below. When one of them changes behaviour
(a period, a threshold, what is stored and when, who may switch the relay), update the matching chart in the same
change.

| Chart | Source |
|---|---|
| Pulse interrupts and pulse task | `components/bl0937/bl0937.c` |
| Meter task, checkpoint and logging rules | `components/meter/meter.c`, `components/meter/include/meter_logic.h` |
| Zero-cross tracking | `components/zcd/zcd.c` |
| Relay drive, trip, switch events | `components/relay_ctrl/relay_ctrl.c` |
| Weekly schedule and countdown | `components/scheduler/scheduler.c` |

The buttons and display are in [hmi-flow.md](hmi-flow.md).

## 1. From mains to a stored reading

```mermaid
flowchart LR
    subgraph HW["Meter chip and mains"]
        CF["CF power pulses<br/>GPIO 14"]
        CF1["CF1 amps or volts<br/>GPIO 15"]
        SEL["SEL amps / volts<br/>GPIO 16, inverted"]
        ZC["Zero-cross detector<br/>GPIO 18"]
        K1["Relay K1<br/>GPIO 1"]
    end

    subgraph ISR["Interrupts"]
        I1["Count + timestamp"]
        I2["Timestamp"]
        I3["Track crossings"]
    end

    PT["Pulse task<br/>bl0937, every 250 ms<br/>pulse rate to watts<br/>shared CF1 to amps, then volts<br/>no pulse for 5 s = 0 W"]
    MT["Meter task<br/>meter, every 1 s<br/>pulses to energy, on-time today<br/>midnight: close the day<br/>overload timer<br/>power factor, cost"]
    RC["Relay control<br/>only code that drives K1<br/>switches at a zero crossing<br/>latches an overload trip"]
    SCH["Scheduler task<br/>sched, every 500 ms"]
    REQ["Button A, web page, MQTT"]

    subgraph OUT["Results"]
        CUR["Latest reading<br/>display, web page, MQTT"]
        EEP["EEPROM checkpoint"]
        RING["History ring (PSRAM)"]
        DAYLOG["SD day log<br/>YYYY-MM-DD.csv"]
        DAILY["SD daily totals<br/>daily.csv"]
        EVT["SD event log<br/>events.csv"]
    end

    CF -->|"rising edge"| I1
    CF1 -->|"rising edge"| I2
    ZC -->|"both edges"| I3
    I1 -->|"edge times, pulse total"| PT
    I2 -->|"edge times"| PT
    PT -->|"flips: 4 s amps, 2 s volts"| SEL
    PT -->|"W, V, A, pulse total"| MT
    I3 -->|"mains frequency, mains present"| MT
    I3 -->|"next crossing"| RC
    MT -->|"every 1 s"| CUR
    MT -->|"when due"| EEP
    MT -->|"every 10 s"| RING
    MT -->|"on change"| DAYLOG
    MT -->|"midnight"| DAILY
    MT -->|"overload trip"| RC
    REQ -->|"on / off"| RC
    SCH -->|"schedule, countdown end"| RC
    RC -->|"timed drive"| K1
    RC -->|"every switch: time and source"| EVT
```

The BL0937B gives one pulse train for active power (CF) and a second (CF1) that carries either current or
voltage, chosen by SEL. The latest reading is the one place the display, the web page and MQTT read from.

Every switch is reported to three listeners:

- the meter: a switch-off forces an energy checkpoint, and the switch is written to `events.csv` (needs a valid
  clock; the start-up switch is held back until the SD card is mounted),
- the scheduler: switching off by anything other than the countdown cancels the countdown,
- MQTT: publishes the new state at once.

## 2. Pulse task loop (`bl0937_task`, every 250 ms)

```mermaid
flowchart TD
    A["Every 250 ms<br/>read the calibration gains"] --> B["Take the CF edges<br/>pulse rate to watts, add to the pulse total"]
    B --> C{"settling?<br/>first 1 s after a SEL flip"}
    C -->|"yes"| D["Discard the CF1 edges"]
    C -->|"no"| E["CF1 rate to amps or volts<br/>a silent measuring period means zero"]
    E --> F{"dwell over?<br/>4 s on amps, 2 s on volts"}
    F -->|"yes"| G["Flip SEL to the other quantity"]
    F -->|"no"| H
    D --> H
    G --> H["Publish W, V, A and the pulse total"]
    H --> A
```

Watts update four times a second. Amps and volts each refresh once per six-second cycle, so either can be a few
seconds old. The task starts on volts so the mains voltage is known within 2 s of start-up.

## 3. Meter task loop (`meter_task`, every 1 s)

```mermaid
flowchart TD
    A["Every 1 s<br/>read W, V, A, pulse total, relay, clock, settings"] --> B["SD card housekeeping<br/>mount a new card, release a removed one<br/>once the clock is valid: reload 7 days of history"]
    B --> C["Add energy<br/>new pulses x Wh per pulse x gain<br/>count on-time while the relay is on"]
    C --> D{"local day changed?"}
    D -->|"yes"| E["Append the day to daily.csv,<br/>zero today's totals"]
    D -->|"no"| F
    E --> F{"relay on and amps over<br/>the limit for the delay?"}
    F -->|"yes"| G["Trip the relay"]
    F -->|"no"| H
    G --> H{"checkpoint due?"}
    H -->|"yes"| I["Save energy to the EEPROM"]
    H -->|"no"| J
    I --> J["Publish the reading<br/>adds power factor, frequency, cost"]
    J --> K{"clock valid?"}
    K -->|"yes"| L["History ring: one sample every 10 s<br/>SD day log: a row when due"]
    K -->|"no"| A
    L --> A
```

Energy is counted from pulses, so it keeps adding up without a clock. Only the history ring, the SD rows and the
day change wait for valid time.

| Store | Written when |
|---|---|
| EEPROM checkpoint | 0.01 kWh added and at least 60 s since the last save; or anything changed and 10 min since the last save; or forced (relay switched off, day change, first valid date, energy reset) |
| History ring | every 10 s |
| SD day log | power moved by 1 W or 2 %, at most every 5 s; every relay switch; at least every 5 min |
| SD daily totals | at local midnight |

## 4. Scheduler task loop (`scheduler_task`, every 500 ms)

```mermaid
flowchart TD
    A["Every 500 ms"] --> B{"countdown running<br/>and finished?"}
    B -->|"yes"| C["Switch the relay off<br/>retry next pass if it switched under 1 s ago"]
    B -->|"no"| D
    C --> D{"clock valid and<br/>a new minute?"}
    D -->|"no"| A
    D -->|"yes"| E{"schedule entry<br/>for this minute?"}
    E -->|"no"| A
    E -->|"yes"| F["Switch the relay on or off<br/>refused while an overload trip is latched"]
    F --> A
```

Starting a countdown (menu or web page) switches the relay on at once and off when the time is up.

## 5. Planned changes (not in the code yet)

The charts above show the code as it is. The README lists thirteen open items for the next firmware pass
("Open items for the next firmware pass"); this is what they change here. Redraw the chart in the same change
that brings the code.

| Chart | What changes | README item |
|---|---|---|
| 1, 2 | The pulse and zero-cross interrupts, the relay timer interrupt, the pulse task and the meter task move to core 1 and nothing else runs there | 1 |
| 1, 3 | A storage task on core 0 does every SD write. The meter task still decides which rows are due but puts them in a queue without waiting; the queue is appended to the day file every 10 minutes by default, and earlier on hold C, a restart, a day change, a nearly full buffer, a download or an overload trip | 1 |
| 3, storage table | No card, a closed card or a full card: rows are dropped and counted, nothing else changes | 1 |
| 4 | The scheduler task is pinned to core 0 | 1 |
| 1 | The default power-up rule becomes "As before" in place of "Stay off" | 2 |
| 2 | The pulse interrupt recognises the meter chip's over-current flag (a steady 7.8 kHz in place of pulses, about 36 A) and trips at once; pulses seen while the flag is up are not counted as energy | 3 |
| 3 | The overload limit stays 16 A for 10 s by default and is capped at 20 A | 3 |
| 1 | The trip latch is saved in the ESP32 flash (NVS) with its cause and the current at the trip, and restored at start-up before the power-up rule; MQTT can clear it as well as button A and the web page | 3 |
| 3, storage table | The day log gains four columns at the end of each row: board temperature from the clock chip and from the ESP32-S3, uptime, Wi-Fi signal strength. `events.csv` records the cause of a trip | 3, 4 |
| 3, storage table | Settings, schedule and calibration are also written to `/logs/settings.json` when saved. Logging stops cleanly when the card is nearly full and resumes when space is freed | 4 |
| 2, 3 | The pulse task and the meter task are under the task watchdog. A reading older than 3 s with the relay on opens the relay and latches "Meter fault"; the check also runs outside the meter task | 5 |
| 4 | When the clock becomes valid the scheduler applies the most recent entry that was missed, once, unless the relay was switched by hand, a countdown runs or a trip is latched | 6 |
| 1, 4 | After a power cut or an unplanned restart the power-up rule waits for the restart delay (default 5 s plus up to 2 s at random). A minimum off time, when set, refuses or postpones closing; opening is never delayed | 7 |
| 3 | Relay off and more than 5 W for 5 s raises the "Contact stuck" alarm, kept in flash with the trip latch | 8 |
| 1, 3, storage table | When the zero-cross tracker loses the mains the energy checkpoint is written at once and the write queue is flushed. If the processor keeps running, the relay drive is opened and the return of the mains is handled as a start-up | 9 |
| 2, 3 | Voltage is measured 1 s in every 30 s, current the rest of the time. Between current measurements the overload check uses active power divided by the last voltage as a floor | 10 |
| 1 | Optional: after 200 ms the coil drive drops to a hold duty at 20 kHz or more | 11 |
| 1 | The zero-cross tracker accepts pulses up to 6 ms and keeps the last width and the count of refused pulses | 13 |
