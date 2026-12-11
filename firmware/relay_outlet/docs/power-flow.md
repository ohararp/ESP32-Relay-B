# Power monitoring and switching: program flow

How meter chip pulses become readings, stored energy and log files, and how the relay is switched. The diagrams
are Mermaid: GitHub renders them, as does VS Code with a Mermaid preview extension.

**Keep in step with the code.** These charts are drawn from the files below. When one of them changes behaviour
(a period, a threshold, what is stored and when, who may switch the relay), update the matching chart in the same
change.

| Chart | Source |
|---|---|
| Pulse interrupts and pulse task | `components/bl0937/bl0937.c` |
| Which core does what | `components/cores/include/cores.h` |
| Storage writer task and its write rules | `components/storage/storage.c`, `components/storage/include/storage_logic.h` |
| Meter task, checkpoint and logging rules | `components/meter/meter.c`, `components/meter/include/meter_logic.h` |
| Zero-cross tracking | `components/zcd/zcd.c` |
| Relay rules, drive, trips, supervisor task, switch events | `components/relay_ctrl/relay_ctrl.c`, `components/relay_ctrl/include/relay_logic.h` |
| Weekly schedule, catch-up and countdown | `components/scheduler/scheduler.c`, `components/scheduler/include/sched_logic.h` |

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

    subgraph ISR["Interrupts, core 1"]
        I1["Count + timestamp"]
        I2["Timestamp"]
        I3["Track crossings"]
        I4["Relay timer<br/>drives the pin"]
    end

    PT["Pulse task<br/>bl0937, core 1, every 250 ms<br/>pulse rate to watts<br/>shared CF1 to amps, then volts<br/>no pulse for 5 s = 0 W"]
    MT["Meter task<br/>meter, core 1, every 1 s<br/>pulses to energy, on-time today<br/>midnight: close the day<br/>overload timer<br/>power factor, cost"]
    RC["Relay control<br/>only code that drives K1<br/>rules for every request<br/>switches at a zero crossing<br/>latches a trip, kept in flash"]
    SUP["Relay supervisor task<br/>relay_sup, core 0, every 20 ms<br/>restart delay, mains lost,<br/>silent meter (chart 6)"]
    SCH["Scheduler task<br/>sched, core 0, every 500 ms"]
    ST["Storage writer task<br/>storage, core 0<br/>keeps rows in memory<br/>writes every log period<br/>(10 min) or when asked"]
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
    MT -->|"row when due,<br/>never waits"| ST
    MT -->|"midnight: day total"| ST
    ST -->|"one append per period"| DAYLOG
    ST -->|"midnight"| DAILY
    MT -->|"overload trip"| RC
    PT -->|"over-current trip,<br/>meter alive"| RC
    I3 -->|"time since the<br/>last crossing"| SUP
    SUP -->|"power-up rule, open on<br/>mains lost, meter-fault trip"| RC
    REQ -->|"on / off"| RC
    SCH -->|"schedule, countdown end"| RC
    RC -->|"arm, one relay time<br/>before a crossing"| I4
    I4 -->|"timed drive"| K1
    RC -.->|"no mains: at once"| K1
    RC -->|"every switch: time and source"| ST
    ST -->|"with the next write;<br/>an overload trip at once"| EVT
```

The BL0937B gives one pulse train for active power (CF) and a second (CF1) that carries either current or
voltage, chosen by SEL. The latest reading is the one place the display, the web page and MQTT read from.

Core 1 holds only what is marked with it here: the three input interrupts, the relay's hardware timer
interrupt, the pulse task and the meter task. Everything else in this firmware (Wi-Fi, the network stack, web
server, MQTT, scheduler, buttons, display) is on core 0; `components/cores/include/cores.h` has the numbers.
Relay control is not a task: it runs in whichever task asks for a switch, and only arms the timer. Its
supervisor task (chart 6) is on core 0.

Every switch is reported to three listeners:

- the meter: a switch-off forces an energy checkpoint, and the switch is handed to the storage writer for
  `events.csv` (needs a valid clock),
- the scheduler: switching off by anything other than the countdown cancels the countdown,
- MQTT: publishes the new state at once.

## 2. Pulse task loop (`bl0937_task`, core 1, every 250 ms)

```mermaid
flowchart TD
    W["Sleep to the next 250 ms mark"] -->|"woken early by the<br/>pulse interrupt"| O{"over-current signal<br/>still there after 20 ms?"}
    O -->|"yes"| T["Trip the relay: over-current<br/>(through the meter's hook)"]
    O -->|"no: noise"| W
    T --> W
    W -->|"250 ms"| A["Report to the task watchdog<br/>read the calibration gains"]
    A --> B["Take the CF edges<br/>pulse rate to watts, add to the pulse total"]
    B --> C{"settling?<br/>first 1 s after a SEL flip"}
    C -->|"yes"| D["Discard the CF1 edges"]
    C -->|"no"| E["CF1 rate to amps or volts<br/>no pulse for 1 s means zero"]
    E --> F{"turn over?<br/>28 s on amps, 2 s on volts"}
    F -->|"yes"| G["Flip SEL to the other quantity"]
    F -->|"no"| H
    D --> H
    G --> H["Publish W, V, A, the pulse total,<br/>the age of the voltage,<br/>whether amps are being measured now"]
    H --> R["Tell relay control the meter is alive"]
    R --> W
