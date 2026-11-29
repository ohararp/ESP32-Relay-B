# Schematic layout for gen_sch.py: boxed functional blocks on one flat sheet (exec'd by gen_sch.py, so PARTS, snap, ...
# are in scope).  Coordinates are in units of GU = 2.54 mm (half units land on the 1.27 mm pin grid).
# A block: key, title, note, box=(x0, y0, x1, y1), place={ref: (x, y, rot[, {"text": (rx, ry, vx, vy)}])},
# wires=[(end, end[, [waypoints]])] with end = "REF.pin" (number or name) or a bare (x, y) point,
# names={net: (x, y[, rot]) | [(x, y[, rot]), ...]} = label / power symbol placed on a wire point.
# Pins that no wire touches keep the default stub + label / power symbol (the inter-block references).
GU = 2.54
PAPER, PAPER_W = "A2", 594.0
BARRIER_Y = 92.5 * GU                      # dashed line between the LV half (above) and the mains half (below)

def _u(blk):
    """scale a block written in GU units into mm (box, place, waypoints, names)"""
    b = dict(blk)
    b["box"] = tuple(v * GU for v in blk["box"])
    b["place"] = {r: (s[0] * GU, s[1] * GU, s[2]) + tuple(s[3:]) for r, s in blk["place"].items()}
    ws = []
    for w in blk.get("wires", []):
        e = [(p[0] * GU, p[1] * GU) if not isinstance(p, str) else p for p in w[:2]]
        if len(w) > 2:
            e.append([(p[0] * GU, p[1] * GU) for p in w[2]])
        ws.append(tuple(e))
    b["wires"] = ws
    nm = {}
    for net, spots in blk.get("names", {}).items():
        if isinstance(spots, tuple) and spots and not isinstance(spots[0], tuple):
            spots = [spots]
        nm[net] = [(s[0] * GU, s[1] * GU) + tuple(s[2:]) for s in spots]
    b["names"] = nm
    return b

OX, OY = 122, 120                          # ISLAND SUPPLY block origin
ISLAND_SUPPLY = dict(
    key="ISLAND_SUPPLY", title="ISLAND SUPPLY (mains-referenced, GND = N_OUT)",
    note="Capacitive dropper from L_FUSED: RD1 470R 1W inrush limit, CD1 0.47uF X2 (~21 mA rms at 120 V), RD2 1M bleeder, D3/D4 half-wave, ZD1 5.6 V shunt -> HV_5V -> HT7333 -> HV_3V3.   230 VAC: RD1 1k 2W, CD1 0.22uF.",
    box=(OX - 2, OY, OX + 54, OY + 38),
    place={
        "RD1": (OX + 7, OY + 10, 90),     # pin1 left (L_FUSED label), pin2 right -> DRP1
        "CD1": (OX + 14, OY + 10, 90),    # DRP1 -> DRP2
        "RD2": (OX + 14, OY + 16, 90),    # bleeder under CD1
        "D3":  (OX + 22, OY + 10, 180),   # A left (DRP2) -> K right (HV_5V)
        "D4":  (OX + 19, OY + 20, 270),   # K top (DRP2), A bottom (N_OUT)
        "ZD1": (OX + 27, OY + 20, 270),   # K top (HV_5V), A bottom (N_OUT)
        "CD2": (OX + 32, OY + 20, 0),     # + top
        "CD3": (OX + 37, OY + 20, 0),
        "U12": (OX + 45, OY + 15, 0),     # Vin left, Vout right-top (HV_3V3 label), GND right-bottom
    },
    wires=[
        ("RD1.2", "CD1.1"),
        ("CD1.1", "RD2.1", [(OX + 11, OY + 10), (OX + 11, OY + 16)]),
        ("CD1.2", "RD2.2", [(OX + 17, OY + 10), (OX + 17, OY + 16)]),
        ("CD1.2", "D3.A"),
        ("D4.K", (OX + 19, OY + 10)),                       # T onto the DRP2 run
        ("D3.K", (OX + 42, OY + 10)),                       # HV_5V rail
        ((OX + 42, OY + 10), "U12.Vin", [(OX + 42, OY + 15)]),
        ("ZD1.K", (OX + 27, OY + 10)),
        ("CD2.1", (OX + 32, OY + 10)),
        ("CD3.1", (OX + 37, OY + 10)),
        ("D4.A", (OX + 19, OY + 30)),                       # N_OUT rail
        ((OX + 19, OY + 30), (OX + 49, OY + 30)),
        ("ZD1.A", (OX + 27, OY + 30)),
        ("CD2.2", (OX + 32, OY + 30)),
        ("CD3.2", (OX + 37, OY + 30)),
        ("U12.GND", (OX + 49, OY + 30), [(OX + 49, OY + 17)]),
    ],
    names={"DRP1": (OX + 9, OY + 10), "DRP2": (OX + 17.5, OY + 10), "HV_5V": (OX + 24, OY + 10), "N_OUT": (OX + 21, OY + 30)},
)

