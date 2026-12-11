# Local interface: program flow

How the three side buttons, the lid display and the status LEDs work together. The diagrams are Mermaid: GitHub
renders them, as does VS Code with a Mermaid preview extension.

**Keep in step with the code.** These charts are drawn from the files below. When one of them changes behaviour
(a button action, a page, a timing constant, the start-up order), update the matching chart in the same change.

| Chart | Source |
|---|---|
| Start-up order | `main/app_main.c` |
| Who talks to whom, screens, button loop, display loop | `main/ui.c` |
| Display power, pixel shift, flush | `components/oled/oled.c`, `components/oled/include/oled_shift.h` |
| Display policy from the web page | `components/web_server/web_server.c` (`/api/oled`) |

The metering side is in [power-flow.md](power-flow.md).

## 1. Start-up order

```mermaid
flowchart LR
    A["Relay off<br/>relay_ctrl_init"] --> B["Settings<br/>NVS"]
    B --> C["Inputs<br/>buttons; zero cross and<br/>meter pulses on core 1"]
    C --> D["I2C bus<br/>EEPROM, RTC,<br/>display init + wake"]
    D --> E["Storage<br/>SD card, history ring,<br/>storage writer task"]
    E --> F["Services<br/>meter; relay: saved trip restored,<br/>power-up rule waits for the<br/>restart delay; pulse task, scheduler"]
    F --> G["UI tasks<br/>ui_start"]
    G --> H{"B + C held<br/>for 1 s?"}
    H -->|"yes: setup access point"| I["Network<br/>Wi-Fi, clock, web,<br/>mDNS, MQTT"]
    H -->|"no: saved network"| I
    I --> J["Confirm a new<br/>firmware image"]
    J --> K["Board checks<br/>in the log after 20 s"]
```

The relay is not switched during start-up: if the power-up rule says "on", the relay supervisor does it once the
restart delay is over (`docs/power-flow.md`, chart 6), and the display counts down meanwhile.

Start-up itself runs on core 0. The interrupt service for the zero-cross and meter inputs is installed from a
short task on core 1, so those interrupts run there; the button task and the display task are pinned to core 0.

The display is found and lit on the I2C step, so it shows something before the network is up. The UI tasks start
one step before the B + C check, so the buttons are already live while that check runs.

## 2. Who talks to whom

```mermaid
flowchart LR
    BTN["Buttons A / B / C<br/>GPIO 41 / 42 / 40"]
    WEB["Web page<br/>POST /api/oled"]

    subgraph INPUTS["Read by the display task"]
        MET["Meter reading<br/>W, V, A, PF, Hz, kWh"]
        RLS["Relay state, trip,<br/>last source"]
        HIS["History ring<br/>10 s samples"]
        NET["Clock, Wi-Fi, MQTT,<br/>SD card, mains"]
    end

    UIT["Button and LED task<br/>ui_task, every 20 ms"]
    PWR[("Display power<br/>wake-until, sleep, policy")]
    UIS[("UI state<br/>page, range, menu, message")]
    OLT["Display task<br/>oled_task, every 250 ms"]

    RLY["Relay control"]
    SET["Settings,<br/>countdown timer"]
    SDC["SD card log"]
    LED["RGB and heartbeat LEDs"]

    FB["Framebuffer 128 x 64"]
    SH["Pixel shift<br/>0-4 x 0-1 px"]
    PAN["SH1106 panel on J7"]

    BTN -->|"tap / hold"| UIT
    UIT -->|"toggle, clear trip"| RLY
    UIT -->|"save on leaving the menu"| SET
    UIT -->|"hold C: write what is<br/>waiting, then close"| SDC
    UIT -->|"status colour"| LED
    UIT -->|"wake, sleep"| PWR
    UIT -->|"writes"| UIS
    WEB -->|"policy, timeout, on / off"| PWR
    PWR -->|"lit or not"| OLT
    UIS -->|"what to draw"| OLT
    MET --> OLT
    RLS --> OLT
    HIS -->|"graph query, every 10 s"| OLT
    NET -->|"Network page"| OLT
    OLT -->|"draw"| FB
    FB -->|"flush"| SH
    SH -->|"8 pages, 400 kHz I2C"| PAN
    OLT -->|"panel on / off"| PAN
```

The button task never draws and the display task never acts on the relay. A button press only changes the two
shared stores; the display task picks them up on its next pass, at most 250 ms later. The display task is only
started when a panel answered at 0x3C or 0x3D during start-up.

## 3. Screens and how the buttons move between them