```

Power is measured all the time. Current and voltage share CF1: the voltage barely moves, so it gets 1 s in every
30 s (2 s with its settling time) and the current, which the overload cutoff needs, the other 28 s.

**Over-current signal.** Above about 36 A the meter chip replaces its pulses with a steady 7.8 kHz. The pulse
interrupts (on CF and on CF1: which pin carries it is not confirmed) take eight edges in a row less than 200 us
apart for that signal, stop counting those edges as energy, and wake the pulse task. The task trips only if the
signal is still there 20 ms later, since a trip has to be cleared by hand.

**Supervision.** The task reports to the task watchdog on every pass: if it stops for 5 s the chip restarts. It
also tells relay control that the meter is alive; chart 6 shows what happens when that stops.

## 3. Meter task loop (`meter_task`, core 1, every 1 s)

```mermaid
flowchart TD
    W["Sleep to the next second"] -->|"woken early:<br/>the mains has gone"| X["Add the pulses so far,<br/>save the energy to the EEPROM now,<br/>ask the storage writer to write"]
    X --> W
    W -->|"1 s"| A["Report to the task watchdog<br/>read W, V, A, pulse total, relay, mains, clock, settings"]
    A --> B["Once, when the clock is valid:<br/>ask the storage writer to reload<br/>7 days of history from the card"]
    B --> C["Add energy<br/>new pulses x Wh per pulse x gain<br/>count on-time while the relay is on"]
    C --> D{"local day changed?"}
    D -->|"yes"| E["Hand the day's totals to the<br/>storage writer (it writes now),<br/>zero today's totals"]
    D -->|"no"| F
    E --> F{"relay on and amps over<br/>the limit for the delay?<br/>amps = the larger of measured<br/>and watts / volts"}
    F -->|"yes"| G["Trip the relay: overload,<br/>with the amps"]
    F -->|"no"| S
    G --> S["Alarms (the relay is not switched)<br/>contact stuck: relay off, over 5 W for 5 s<br/>no load: relay on, under the expected watts<br/>zero-cross warning: volts but no lock for 10 s"]
    S --> H{"checkpoint due?"}
    H -->|"yes"| I["Save energy to the EEPROM"]
    H -->|"no"| J
    I --> J["Publish the reading<br/>adds power factor, frequency, cost,<br/>load seen, the alarms"]
    J --> K{"clock valid?"}
    K -->|"yes"| L["History ring: one sample every 10 s<br/>SD day log: a row when due,<br/>into the storage writer's queue"]
    K -->|"no"| W
    L --> W