BLOCKS = [_u(ISLAND_SUPPLY)]

SHEET_NOTES = [
    (f"{NAME}: compact ESP32-S3-WROOM-1 carrier with isolated 20 A mains relay, BL0937B metering, zero-cross detect, edge-mounted microSD / buttons, Qwiic + OLED ports.  "
     "GPIO map: 1 relay, 8/9 I2C, 10-13 SD, 14/15/16 CF/CF1/SEL, 17 RTC INT, 18 ZCD, 19/20 USB, 21 LED, 38 SD_CD, 40/41/42 buttons C/A/B, 43/44 UART pads, 48 RGB.", 33.02, 22.86, 2.0),
    ("Mains-referenced nets (N_OUT, HV_*, IP_F, IN_F, VP_F, CF_HV, CF1_HV, SEL_HV, CF_LED, CF1_LED, DRP*, VDIV*) and L/N/E stay in the HV strip (board y >= 63.5 mm); LV copper stays y <= 57 mm.", 33.02, 27.94, 1.4),
]

# --------------------------------------------------------------------------- mains half
OX, OY = 180, 98                           # METER block origin
METER = dict(
    key="METER", title="METERING ISLAND: BL0937B (mains-referenced, GND = N_OUT)",
    note="Current: IP/IN across the 1 mR shunt RSH1 (in Neutral) through 1k / 33nF filters.  Voltage: VP from L_FUSED through 5 x 470k + 1k (2351:1).  Vref 1.1 V.  ESPHome hlw8012 model BL0937, voltage_divider 2123, current_resistor 0.001107 (corrects its 1.218 V assumption), sel_pin GPIO16 not inverted (U10 inverts), cf GPIO14, cf1 GPIO15.  CF / CF1 / SEL cross the barrier through U8 / U9 / U10.",
    box=(OX - 2, OY - 2, OX + 48.5, OY + 42),
    place={
        "U7":  (OX + 38, OY + 22, 0),     # VDD IP IN VP left (top to bottom), SEL CF1 CF GND right
        "R13": (OX + 4, OY + 10, 0), "R14": (OX + 4, OY + 14, 0), "R15": (OX + 4, OY + 18, 0),
        "R16": (OX + 4, OY + 22, 0), "R17": (OX + 4, OY + 26, 0),           # divider column, L_FUSED at the top
        "R18": (OX + 10, OY + 32, 0), "C11": (OX + 14, OY + 32, 0),         # VP_F -> N_OUT
        "R12": (OX + 17, OY + 19, 0), "C10": (OX + 21.5, OY + 19, 180),     # IN: R12 pin1 N_OUT up, pin2 IN_F down; C10 pin1 IN_F down
        "R11": (OX + 26, OY + 19, 0), "C9":  (OX + 30.5, OY + 19, 180),     # IP: R11 pin1 N_IN up
        "C13": (OX + 37, OY + 12, 90, {"text": (-2.54, -3.3, -2.54, 3.3)}), "C12": (OX + 37, OY + 15.5, 90, {"text": (-2.54, -3.3, -2.54, 3.3)}),     # HV_3V3 decoupling above U7, N_OUT to the right
        "R24": (OX + 46, OY + 16, 180, {"text": (-9.0, -1.9, -9.0, 1.9)}),  # SEL_HV pull-up: pin1 (SEL_HV) at the bottom
    },
    wires=[
        ("R13.2", "R14.1"), ("R14.2", "R15.1"), ("R15.2", "R16.1"), ("R16.2", "R17.1"),
        ("R17.2", "U7.VP", [(OX + 4, OY + 29), (OX + 32, OY + 29), (OX + 32, OY + 23.5)]),
        ("R18.1", (OX + 10, OY + 29)), ("C11.1", (OX + 14, OY + 29)),
        ("U7.IN", "R12.2", [(OX + 17, OY + 22.5)]), ("C10.1", (OX + 21.5, OY + 22.5)),
        ("U7.IP", "R11.2", [(OX + 26, OY + 21.5)]), ("C9.1", (OX + 30.5, OY + 21.5)),
        ("U7.VDD", (OX + 46, OY + 10), [(OX + 34, OY + 10)]),
        ("C13.1", (OX + 35.5, OY + 10)), ("C12.1", (OX + 35.5, OY + 12)),
        ("R24.2", (OX + 46, OY + 10)),
        ("U7.SEL", "R24.1", [(OX + 46, OY + 20.5)]),
    ],
    names={"VDIV1": (OX + 4, OY + 12, 180), "VDIV2": (OX + 4, OY + 16, 180), "VDIV3": (OX + 4, OY + 20, 180), "VDIV4": (OX + 4, OY + 24, 180),
           "VP_F": (OX + 18, OY + 29), "IN_F": (OX + 22.5, OY + 22.5, 0, "left top"), "IP_F": (OX + 31, OY + 21.5),
           "HV_3V3": (OX + 40, OY + 10), "SEL_HV": (OX + 42.5, OY + 20.5)},
)