```mermaid
flowchart LR
    OFF["Display off<br/>relay still works"]

    subgraph LIT["Lit"]
        direction LR
        P1["Power<br/>W, V, A, PF, Hz<br/>top row: on / off, a trip<br/>with its cause, an alarm"] -->|"B"| P2["Energy<br/>today, cost, total"]
        P2 -->|"B"| P3["Graph<br/>mean power bars"]
        P3 -->|"B"| P4["Network<br/>IP, Wi-Fi, SD, mains with<br/>the zero-cross pulse width"]
        P4 -->|"B"| P1
        P3 -->|"C: 1 h, 24 h, 7 d"| P3
    end

    MENU["Settings menu<br/>after a power cut, restart delay,<br/>minimum off time, countdown timer,<br/>overload limit, display, Wi-Fi setup<br/>A +   C -   B next item"]
    CODE["Access code<br/>6 digits for the web page,<br/>shown for a minute,<br/>good for 5 minutes"]
    RST["Restart into Wi-Fi setup<br/>access point, 192.168.4.1"]

    OFF -->|"any button<br/>(A also switches the relay)"| LIT
    LIT -->|"C on a page other than Graph,<br/>or timeout (default 2 min)"| OFF
    LIT -->|"hold B 1.5 s"| MENU
    P4 -->|"hold B 1.5 s<br/>(not in setup mode)"| CODE
    MENU -->|"hold B 1.5 s, or 15 s idle:<br/>save and leave"| LIT
    MENU -->|"if Wi-Fi setup = Restart"| RST
```

Outside the menu, button A always switches the relay; after a trip the first press only clears the trip, and
during the minimum off time a press shows the seconds left ("Wait 12s") without switching on.
Leaving the menu also starts the countdown timer if one was picked, which switches the relay on.

The top row of the Power page shows the state: ON, OFF, a trip with its cause (`OVERLOAD 17.2A`, `OVER-CURRENT`,
`METER FAULT`) or an alarm (`CONTACT STUCK`, `NO LOAD`). Its bottom row shows, in this order of precedence: the
wait after a power cut (`On in 12s`), the minimum off time (`Off time 25s`), "Held: restarts" after repeated
unplanned restarts, the countdown, and who switched last; with the relay on it takes turns every 2 s with
`load drawing` / `no load seen` (`no mains` on USB power).

Holding B on the Network page makes a new access code (README, "Security") and shows it in large digits for a
minute in place of that page. In setup mode the Network page shows the setup network's name and its password.

The display is also lit, whatever the timeout says, by:

- a new trip or alarm (once, switching to the Power page; then the normal timeout applies),
- the access code, for the minute it is shown,
- a message on the bottom row for 3 s ("Saved", "Trip cleared", "SD card closed", "Restarting..."),
- the Wi-Fi setup instructions for the first 10 minutes after start-up,
- the *Display: Always on* policy.

In setup mode the setup instructions replace the Power page while the relay is off.

## 4. Button task loop (`ui_task`, every 20 ms)

```mermaid
flowchart TD
    A["Poll A, B, C<br/>tap on release, hold after 1.5 s<br/>in the menu A and C auto-repeat"] --> B{"event?"}
    B -->|"no"| C{"menu open and<br/>idle for 15 s?"}
    C -->|"yes"| D["Save and leave the menu"]
    C -->|"no"| Z
    D --> Z
    B -->|"yes"| E["Note whether the display was lit,<br/>wake it, note the time"]
    E --> F{"menu open?"}
    F -->|"yes"| G["A tap: +<br/>C tap: -<br/>B tap: next item<br/>B hold: save and leave"]
    F -->|"no"| H["A tap: switch the relay, or clear a trip,<br/>or show the seconds of off time left<br/>C hold: write the waiting log rows<br/>and close the SD card"]
    H --> I{"display was lit?"}
    I -->|"no"| J["Wake only"]
    I -->|"yes"| K["B tap: next page<br/>B hold: open the menu; on the Network<br/>page: show the access code<br/>C tap: next graph range, or display off"]
    G --> Z
    J --> Z
    K --> Z
    Z["Update RGB and heartbeat LEDs,<br/>wait 20 ms"] --> A
```

"Display was lit" is decided from the power policy (`oled_enabled()`), not from what the panel is showing, so it
is "no" while the panel is lit only by a message or by the setup instructions.

RGB colour, refreshed twice a second, first match wins: red blinking = a trip is latched; red steady = contact
stuck or no load; blue = relay on; yellow = no Wi-Fi, clock or SD card, the card nearly full, or mains voltage
without a zero-cross lock; green = idle and healthy. The green LED blinks at 1 Hz.

## 5. Display task loop (`oled_task`, every 250 ms)

```mermaid
flowchart TD
    A["Every 250 ms"] --> B["New overload trip: wake the display"]
    B --> C{"lit?<br/>woken or always-on,<br/>menu open,<br/>message or setup text"}
    C -->|"no"| D["Panel off, skip the rest"]
    D --> A
    C -->|"yes"| E["Panel on<br/>step the pixel shift, 1 px per minute"]
    E --> F["Clear the framebuffer,<br/>read the meter"]
    F --> G{"menu open?"}
    G -->|"yes"| H["Menu screen<br/>item n of 5, value, key hints"]
    G -->|"no"| I["Current page<br/>Power, Energy, Graph or Network"]
    H --> J{"message active?"}
    I --> J
    J -->|"yes"| K["Overlay it on the bottom row, inverted"]
    J -->|"no"| L
    K --> L["Flush: apply the shift,<br/>send 8 pages over I2C"]
    L --> A
```

Every pass redraws the whole frame from current data. The pixel shift walks a 5 x 2 grid (up to 4 px right, 1 px
down); pages are laid out inside 124 x 63 px so the shift does not cut content off.

## 6. Planned changes (not in the code yet)

The charts above show the code as it is. Of the fourteen items in the README ("Open items for the next firmware
pass") all but item 11 (coil hold) are in the code, and item 11 changes nothing here.