```

The overload limit is 16 A for 10 s by default and at most 20 A. While the voltage has its turn on CF1 the
current is not measured; active power divided by the last voltage (if it is under a minute old) is then a floor
for it, so a load that steps up in that gap still trips on time. The power factor is worked out only from a
current and a voltage of the same cycle and holds its value in between.

**Alarms.** *Contact stuck*: the relay is off and the load still draws; kept in flash, clears itself after 5 s
under 1 W with the relay off. *No load*: only with the setting "expect a load", only with the mains present,
counted from the moment the relay is on; clears when the load draws or the relay is switched off. *Load seen*
(2 W or more with the relay on) is information, not an alarm.

Energy is counted from pulses, so it keeps adding up without a clock. Only the history ring, the SD rows and the
day change wait for valid time. The meter task never touches the SD card: it decides which rows are due and puts
them in the storage writer's queue without waiting (chart 5).

| Store | Written when |
|---|---|
| EEPROM checkpoint | 0.01 kWh added and at least 60 s since the last save; or anything changed and 10 min since the last save; or forced (relay switched off, day change, first valid date, energy reset); or at once when the mains is lost |
| History ring | every 10 s |
| SD day log, a row is made | power moved by 1 W or 2 %, at most every 5 s; every relay switch; at least every 5 min |
| SD day log, rows reach the card | together, once per log period (setting, 10 min by default, 1 to 60); earlier on a day change, hold C, a restart from the web page or the menu, a download of a log file, an overload trip, or a buffer three quarters full |
| SD event log | with the next write of the day log; a trip, the loss of the mains and a contact-stuck alarm at once |
| SD settings file | whenever the outlet settings, the calibration or the schedule are saved |
| Flash (NVS) | last relay state and its time: every switch asked for; trip latch with its cause and amps: at the trip and when cleared; contact-stuck alarm: when it changes |
| SD daily totals | at local midnight, with the last rows of the day |
| Nothing (rows dropped and counted) | no card, a closed card, a card that is nearly full (under 50 MB free) or refuses the write, or more than 256 rows waiting |

## 4. Scheduler task loop (`scheduler_task`, core 0, every 500 ms)

```mermaid
flowchart TD
    A["Every 500 ms"] --> B{"countdown running<br/>and finished?"}
    B -->|"yes"| C["Switch the relay off<br/>retry next pass if it switched under 1 s ago"]
    B -->|"no"| D
    C --> D{"clock valid?"}
    D -->|"no"| P
    D -->|"yes"| U{"first pass with<br/>a valid clock?"}
    U -->|"yes"| V{"an entry was due since<br/>the relay was last switched,<br/>and no countdown runs?"}
    V -->|"yes"| Q["Catch-up: that entry's<br/>action becomes the waiting action"]
    V -->|"no"| E
    U -->|"no"| E
    Q --> E{"a new minute with<br/>a schedule entry?"}
    E -->|"yes"| F["Its action becomes<br/>the waiting action"]
    E -->|"no"| P
    F --> P{"an action waiting?"}
    P -->|"no"| A
    P -->|"yes"| R["Ask relay control"]
    R -->|"done, or refused<br/>by a trip"| N["Nothing waiting"]
    R -->|"not yet: start-up wait,<br/>minimum off time, 1 s rule"| A
    N --> A
```

Starting a countdown (menu or web page) switches the relay on at once and off when the time is up.

**Catch-up.** An entry that passed while the outlet had no power or no clock would be lost. Once, when the clock
is first known after start-up, the scheduler looks back up to a week for the most recent entry. It is applied if
nobody has switched the relay since it was due (the time of the last switch is kept in flash); a switch at or
after that minute means the entry ran or someone has overridden it. A latched trip refuses it.

**Waiting action.** A schedule action that relay control cannot take yet is tried again on every pass. It is
dropped when someone else switches the relay (button, web page, MQTT, a trip), and replaced by a newer entry.

## 5. Storage writer task loop (`storage_task`, core 0)

```mermaid
flowchart TD
    S["Start: mount the card if one is in;<br/>settings with no valid record in flash<br/>are taken from settings.json"] --> A
    A["Wait for the queue,<br/>at most 200 ms"] --> B{"what arrived?"}
    B -->|"row, switch"| C["Keep it in memory; a row gets<br/>temperatures, uptime, Wi-Fi signal<br/>buffer full: drop it and count"]
    B -->|"day total"| D["Keep it, write now"]
    B -->|"switch from a trip,<br/>the mains lost"| D
    B -->|"write request<br/>(hold C, restart, download)"| W
    B -->|"close request (hold C)"| X["Write, then close the card"]
    B -->|"job (history reload,<br/>settings file)"| J["Run it here"]
    B -->|"nothing"| T
    C --> T["Once a second:<br/>card put in or pulled,<br/>read the log period,<br/>count the period;<br/>once a minute: space left"]
    D --> W
    J --> T
    X --> T
    T --> E{"period over and something waiting,<br/>or a buffer 3/4 full?"}
    E -->|"no"| A
    E -->|"yes"| W["Write: rows to their day files<br/>(one open and close per file),<br/>switches to events.csv,<br/>day totals to daily.csv"]
    W --> F{"card mounted, not<br/>nearly full, and<br/>the write worked?"}
    F -->|"yes"| A
    F -->|"no"| G["Drop what was waiting,<br/>add to the dropped count"]
    G --> A