OX, OY = 8, 98                             # AC IN / PROTECTION / PSU block origin
AC_IN_PSU = dict(
    key="AC_IN_PSU", title="AC IN, PROTECTION, 5 V PSU",
    note="J3 L/N/E screw terminals.  F1 1 A T (TR5) protects only the PSU, metering and ZCD branch: the 20 A load path through K1 is NOT fused on the board (branch breaker).  RV1 MOV 130 VAC across L_FUSED-N.  PS1 IRM-10-5 5 V / 2 A, 4.2 kVAC isolation, Class II.  E passes straight through to J4.",
    box=(OX, OY - 2, OX + 40, OY + 24),
    place={
        "J3":  (OX + 7, OY + 10, 0, {"text": (-5.5, -10.5, -5.5, -8)}),      # pins left: 1 L (top), 2 N, 3 E; texts above the body
        "F1":  (OX + 12, OY + 8, 0),      # pin1 top (L_IN) -> pin2 (L_FUSED)
        "RV1": (OX + 17, OY + 16, 0),     # L_FUSED top -> N_IN bottom
        "PS1": (OX + 28, OY + 15, 0),     # AC/L top-left, AC/N bottom-left, +Vo / -Vo right
        "#FLG01": (OX + 20, OY + 14, 0), "#FLG02": (OX + 6, OY + 18, 0),
    },
    wires=[
        ("J3.1", "F1.1", [(OX + 4, OY + 9), (OX + 4, OY + 5), (OX + 12, OY + 5)]),
        ("F1.2", "PS1.AC/L", [(OX + 12, OY + 14)]),
        ("RV1.1", (OX + 17, OY + 14)), ("#FLG01.1", (OX + 20, OY + 14)),
        ("J3.2", "PS1.AC/N", [(OX + 3, OY + 10), (OX + 3, OY + 18), (OX + 22, OY + 18), (OX + 22, OY + 16)]),
        ("RV1.2", (OX + 17, OY + 18)), ("#FLG02.1", (OX + 6, OY + 18)),
        ("J3.3", (OX + 5, OY + 13), [(OX + 5, OY + 11)]),
    ],
    names={"L_IN": (OX + 6, OY + 5), "L_FUSED": (OX + 14, OY + 14), "N_IN": (OX + 12, OY + 18), "E": (OX + 5, OY + 13, 270)},
)

OX, OY = 54, 98                            # RELAY / AC OUT block origin
RELAY_OUT = dict(
    key="RELAY_OUT", title="RELAY, SHUNT, AC OUT",
    note="K1 HF105F 30 A / 277 VAC, 5 V coil from VIN (so it clicks on USB power alone), driven by Q1 (RELAY DRIVER block, GPIO1).  Switches LINE only; RSH1 1 mR 3 W in NEUTRAL senses the load current for U7.  JP1 / RS1 / RS2 / CS1 = RC snubber across the contacts for motor loads, DNP by default (leaks ~4 mA into the load when off).",
    box=(OX - 2, OY - 2, OX + 52, OY + 28),
    place={
        "K1":  (OX + 10, OY + 15.5, 0),   # coil 3 (VIN) / 4 (RLY_COIL) left; contacts 5 (L_SW) / 2 (L_IN) right
        "JP1": (OX + 22, OY + 22, 90), "RS1": (OX + 27, OY + 22, 90), "RS2": (OX + 32, OY + 22, 90), "CS1": (OX + 37, OY + 22, 90),
        "RSH1": (OX + 40, OY + 14, 90),   # N_IN left -> N_OUT right
        "J4":  (OX + 50, OY + 14, 0, {"text": (-11.4, -9.0, -11.4, -6.5)}),     # pins left: 1 E (top), 2 N_OUT, 3 L_SW (bottom)
    },
    wires=[
        ("K1.5", "J4.3"),
        ("K1.2", "JP1.1", [(OX + 18, OY + 17), (OX + 18, OY + 22)]),
        ("JP1.2", "RS1.1"), ("RS1.2", "RS2.1"), ("RS2.2", "CS1.1"),
        ("CS1.2", (OX + 40, OY + 15), [(OX + 40, OY + 22)]),
        ("RSH1.2", "J4.2"),
    ],
    names={"L_IN": (OX + 15.5, OY + 17), "L_SW": (OX + 20, OY + 15), "SNUB0": (OX + 24, OY + 22), "SNUB1": (OX + 29, OY + 22),
           "SNUB": (OX + 34, OY + 22), "N_OUT": (OX + 43, OY + 14)},
)


# --------------------------------------------------------------------------- isolation (straddles the barrier)
OX, OY = 126, 80
ISOLATION = dict(
    key="ISOLATION", title="ISOLATION: optocouplers + zero-crossing detector",
    note="U8 / U9 carry the metering pulses CF / CF1 from the island to the ESP32 (emitter follower, 2.2k pull-down); U10 carries SEL the other way (common emitter: inverts, so ESPHome sel_pin is NOT inverted).  ZC1 LTV-814 AC-input opto across L-N through 2 x 47k: output low while |V| > ~45 V, pulse high at every zero crossing (GPIO18).",
    box=(OX - 2, OY - 2, OX + 50, OY + 28),
    place={
        "U8":  (OX + 8, OY + 12.5, 90),   # LED pins 1/2 at the bottom (mains), transistor 3/4 at the top (LV)
        "R20": (OX + 12.5, OY + 4, 90),   # CF pull-down, pin1 left on the CF riser
        "R19": (OX + 7, OY + 20, 180),    # CF_HV (pin1, bottom) -> CF_LED (pin2, top)
        "U9":  (OX + 20, OY + 12.5, 90), "R22": (OX + 24.5, OY + 4, 90), "R21": (OX + 19, OY + 20, 180),
        "U10": (OX + 32, OY + 12.5, 270), # LED pins 1/2 at the top (LV), transistor 3/4 at the bottom (mains)
        "R23": (OX + 33, OY + 5, 0),      # SEL (pin1, top) -> SEL_LED (pin2) into U10 pin 1
        "ZC1": (OX + 44, OY + 12.5, 90),  # LED pins 1/2 bottom (mains), 3 GND / 4 ZCD top
        "RZ3": (OX + 43, OY + 5, 0),      # +3V3 (top) -> ZCD
        "RZ1": (OX + 43, OY + 19, 180), "RZ2": (OX + 46, OY + 19, 180),   # L_FUSED / N_IN (pin1, bottom) -> ZC_AC1 / ZC_AC2
    },
    wires=[
        ("U8.3", (OX + 9, OY + 2)), ("R20.1", (OX + 9, OY + 4)),
        ("U8.1", "R19.2"),
        ("U9.3", (OX + 21, OY + 2)), ("R22.1", (OX + 21, OY + 4)),
        ("U9.1", "R21.2"),
        ("U10.1", "R23.2"),
        ("ZC1.4", "RZ3.2"),
        ("ZC1.1", "RZ1.2"), ("ZC1.2", "RZ2.2", [(OX + 45, OY + 16.5), (OX + 46, OY + 16.5)]),
    ],
    names={"CF": (OX + 9, OY + 2), "CF1": (OX + 21, OY + 2), "CF_LED": (OX + 7, OY + 17.5, 180), "CF1_LED": (OX + 19, OY + 17.5, 180),
           "SEL_LED": (OX + 33, OY + 7.5), "ZCD": (OX + 43, OY + 7.5), "ZC_AC1": (OX + 43, OY + 17, 180), "ZC_AC2": (OX + 46, OY + 17)},
)