```

The storage writer is the only task that mounts the card or writes to it. The tasks that hand it something
(the meter task on core 1, and whichever task switched the relay) never wait: a full queue drops the newcomer
and counts it. A task that asks for a write (a restart, a download) may wait for the answer, up to 3 s.
The web server still reads the card directly (downloads, file list, day totals), on core 0.

With no card, a closed card or a full card nothing else changes: metering, switching, the schedule, the
display, the web page and MQTT carry on, and logging resumes by itself at the next period once a good card is
in. The dropped count and the number of rows waiting are under *Device* on the web page. A power cut loses the
rows still in memory, at most one log period.

## 6. Relay control: a request, and the supervisor task (`relay_sup`, core 0, every 20 ms)

```mermaid
flowchart TD
    Q["A request: on or off,<br/>with its source"] --> T{"on, and a<br/>trip is latched?"}
    T -->|"yes"| X1["Refused"]
    T -->|"no"| S{"on, from the schedule,<br/>while the start-up<br/>wait is running?"}
    S -->|"yes"| X2["Not yet"]
    S -->|"no"| N{"already in<br/>that state?"}
    N -->|"yes"| X3["Nothing to do"]
    N -->|"no"| R{"switched under<br/>1 s ago?"}
    R -->|"yes"| X2
    R -->|"no"| M{"on, and the minimum<br/>off time still runs?"}
    M -->|"yes"| X4["Not yet: so many<br/>seconds left"]
    M -->|"no"| D["Switch: arm the timer for a zero<br/>crossing, or drive at once without mains<br/>record time and source,<br/>tell the listeners"]
```

A request by hand (button, web page, MQTT, the countdown) or any "off" also ends the start-up wait: the person
has decided. Opening is refused only by the 1 s rule.

```mermaid
flowchart TD
    A["Every 20 ms"] --> B{"mains just gone?<br/>no crossing for 60 ms"}
    B -->|"yes"| C["Open the relay drive if it was on<br/>log mains-lost, wake the meter task<br/>to save the energy<br/>start the wait for the return"]
    B -->|"no"| D{"mains just back?<br/>tracker locked again"}
    D -->|"yes"| E["Log mains-back"]
    D -->|"no"| F
    C --> F
    E --> F{"a start-up wait running<br/>and now over?"}
    F -->|"yes"| G["Switch on, source boot,<br/>unless tripped or already on"]
    F -->|"no"| H
    G --> H{"relay on and no word from<br/>the meter for 3 s?"}
    H -->|"yes"| I["Trip: meter fault"]
    H -->|"no"| A
    I --> A
```

**Start-up.** A trip saved in flash is restored first. Then the power-up rule gives the target state: off, on,
or as before the cut; always the previous state after a restart that was asked for; always off with a trip
latched or after three unplanned restarts in a row. If the target is on, the supervisor waits for the restart
delay (5 s by default, plus up to 2 s at random; none after a restart that was asked for) and then switches.
The wait is counted with the mains present: an interruption starts it again from the return. On USB power
alone, with no mains ever seen, it simply runs out.

**Mains lost** is judged by the time since the last zero crossing, not by the tracker's lock: the lock drops for
one missed pulse and needs eight good half-cycles to return, which is right for timing a switch and would drop
the load over a glitch here. The relay state that is remembered for "as before" is not changed by an
interruption. When the mains is back, the power-up rule and the restart delay apply as after a power cut.

**Trips.** Overload (meter task), over-current (pulse task) and meter fault (here) open the relay at once,
ignoring the 1 s rule, and latch with their cause and the current. The latch is written to flash and cleared
only by button A, the web page or MQTT; clearing never switches on.

## 7. Planned changes (not in the code yet)

The charts above show the code as it is. Of the fourteen items in the README ("Open items for the next firmware
pass") all but one are in the code; this is what is left. Redraw the chart in the same change that brings the code.

| Chart | What changes | README item |
|---|---|---|
| 6 | Optional: after 200 ms the coil drive drops to a hold duty at 20 kHz or more | 11 |