# --------------------------------------------------------------------------- LV half
OX, OY = 126, 48
DRIVER = dict(
    key="DRIVER", title="RELAY DRIVER",
    note="GPIO1 -> R25 -> Q1 AO3400A pulls the K1 coil (RELAY block) to GND; R26 keeps the relay off while the ESP32 boots.  D1 flyback, D2 relay-ON indicator.  Coil supply is VIN so the relay works on USB power alone.",
    box=(OX - 2, OY, OX + 50, OY + 26),
    place={
        "R25": (OX + 12, OY + 16, 90),    # RELAY_DRV (pin1, left) -> QG
        "Q1":  (OX + 18, OY + 16, 0, {"text": (3, -1, 3, 1)}),     # G left, D top, S bottom
        "R26": (OX + 14, OY + 20, 0),     # QG (pin1, top) -> GND
        "D1":  (OX + 19, OY + 8, 270),    # K top (VIN), A bottom (RLY_COIL); Q1.D is at x+1
        "R27": (OX + 24, OY + 8, 0),      # VIN (top) -> LED_A
        "D2":  (OX + 24, OY + 12, 90),    # A top (LED_A), K bottom (RLY_COIL)
    },
    wires=[
        ("R25.2", "Q1.G"), ("R26.1", (OX + 14, OY + 16)),
        ("Q1.D", "D1.A"), ("D1.K", "R27.1", [(OX + 19, OY + 5), (OX + 24, OY + 5)]),
        ("R27.2", "D2.A"), ("D2.K", (OX + 19, OY + 14)),
    ],
    names={"QG": (OX + 14.5, OY + 16), "VIN": (OX + 20, OY + 5), "RLY_COIL": (OX + 19, OY + 11), "LED_A": (OX + 24, OY + 9.5)},
)

OX, OY = 74, 14
POWER_BLK = dict(
    key="POWER", title="5 V ORING + 3.3 V LDO",
    note="VBUS (USB) and PSU_5V (IRM-10-5) OR through D5 / D6 into VIN: 220uF bulk for relay coil + Wi-Fi peaks, then U2 AP7361C 3.3 V 1 A.  PWRLED1 shows 3V3.",
    box=(OX, OY, OX + 50, OY + 34),
    place={
        "D5": (OX + 10, OY + 8, 180), "D6": (OX + 10, OY + 14, 180),      # A left, K right -> VIN
        "#FLG05": (OX + 6, OY + 8, 0), "#FLG03": (OX + 23, OY + 14, 0),
        "C14": (OX + 15, OY + 17, 0), "C15": (OX + 19, OY + 17, 0), "C16": (OX + 23, OY + 17, 0),
        "U2": (OX + 30, OY + 14, 0),
        "C17": (OX + 37, OY + 17, 0), "C18": (OX + 41, OY + 17, 0),
        "R4": (OX + 45, OY + 17, 0), "PWRLED1": (OX + 45, OY + 22, 90),   # A top, K bottom
    },
    wires=[
        ("D5.A", (OX + 3, OY + 8)), ("#FLG05.1", (OX + 6, OY + 8)),
        ("D5.K", "D6.K", [(OX + 13, OY + 8), (OX + 13, OY + 14)]),
        ("D6.K", "U2.VI"), ("#FLG03.1", (OX + 23, OY + 14)),
        ("C14.1", (OX + 15, OY + 14)), ("C15.1", (OX + 19, OY + 14)), ("C16.1", (OX + 23, OY + 14)),
        ("U2.VO", (OX + 45, OY + 14)), ((OX + 41, OY + 14), (OX + 41, OY + 12)),
        ("C17.1", (OX + 37, OY + 14)), ("C18.1", (OX + 41, OY + 14)), ("R4.1", (OX + 45, OY + 14)),
        ("R4.2", "PWRLED1.A"),
    ],
    names={"VBUS": (OX + 3, OY + 8), "VIN": (OX + 16.5, OY + 14), "+3V3": (OX + 41, OY + 12), "PWRLED_A": (OX + 45, OY + 19.5, 180)},
)

OX, OY = 74, 52
USB = dict(
    key="USB", title="USB-C + ESD",
    note="J1 USB 2.0 receptacle (16 pin), 5.1k CC pull-downs = UFP, U3 USBLC6-2SC6 ESD on D+/D- into the native USB of the S3 (GPIO19/20).  VBUS feeds the ORing diode D5.",
    box=(OX, OY, OX + 50, OY + 36),
    place={
        "J1": (OX + 14, OY + 8, 180, {"text": (7, -1.5, 7, 4.5)}),     # pins along the bottom, shell on top
        "R2": (OX + 10.5, OY + 16, 0), "R1": (OX + 19, OY + 16, 0),     # CC2 / CC1 pull-downs
        "U3": (OX + 32, OY + 14, 0),      # 1/3 connector side left, 6/4 module side right, 5 VBUS top, 2 GND bottom
    },
    wires=[
        ("J1.A9", "J1.A4", [(OX + 9.5, OY + 14), (OX + 6, OY + 14), (OX + 6, OY + 3), (OX + 26, OY + 3), (OX + 26, OY + 14), (OX + 18.5, OY + 14)]),
        ("U3.5", (OX + 26, OY + 3), [(OX + 32, OY + 3)]),
        ("J1.B5", "R2.1"),
        ("J1.A5", "R1.1", [(OX + 16.5, OY + 11), (OX + 19, OY + 11)]),
    ],
    names={"VBUS": (OX + 14, OY + 3), "CC2": (OX + 10.5, OY + 12.5), "CC1": (OX + 17, OY + 11)},
)

OX, OY = 126, 14
UI = dict(
    key="UI", title="USER INTERFACE: buttons, status LED, RGB LED",
    note="BA1 / BB1 / BC1 side-actuated tactile switches at the board edge (GPIO41 / 42 / 40, internal pull-ups, pads 3/4 are the cover tabs).  SLED1 status LED on GPIO21 with a light pipe in the lid.  NP1 SK6805 addressable RGB on GPIO48 (3V3 supply).",
    box=(OX, OY, OX + 50, OY + 30),
    place={
        "BA1": (OX + 10, OY + 8, 0), "BB1": (OX + 10, OY + 14, 0), "BC1": (OX + 10, OY + 20, 0),
        "R8": (OX + 28, OY + 8, 90), "SLED1": (OX + 36, OY + 8, 180),
        "NP1": (OX + 34, OY + 16, 0), "C19": (OX + 25, OY + 18, 270),
    },
    wires=[
        ("BA1.2", (OX + 14, OY + 8)), ("BA1.3", (OX + 14, OY + 9)), ((OX + 14, OY + 8), (OX + 14, OY + 10)),
        ("BB1.2", (OX + 14, OY + 14)), ("BB1.3", (OX + 14, OY + 15)), ((OX + 14, OY + 14), (OX + 14, OY + 16)),
        ("BC1.2", (OX + 14, OY + 20)), ("BC1.3", (OX + 14, OY + 21)), ((OX + 14, OY + 20), (OX + 14, OY + 22)),
        ("R8.2", "SLED1.A"), ("SLED1.K", (OX + 39, OY + 10), [(OX + 39, OY + 8)]),
        ("NP1.VDD", (OX + 28, OY + 19), [(OX + 28, OY + 16.5)]), ("C19.1", (OX + 28, OY + 18)),
        ("NP1.GND", (OX + 39, OY + 18), [(OX + 39, OY + 15.5)]),
    ],
    names={"GND": [(OX + 14, OY + 10), (OX + 14, OY + 16), (OX + 14, OY + 22), (OX + 39, OY + 10), (OX + 39, OY + 18)],
           "+3V3": (OX + 28, OY + 19, 180), "SLED_A": (OX + 30.5, OY + 8)},
)

OX, OY = 182, 16
I2C_STORAGE = dict(
    key="I2C_STORAGE", title="I2C PORTS, EEPROM, RTC (DNP), microSD",
    note="SDA / SCL (GPIO8 / 9) with 4.7k pull-ups: two Qwiic jacks J5 / J6, the JST-XH OLED port J7 (lid-mounted 0.96\" SSD1306 at 0x3C), AT24CS32 EEPROM U6 (0x50, unique serial).  DS3231MZ RTC U4 + CR1220 B1 are footprint-only (DNP).  microSD on SPI (GPIO10-13), card detect GPIO38.",
    box=(OX - 2, OY - 2, OX + 48, OY + 54),
    place={
        "R6": (OX + 6.5, OY + 7.5, 0), "R7": (OX + 4.5, OY + 15, 180),       # SDA pull-up above its rail, SCL pull-up below (no crossing)
        "J5": (OX + 10, OY + 18, 0), "J6": (OX + 20, OY + 18, 0),
        "J7": (OX + 30, OY + 20, 0, {"text": (-5, -9, -9, 9)}),
        "U6": (OX + 40, OY + 22, 0, {"text": (-12, -9, -2, 11)}), "C6": (OX + 36, OY + 33, 0),
        "U4": (OX + 10, OY + 32, 0, {"text": (-9, -12, -2, 7)}), "B1": (OX + 4, OY + 42, 180), "#FLG06": (OX + 14, OY + 44, 0),
        "C5": (OX + 6, OY + 47, 0), "R5": (OX + 9, OY + 47, 0),
        "Card1": (OX + 30, OY + 40, 0), "R9": (OX + 22, OY + 34, 0), "R10": (OX + 22, OY + 47, 180), "C8": (OX + 40, OY + 40, 0),
    },
    wires=[
        ((OX + 1, OY + 10), (OX + 45, OY + 10)), ("R6.2", (OX + 6.5, OY + 10)),           # SDA rail
        ((OX + 3, OY + 12), (OX + 46.5, OY + 12)), ("R7.2", (OX + 4.5, OY + 12)),         # SCL rail
        ("J5.3", (OX + 10.5, OY + 10)), ("J5.4", (OX + 11.5, OY + 12)),
        ("J6.3", (OX + 20.5, OY + 10)), ("J6.4", (OX + 21.5, OY + 12)),
        ("J7.3", (OX + 26, OY + 12), [(OX + 26, OY + 21)]), ("J7.4", (OX + 25, OY + 10), [(OX + 25, OY + 22)]),
        ("U6.SDA", (OX + 45, OY + 10), [(OX + 45, OY + 21)]), ("U6.SCL", (OX + 46.5, OY + 12), [(OX + 46.5, OY + 22)]),
        ("U6.A0", (OX + 35, OY + 21)), ("U6.A1", (OX + 35, OY + 22)), ("U6.A2", (OX + 35, OY + 23)), ((OX + 35, OY + 21), (OX + 35, OY + 25)),
        ("U6.WP", (OX + 47, OY + 25), [(OX + 47, OY + 23)]), ("U6.GND", (OX + 38, OY + 26), [(OX + 40, OY + 26)]),
        ("U4.SCL", (OX + 3, OY + 12), [(OX + 3, OY + 30)]), ("U4.SDA", (OX + 1, OY + 10), [(OX + 1, OY + 31)]),
        ("U4.VBAT", (OX + 8, OY + 26), [(OX + 9, OY + 26)]),
        ("Card1.4", (OX + 20.5, OY + 39)), ("Card1.6", (OX + 20.5, OY + 41)),
        ("R9.2", "Card1.2", [(OX + 22, OY + 37)]), ("R10.2", "Card1.9", [(OX + 22, OY + 44)]),
    ],
    names={"SDA": (OX + 14, OY + 10), "SCL": (OX + 14, OY + 12), "GND": [(OX + 35, OY + 25), (OX + 47, OY + 25), (OX + 38, OY + 26), (OX + 20.5, OY + 41, 270)],
           "+3V3": (OX + 20.5, OY + 39, 90), "VBAT_RTC": (OX + 8, OY + 26, 180),
           "SD_CS": (OX + 23, OY + 37), "SD_CD": (OX + 23, OY + 44)},
)

OX, OY = 8, 14
MODULE = dict(
    key="MODULE", title="ESP32-S3-WROOM-1-N16R8",
    note="16 MB flash, 8 MB octal PSRAM (GPIO35-37 unusable).  EN: 10k pull-up + 100nF + RESET button; GPIO0 BOOT button for download mode; GPIO3 / 45 / 46 strapping pins left open.  UART0 on TP1 / TP2.  J8 spare GPIO header (DNP).",
    box=(OX - 2, OY, OX + 62, OY + 74),
    place={
        "U1": (OX + 30, OY + 38, 0),
        "C1": (OX + 33, OY + 20, 180), "C2": (OX + 37, OY + 20, 180),      # +3V3 at the bottom, GND up
        "R3": (OX + 18, OY + 22, 0), "C4": (OX + 15, OY + 30, 0),
        "SW1": (OX + 8, OY + 27, 180, {"text": (-3, -3, 0.5, -3)}), "SW2": (OX + 8, OY + 38, 180, {"text": (-3, -3, 0.5, -3)}),      # pin1 on the right
        "TP1": (OX + 52, OY + 62, 0), "TP2": (OX + 56, OY + 62, 0),
        "J8": (OX + 56, OY + 30, 0),
    },
    wires=[
        ("U1.2", (OX + 37, OY + 24), [(OX + 30, OY + 24)]), ("C1.1", (OX + 33, OY + 24)), ("C2.1", (OX + 37, OY + 24)),
        ("R3.2", "U1.3", [(OX + 18, OY + 29)]), ((OX + 15, OY + 29), (OX + 18, OY + 29)), ("C4.1", (OX + 15, OY + 29)), ("SW1.1", (OX + 15, OY + 29), [(OX + 11, OY + 29)]),
        ("SW1.2", (OX + 4, OY + 27)), ("SW1.3", (OX + 4, OY + 26)), ((OX + 4, OY + 26), (OX + 4, OY + 29)),
        ("SW1.4", (OX + 12, OY + 24), [(OX + 12, OY + 26)]),
        ("SW2.1", (OX + 13, OY + 38)),
        ("SW2.2", (OX + 4, OY + 38)), ("SW2.3", (OX + 4, OY + 37)), ((OX + 4, OY + 37), (OX + 4, OY + 40)),
        ("SW2.4", (OX + 12, OY + 35), [(OX + 12, OY + 37)]),
    ],
    names={"+3V3": (OX + 30, OY + 24), "EN": (OX + 20, OY + 29), "BOOT": (OX + 13, OY + 38),
           "GND": [(OX + 4, OY + 29), (OX + 12, OY + 24, 180), (OX + 4, OY + 40), (OX + 12, OY + 35, 180)]},
)

OX, OY = 8, 126
MECH = dict(
    key="MECH", title="MOUNTING, TEST POINT, ERC FLAGS",
    note="H1 / H2 grounded (LV corners), H3 / H4 plain holes in the mains corners (3 mm copper keepout, nylon lid screws).",
    box=(OX, OY, OX + 40, OY + 12),
    place={"H1": (OX + 4, OY + 6, 0), "H2": (OX + 8, OY + 6, 0), "H3": (OX + 12, OY + 6, 0), "H4": (OX + 16, OY + 6, 0),
           "TP3": (OX + 22, OY + 5, 0), "#FLG04": (OX + 28, OY + 6, 0)},
)

BLOCKS = [_u(b) for b in (MODULE, POWER_BLK, USB, UI, DRIVER, I2C_STORAGE, ISOLATION, AC_IN_PSU, RELAY_OUT, ISLAND_SUPPLY, METER, MECH)]
