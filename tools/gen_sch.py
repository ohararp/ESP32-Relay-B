#!/usr/bin/env python3
"""Generate ESP32-Relay-B.kicad_sch / .kicad_pro / .kicad_dru / lib tables from the PARTS table.

Rev B = compact board: bare ESP32-S3-WROOM-1 module (ESP32-B style LV section), no Feather socket,
edge-mounted microSD and side-actuated buttons, JST-XH OLED port, zero-crossing detector,
plus the rev A mains / relay / BL0937 metering island unchanged.

Stdlib only.  Deterministic except for UUIDs.  Run:  python3 tools/gen_sch.py
"""
import json, os, re, sys, uuid, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
NAME = "ESP32-Relay-B"
REV_A = "/Users/ohararp/My Drive/OHARARP/KiCad/ESP32-Relay"
REV_A_SCH = f"{REV_A}/ESP32-Relay.kicad_sch"          # donor for a few embedded symbols (microSD, LED, coin cell, Qwiic)
REV_A_PRO = f"{REV_A}/ESP32-Relay.kicad_pro"          # base for the project settings
STOCK_SYM = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols"
PROJ_SYM = f"{PROJ}/libs/{NAME}.kicad_sym"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
ROOT_UUID = "6f2b8d4e-1a5c-4e7b-9d3f-3c2e5f7a9b02"   # fixed so .kicad_pro / pcb paths stay stable

def U():
    return str(uuid.uuid4())

# --------------------------------------------------------------------------- s-expr helpers
def blocks(text, head):
    i = 0
    while (i := text.find(head, i)) != -1:
        j = i; depth = 0; instr = False
        while True:
            c = text[j]
            if instr:
                if c == '"' and text[j-1] != '\\':
                    instr = False
            elif c == '"':
                instr = True
            elif c == '(':
                depth += 1
            elif c == ')':
                depth -= 1
                if depth == 0:
                    break
            j += 1
        yield text[i:j+1]
        i = j

def first(text, head):
    for b in blocks(text, head):
        return b
    return None

def lib_pins(block):
    pins = []
    for p in blocks(block, "(pin "):
        m = re.search(r"\(pin (\S+) (\S+)\s*\(at ([-\d.]+) ([-\d.]+) ([-\d.]+)\)\s*\(length ([\d.]+)\)", p)
        if not m:
            continue
        name = re.search(r'\(name "([^"]*)"', p).group(1)
        num = re.search(r'\(number "([^"]*)"', p).group(1)
        pins.append((num, name, float(m.group(3)), float(m.group(4)), int(float(m.group(5))), float(m.group(6))))
    return pins

# --------------------------------------------------------------------------- library loading
_stock_cache = {}
def stock_lib(libname):
    if libname not in _stock_cache:
        path = f"{STOCK_SYM}/{libname}.kicad_sym" if libname != NAME else PROJ_SYM
        t = open(path, encoding="utf-8").read()
        d = {}
        for b in blocks(t, '\n\t(symbol "'):
            d[re.match(r'\n\t\(symbol "([^"]+)"', b).group(1)] = b
        _stock_cache[libname] = d
    return _stock_cache[libname]

def flatten(libname, symname):
    lib = stock_lib(libname)
    if symname not in lib:
        sys.exit(f"symbol {libname}:{symname} not found")
    blk = lib[symname]
    m = re.search(r'\(extends "([^"]+)"\)', blk)
    if m:
        parent = lib[m.group(1)]
        body = parent
        for prop in blocks(blk, '(property "'):
            pname = re.match(r'\(property "([^"]+)"', prop).group(1)
            pb = first(body, f'(property "{pname}"')
            if pb:
                body = body.replace(pb, prop, 1)
            else:
                last = list(blocks(body, '(property "'))[-1]
                body = body.replace(last, last + "\n\t\t" + prop, 1)
        body = body.replace(f'(symbol "{m.group(1)}_', f'(symbol "{symname}_')
        body = body.replace(f'(symbol "{m.group(1)}"', f'(symbol "{libname}:{symname}"', 1)
        blk = body
    else:
        blk = blk.replace(f'(symbol "{symname}"', f'(symbol "{libname}:{symname}"', 1)
    return "\n".join("\t" + ln if ln.strip() else ln for ln in blk.strip("\n").split("\n"))

# donor symbols embedded in the rev A sheet (they came from easyeda2kicad / SamacSys libs that are not project libs)
DONOR = {"easyeda2kicad:TFPUSH", "easyeda2kicad:PSC-1608U50GC-G4", "SamacSys_Parts:S8411-45R", "easyeda2kicad:SM04B-SRSS-TB(LF)(SN)"}
embedded = {}
_old = open(REV_A_SCH, encoding="utf-8").read()
for b in blocks(first(_old, "\n\t(lib_symbols"), '\n\t\t(symbol "'):
    n = re.match(r'\n\t\t\(symbol "([^"]+)"', b).group(1)
    if n in DONOR:
        embedded[n] = b
assert set(embedded) == DONOR, set(embedded)

def lib_block(lib_id):
    if lib_id in embedded:
        return embedded[lib_id]
    libname, symname = lib_id.split(":", 1)
    embedded[lib_id] = flatten(libname, symname)
    return embedded[lib_id]

# IRM-10-5 -Vo is a power output in the stock symbol; with the ORing diodes and USB also sourcing GND it must be passive
irm = lib_block("Converter_ACDC:IRM-10-5")
for p_ in blocks(irm, "(pin power_out"):
    if '(name "-Vo"' in p_:
        embedded["Converter_ACDC:IRM-10-5"] = irm.replace(p_, p_.replace("(pin power_out", "(pin passive", 1))

# --------------------------------------------------------------------------- parts table
# net spec: plain -> local label; keys of POWER -> power symbol; "NC" -> no-connect
POWER = {"GND": "power:GND", "+3V3": "power:+3V3", "VBUS": "power:VBUS"}

LCSC_DS = "https://www.lcsc.com/product-detail/{}.html"
def P(ref, lib_id, value, fp, pins, lcsc="", desc="", dnp=False, ds=""):
    return dict(ref=ref, lib_id=lib_id, value=value, fp=fp, pins=pins, lcsc=lcsc, desc=desc, dnp=dnp,
                ds=ds or (LCSC_DS.format(lcsc) if lcsc else ""))

R0603 = "Resistor_SMD:R_0603_1608Metric"
R1206 = "Resistor_SMD:R_1206_3216Metric"
R2512 = "Resistor_SMD:R_2512_6332Metric"
C0603 = "Capacitor_SMD:C_0603_1608Metric"
C0805 = "Capacitor_SMD:C_0805_2012Metric"
SOIC8 = "Package_SO:SOIC-8_3.9x4.9mm_P1.27mm"
OPTO = f"{NAME}:OPTO-SMD-4_L4.6-W6.5-P2.54-LS10.3-BL"
LED = "easyeda2kicad:PSC-1608U50GC-G4"
LED_FP = f"{NAME}:LED0603-RD_GREEN"

def R(ref, value, pins, lcsc, desc="", fp=R0603, dnp=False):
    return P(ref, "Device:R", value, fp, pins, lcsc, desc, dnp=dnp)
def C(ref, value, pins, lcsc, desc="", fp=C0603, dnp=False):
    return P(ref, "Device:C", value, fp, pins, lcsc, desc, dnp=dnp)

PARTS = [
 # ---- row 0: MCU, USB, power path ---------------------------------------------------------------
 P("U1", "RF_Module:ESP32-S3-WROOM-1", "ESP32-S3-WROOM-1-N16R8", f"{NAME}:ESP32-S3-WROOM-1",
   {"1": "GND", "40": "GND", "41": "GND", "3V3": "+3V3", "EN": "EN", "IO0": "BOOT", "IO1": "RELAY_DRV", "IO2": "EXP_IO2",
    "IO3": "NC", "IO4": "EXP_IO4", "IO5": "EXP_IO5", "IO6": "EXP_IO6", "IO7": "EXP_IO7", "IO8": "SDA", "IO9": "SCL",
    "IO10": "SD_CS", "IO11": "MOSI", "IO12": "SCK", "IO13": "MISO", "IO14": "CF", "IO15": "CF1", "IO16": "SEL",
    "IO17": "RTC_INT", "IO18": "ZCD", "USB_D-": "USB_DN", "USB_D+": "USB_DP", "IO21": "STATUS_LED",
    "IO35": "NC", "IO36": "NC", "IO37": "NC", "IO38": "SD_CD", "IO39": "EXP_IO39", "IO40": "BTN_C", "IO41": "BTN_A",
    "IO42": "BTN_B", "IO45": "NC", "IO46": "NC", "IO47": "EXP_IO47", "IO48": "NEOPIXEL", "RXD0": "RX", "TXD0": "TX"},
   "C2913202", "ESP32-S3-WROOM-1-N16R8 (16 MB flash, 8 MB octal PSRAM). GPIO0/3/45/46 strapping, 35-37 PSRAM: not used",
   ds="https://www.espressif.com/sites/default/files/documentation/esp32-s3-wroom-1_wroom-1u_datasheet_en.pdf"),
 C("C1", "100nF", {"1": "+3V3", "2": "GND"}, "C1591", "Module 3V3 decoupling (at pin 2)"),
 C("C2", "10uF", {"1": "+3V3", "2": "GND"}, "C85713", "Module 3V3 bulk (at pin 2)"),
 R("R3", "10kΩ", {"1": "+3V3", "2": "EN"}, "C98220", "EN pull-up"),
 C("C4", "100nF", {"1": "EN", "2": "GND"}, "C1591", "EN reset delay"),
 P("SW1", f"{NAME}:TS365CA", "RESET", f"{NAME}:SW-SMD_TS365CA", {"1": "EN", "2": "GND", "3": "GND", "4": "GND"}, "C2681480", "Reset: side-actuated tactile at the board edge, through the case wall"),
 P("SW2", f"{NAME}:TS365CA", "BOOT", f"{NAME}:SW-SMD_TS365CA", {"1": "BOOT", "2": "GND", "3": "GND", "4": "GND"}, "C2681480", "Boot / download mode: side-actuated, through the case wall"),
 P("J1", f"{NAME}:USB-TYPE-C-019", "USB-C 16P", f"{NAME}:TYPE-C-SMD_HX-TYPE-C-16PIN",
   {"A1": "GND", "A12": "GND", "A4": "VBUS", "A9": "VBUS", "A5": "CC1", "B5": "CC2", "A6": "USB_DP_C", "B6": "USB_DP_C",
    "A7": "USB_DN_C", "B7": "USB_DN_C", "A8": "NC", "B8": "NC", "1": "GND"},
   "C2927039", "USB-C 2.0 receptacle, 16 pin (DEALON USB-TYPE-C-019), native USB of the S3"),
 R("R1", "5.1kΩ", {"1": "CC1", "2": "GND"}, "C23186", "USB-C CC pull-down (UFP)"),
 R("R2", "5.1kΩ", {"1": "CC2", "2": "GND"}, "C23186", ""),
 # ---- row 1
 P("U3", "Power_Protection:USBLC6-2SC6", "USBLC6-2SC6", "Package_TO_SOT_SMD:SOT-23-6",
   {"1": "USB_DN_C", "6": "USB_DN", "3": "USB_DP_C", "4": "USB_DP", "2": "GND", "5": "VBUS"},
   "C7519", "USB ESD protection (ESP32-B had none)"),
 P("D5", "Diode:SS34", "SS34", "Diode_SMD:D_SMA", {"K": "VIN", "A": "VBUS"}, "C8678", "USB 5 V ORing diode"),
 P("D6", "Diode:SS34", "SS34", "Diode_SMD:D_SMA", {"K": "VIN", "A": "PSU_5V"}, "C8678", "PSU 5 V ORing diode"),
 P("C14", "Device:C_Polarized", "220uF 16V", "Capacitor_SMD:CP_Elec_6.3x7.7", {"1": "VIN", "2": "GND"}, "C3342", "VIN bulk (relay coil + Wi-Fi peaks)"),
 C("C15", "100nF", {"1": "VIN", "2": "GND"}, "C1591", ""),
 P("U2", "Regulator_Linear:AP7361C-33E", "AP7361C-33E", "Package_TO_SOT_SMD:SOT-223-3_TabPin2",
   {"VI": "VIN", "GND": "GND", "VO": "+3V3"}, "C500795", "3.3 V 1 A LDO, 360 mV dropout (SOT-223: 1 IN, 2 GND/tab, 3 OUT)"),
 C("C16", "10uF", {"1": "VIN", "2": "GND"}, "C15850", "LDO input", fp=C0805),
 C("C17", "10uF", {"1": "+3V3", "2": "GND"}, "C15850", "LDO output", fp=C0805),
 C("C18", "1uF", {"1": "+3V3", "2": "GND"}, "C15849", "1uF 50V X5R (was C5673 25V; 50V sibling is cheaper at LCSC)"),
 P("#FLG03", "power:PWR_FLAG", "PWR_FLAG", "", {"1": "VIN"}, "", "ERC: VIN is fed through diodes"),
 # ---- row 2: LEDs, buttons, I2C
 R("R4", "1kΩ", {"1": "+3V3", "2": "PWRLED_A"}, "C21190", "Power LED series"),
 P("PWRLED1", LED, "PSC-1608U50GC-G4", LED_FP, {"A": "PWRLED_A", "K": "GND"}, "C22371298", "3V3 present (green 0603)"),
 R("R8", "1kΩ", {"1": "STATUS_LED", "2": "SLED_A"}, "C21190", "Status LED series (GPIO21)"),
 P("SLED1", LED, "PSC-1608U50GC-G4", LED_FP, {"A": "SLED_A", "K": "GND"}, "C22371298", "Status LED (green 0603, light pipe in the lid)"),
 P("NP1", f"{NAME}:SK6805-EC15", "SK6805-EC15", f"{NAME}:LED-SMD_4P-L1.5-W1.5-BL",
   {"DIN": "NEOPIXEL", "VDD": "+3V3", "DOUT": "NC", "GND": "GND"}, "C2890035", "Addressable RGB LED on GPIO48 (3V3 supply as on ESP32-B)"),
 C("C19", "100nF", {"1": "+3V3", "2": "GND"}, "C1591", "NP1 decoupling"),
 P("BA1", f"{NAME}:TS365CA", "BTN A", f"{NAME}:SW-SMD_TS365CA", {"1": "BTN_A", "2": "GND", "3": "GND", "4": "GND"},
   "C2681480", "Side-actuated tactile at the board edge (GPIO41, internal pull-up). Pads 3/4 = cover tabs"),
 P("BB1", f"{NAME}:TS365CA", "BTN B", f"{NAME}:SW-SMD_TS365CA", {"1": "BTN_B", "2": "GND", "3": "GND", "4": "GND"}, "C2681480", "GPIO42"),
 P("BC1", f"{NAME}:TS365CA", "BTN C", f"{NAME}:SW-SMD_TS365CA", {"1": "BTN_C", "2": "GND", "3": "GND", "4": "GND"}, "C2681480", "GPIO40"),
 R("R6", "4.7kΩ", {"1": "+3V3", "2": "SDA"}, "C23162", "I2C pull-up"),
 # ---- row 3: I2C devices, microSD
 R("R7", "4.7kΩ", {"1": "+3V3", "2": "SCL"}, "C23162", "I2C pull-up"),
 P("J5", "easyeda2kicad:SM04B-SRSS-TB(LF)(SN)", "QWIIC", f"{NAME}:CONN-SMD_4P-P1.00_SM04B-SRSS-TB-LF-SN",
   {"1": "GND", "2": "+3V3", "3": "SDA", "4": "SCL", "5": "GND", "6": "GND"}, "C160404", "Qwiic / STEMMA QT (black GND, red 3V3, blue SDA, yellow SCL)"),
 P("J6", "easyeda2kicad:SM04B-SRSS-TB(LF)(SN)", "QWIIC", f"{NAME}:CONN-SMD_4P-P1.00_SM04B-SRSS-TB-LF-SN",
   {"1": "GND", "2": "+3V3", "3": "SDA", "4": "SCL", "5": "GND", "6": "GND"}, "C160404", ""),
 P("J7", "Connector_Generic:Conn_01x04", "OLED GND/3V3/SCL/SDA", "Connector_JST:JST_XH_B4B-XH-A_1x04_P2.50mm_Vertical",
   {"1": "GND", "2": "+3V3", "3": "SCL", "4": "SDA"}, "C144395", "JST-XH 2.5 mm for a lid-mounted I2C OLED (SSD1306/SH1106 0x3C); pin order matches the common 0.96\" modules"),
 P("U6", "Memory_EEPROM:AT24CS32-SSHM", "AT24CS32-SSHM", SOIC8,
   {"A0": "GND", "A1": "GND", "A2": "GND", "WP": "GND", "GND": "GND", "SDA": "SDA", "SCL": "SCL", "VCC": "+3V3"}, "C60583", "EEPROM + unique serial, 0x50"),
 C("C6", "100nF", {"1": "+3V3", "2": "GND"}, "C1591", "U6 decoupling"),
 P("U4", "Timer_RTC:DS3231MZ", "DS3231MZ (DNP)", SOIC8,
   {"32KHZ": "NC", "VCC": "+3V3", "~{INT}/SQW": "RTC_INT", "~{RST}": "NC", "GND": "GND", "VBAT": "VBAT_RTC", "SDA": "SDA", "SCL": "SCL"},
   "C107410", "RTC 0x68, footprint only in rev B (cost)", dnp=True),
 P("B1", "SamacSys_Parts:S8411-45R", "CR1220 holder (DNP)", "SamacSys_Parts:S8411-45R_1", {"+": "VBAT_RTC", "-": "GND"}, "C5199899", "RTC backup cell", dnp=True),
 C("C5", "100nF", {"1": "+3V3", "2": "GND"}, "C1591", "U4 decoupling", dnp=True),
 R("R5", "10kΩ", {"1": "+3V3", "2": "RTC_INT"}, "C98220", "RTC INT pull-up (open drain; ESP32-B lacked it)", dnp=True),
 P("Card1", "easyeda2kicad:TFPUSH", "microSD push-push", f"{NAME}:TF-SMD_TF-PUSH",
   {"1": "NC", "2": "SD_CS", "3": "MOSI", "4": "+3V3", "5": "SCK", "6": "GND", "7": "MISO", "8": "NC", "9": "SD_CD",
    "10": "GND", "11": "GND", "12": "GND", "13": "GND"}, "C393941", "microSD, card edge flush with the board edge / case wall. US alt: Same Sky MSD-4-A"),
 # ---- row 4: SD pull-ups, expansion, relay driver
 R("R9", "10kΩ", {"1": "+3V3", "2": "SD_CS"}, "C98220", "SD_CS pull-up"),
 R("R10", "10kΩ", {"1": "+3V3", "2": "SD_CD"}, "C98220", "Card-detect pull-up"),
 C("C8", "100nF", {"1": "+3V3", "2": "GND"}, "C1591", "microSD decoupling"),
 P("J8", "Connector_Generic:Conn_01x10", "EXP (DNP)", "Connector_PinHeader_2.54mm:PinHeader_1x10_P2.54mm_Vertical",
   {"1": "+3V3", "2": "GND", "3": "EXP_IO2", "4": "EXP_IO4", "5": "EXP_IO5", "6": "EXP_IO6", "7": "EXP_IO7", "8": "EXP_IO39", "9": "EXP_IO47", "10": "VIN"},
   "", "Spare GPIO header, not populated", dnp=True),
 P("TP1", "Connector:TestPoint", "TX", "TestPoint:TestPoint_Pad_1.5x1.5mm", {"1": "TX"}, "", "UART0 TX test pad"),
 P("TP2", "Connector:TestPoint", "RX", "TestPoint:TestPoint_Pad_1.5x1.5mm", {"1": "RX"}, "", "UART0 RX test pad"),
 P("TP3", "Connector:TestPoint", "GND", "TestPoint:TestPoint_Pad_1.5x1.5mm", {"1": "GND"}, "", ""),
 P("Q1", "Transistor_FET:AO3400A", "AO3400A", "Package_TO_SOT_SMD:SOT-23", {"G": "QG", "S": "GND", "D": "RLY_COIL"}, "C20917", "Relay driver NMOS"),
 R("R25", "100R", {"1": "RELAY_DRV", "2": "QG"}, "C22775", "Gate series"),
 R("R26", "10kΩ", {"1": "QG", "2": "GND"}, "C98220", "Gate pull-down: relay off during boot"),
 # ---- row 5: relay coil side, optocouplers
 P("D1", "Diode:SS14", "SS14", "Diode_SMD:D_SMA", {"K": "VIN", "A": "RLY_COIL"}, "C2480", "Coil flyback"),
 R("R27", "1kΩ", {"1": "VIN", "2": "LED_A"}, "C21190", "Relay LED series"),
 P("D2", LED, "PSC-1608U50GC-G4", LED_FP, {"A": "LED_A", "K": "RLY_COIL"}, "C22371298", "Relay ON indicator"),
 P("U8", f"{NAME}:LTV-817S-TA1", "LTV-817S", OPTO, {"1": "CF_LED", "2": "N_OUT", "4": "+3V3", "3": "CF"}, "C109227", "Opto CF island -> ESP32 (emitter follower)"),
 R("R20", "2.2kΩ", {"1": "CF", "2": "GND"}, "C4190", "Opto emitter pull-down"),
 P("U9", f"{NAME}:LTV-817S-TA1", "LTV-817S", OPTO, {"1": "CF1_LED", "2": "N_OUT", "4": "+3V3", "3": "CF1"}, "C109227", "Opto CF1 island -> ESP32"),
 R("R22", "2.2kΩ", {"1": "CF1", "2": "GND"}, "C4190", ""),
 P("U10", f"{NAME}:LTV-817S-TA1", "LTV-817S", OPTO, {"1": "SEL_LED", "2": "GND", "4": "SEL_HV", "3": "N_OUT"}, "C109227", "Opto SEL ESP32 -> island, common emitter (inverting)"),
 R("R23", "470R", {"1": "SEL", "2": "SEL_LED"}, "C23179", "SEL opto LED series"),
 P("ZC1", "Isolator:LTV-814", "LTV-814S", OPTO, {"1": "ZC_AC1", "2": "ZC_AC2", "3": "GND", "4": "ZCD"}, "C125118",
   "Zero-crossing detector: AC-input opto across L-N, output low while |V| > ~45 V, pulse high at each crossing (GPIO18)"),
 # ---- row 6: ZCD resistors, mains input, protection, PSU
 R("RZ1", "47kΩ", {"1": "L_FUSED", "2": "ZC_AC1"}, "C25833", "ZCD series (L leg), 1206 200 V", fp=R1206),
 R("RZ2", "47kΩ", {"1": "N_IN", "2": "ZC_AC2"}, "C25833", "ZCD series (N leg)", fp=R1206),
 R("RZ3", "10kΩ", {"1": "+3V3", "2": "ZCD"}, "C98220", "ZCD collector pull-up"),
 P("J3", f"{NAME}:DB910-7.62-3P-GN-P", "AC IN L/N/E", f"{NAME}:CONN-TH_3P-P7.62_DB910-7.62-3P-GN-P",
   {"1": "L_IN", "2": "N_IN", "3": "E"}, "C430616", "Screw terminal 3P 7.62 mm 30 A/300 V"),
 P("F1", "Device:Fuse", "1A T TR5", f"{NAME}:Fuse_TR5_8.5x8mm_P5.08mm", {"1": "L_IN", "2": "L_FUSED"}, "C142808",
   "Littelfuse 37211000001 TR5 time-lag 1 A 250 V (LCSC C142808 or DigiKey; THT); protects PSU + metering branch only",
   ds="https://www.littelfuse.com/products/fuses/radial-leaded-fuses/tr5-fuses/372"),
 P("RV1", "Device:Varistor", "10D201K", "Varistor:RV_Disc_D12mm_W5mm_P7.5mm", {"1": "L_FUSED", "2": "N_IN"}, "C5380832", "MOV 130 VAC 10 mm (FTR10D201K)"),
 P("PS1", "Converter_ACDC:IRM-10-5", "IRM-10-5", "ESP32-Relay-B:Converter_ACDC_MeanWell_IRM-10-xx_THT",
   {"AC/N": "N_IN", "AC/L": "L_FUSED", "-Vo": "GND", "+Vo": "PSU_5V"}, "C2857903",
   "Mean Well IRM-10-5 5 V/2 A encapsulated AC-DC, 4.2 kVAC isolation, Class II (LCSC C2857903 or DigiKey 1866-3032-ND)", ds="https://www.meanwell.com/Upload/PDF/IRM-10/IRM-10-SPEC.PDF"),
 P("K1", f"{NAME}:HF105F-1_005D-1HST", "HF105F-1/005D-1HST", f"{NAME}:RELAY-TH_HF105F-XXX-1HXXX-XXX",
   {"2": "L_IN", "5": "L_SW", "3": "VIN", "4": "RLY_COIL"}, "C2976768", "Hongfa 30 A/277 VAC 1 Form A, 5 V coil 27R, 1 HP@125 VAC"),
 R("JP1", "0R link", {"1": "L_IN", "2": "SNUB0"}, "C17888", "Snubber enable: 1206 0R link (200 V rated) or a solder bridge across the 1.8 mm gap; DNP. Removing it disables the snubber without touching RS1/RS2/CS1", fp=R1206, dnp=True),
 R("RS1", "47R 1W", {"1": "SNUB0", "2": "SNUB1"}, "C15261", "Snubber R (2x 47R 1W 2512 in series = 94R 2W), on the bottom side under K1. DNP unless motor load", fp=R2512, dnp=True),
 R("RS2", "47R 1W", {"1": "SNUB1", "2": "SNUB"}, "C15261", "", fp=R2512, dnp=True),
 C("CS1", "100nF 630V", {"1": "SNUB", "2": "L_SW"}, "C304034", "Snubber cap 0.1uF 630V 1812 MLCC (or X2-rated SMD film). DNP unless motor load (leaks ~4 mA when off)",
   fp="Capacitor_SMD:C_1812_4532Metric", dnp=True),
 P("J4", f"{NAME}:DB910-7.62-3P-GN-P", "AC OUT L/N/E", f"{NAME}:CONN-TH_3P-P7.62_DB910-7.62-3P-GN-P",
   {"3": "L_SW", "2": "N_OUT", "1": "E"}, "C430616", "Screw terminal 3P (pin 3 = L so L sits at the same edge position as J3)"),
 # ---- row 7: shunt, flags, holes, metering IC + front end
 R("RSH1", "1mR 3W", {"1": "N_IN", "2": "N_OUT"}, "C2903470", "Current shunt 2512 3 W in Neutral", fp=R2512),
 P("#FLG01", "power:PWR_FLAG", "PWR_FLAG", "", {"1": "L_FUSED"}, "", "ERC: mains L source"),
 P("#FLG02", "power:PWR_FLAG", "PWR_FLAG", "", {"1": "N_IN"}, "", "ERC: mains N source"),
 P("#FLG04", "power:PWR_FLAG", "PWR_FLAG", "", {"1": "GND"}, "", "ERC: GND is sourced through diodes / PSU"),
 P("#FLG05", "power:PWR_FLAG", "PWR_FLAG", "", {"1": "VBUS"}, "", "ERC: VBUS comes from the USB connector"),
 P("#FLG06", "power:PWR_FLAG", "PWR_FLAG", "", {"1": "VBAT_RTC"}, "", "ERC: coin cell"),
 P("H1", "Mechanical:MountingHole_Pad", "M3 GND", "MountingHole:MountingHole_3.2mm_M3_Pad_Via", {"1": "GND"}, "", "Mounting hole (LV corner, grounded)"),
 P("H2", "Mechanical:MountingHole_Pad", "M3 GND", "MountingHole:MountingHole_3.2mm_M3_Pad_Via", {"1": "GND"}, "", ""),
 P("H3", "Mechanical:MountingHole", "M3 NPTH", "MountingHole:MountingHole_3.2mm_M3", {}, "", "Mounting hole, no copper (mains strip)"),
 P("H4", "Mechanical:MountingHole", "M3 NPTH", "MountingHole:MountingHole_3.2mm_M3", {}, "", ""),
 P("U7", f"{NAME}:BL0937", "BL0937B", f"{NAME}:SOP-8_L4.9-W3.9-P1.27-LS6.0-BL",
   {"VDD": "HV_3V3", "IP": "IP_F", "IN": "IN_F", "VP": "VP_F", "GND": "N_OUT", "CF": "CF_HV", "CF1": "CF1_HV", "SEL": "SEL_HV"},
   "C2905202", "Belling BL0937B energy metering IC, Vref 1.1 V (BL0937 C94616 is end-of-life; same pinout and pulse formulas). Neutral-referenced island, GND = N_OUT"),
 R("R11", "1kΩ", {"1": "N_IN", "2": "IP_F"}, "C21190", "Shunt sense series"),
 # ---- row 8
 R("R12", "1kΩ", {"1": "N_OUT", "2": "IN_F"}, "C21190", "Shunt sense series"),
 C("C9", "33nF", {"1": "IP_F", "2": "N_OUT"}, "C21117", ""),
 C("C10", "33nF", {"1": "IN_F", "2": "N_OUT"}, "C21117", ""),
 R("R13", "470kΩ", {"1": "L_FUSED", "2": "VDIV1"}, "C17997", "Voltage divider 5x470k + 1k = 2351:1", fp=R1206),
 R("R14", "470kΩ", {"1": "VDIV1", "2": "VDIV2"}, "C17997", "", fp=R1206),
 R("R15", "470kΩ", {"1": "VDIV2", "2": "VDIV3"}, "C17997", "", fp=R1206),
 R("R16", "470kΩ", {"1": "VDIV3", "2": "VDIV4"}, "C17997", "", fp=R1206),
 R("R17", "470kΩ", {"1": "VDIV4", "2": "VP_F"}, "C17997", "", fp=R1206),
 R("R18", "1kΩ", {"1": "VP_F", "2": "N_OUT"}, "C21190", "Divider bottom leg"),
 C("C11", "33nF", {"1": "VP_F", "2": "N_OUT"}, "C21117", ""),
 # ---- row 9: island supply
 C("C12", "100nF", {"1": "HV_3V3", "2": "N_OUT"}, "C1591", ""),
 C("C13", "10uF", {"1": "HV_3V3", "2": "N_OUT"}, "C15850", "", fp=C0805),
 R("R19", "470R", {"1": "CF_HV", "2": "CF_LED"}, "C23179", "Opto LED series"),
 R("R21", "470R", {"1": "CF1_HV", "2": "CF1_LED"}, "C23179", ""),
 R("R24", "4.7kΩ", {"1": "SEL_HV", "2": "HV_3V3"}, "C23162", "SEL pull-up (BL0937 internal pull-down)"),
 R("RD1", "470R 1W", {"1": "L_FUSED", "2": "DRP1"}, "C24919", "Dropper inrush limiter 2512 1 W", fp=R2512),
 P("CD1", "Device:C", "470nF X2 275VAC", "Capacitor_THT:C_Rect_L18.0mm_W9.0mm_P15.00mm_FKS3_FKP3", {"1": "DRP1", "2": "DRP2"}, "C135702",
   "Dropper cap X2 0.47 uF (~21 mA rms at 120 V). DigiKey alt Kemet R46KN347000M1M"),
 R("RD2", "1MΩ", {"1": "DRP1", "2": "DRP2"}, "C17927", "Bleeder across the X2 cap", fp=R1206),
 P("D3", "Diode:1N4007", "1N4007 (M7)", "Diode_SMD:D_SMA", {"K": "HV_5V", "A": "DRP2"}, "C727081", "Dropper rectifier"),
 P("D4", "Diode:1N4007", "1N4007 (M7)", "Diode_SMD:D_SMA", {"K": "DRP2", "A": "N_OUT"}, "C727081", "Dropper return diode"),
 # ---- row 10
 P("ZD1", "Device:D_Zener", "5.6V 1W", "Diode_SMD:D_SMA", {"K": "HV_5V", "A": "N_OUT"}, "C20555", "onsemi 1SMA5919BT3G shunt regulator"),
 P("CD2", "Device:C_Polarized", "100uF 16V", "Capacitor_SMD:CP_Elec_6.3x5.4", {"1": "HV_5V", "2": "N_OUT"}, "C37308", ""),
 C("CD3", "100nF", {"1": "HV_5V", "2": "N_OUT"}, "C1591", ""),
 P("U12", f"{NAME}:HT7333-A", "HT7333-A", f"{NAME}:SOT-89-3_L4.5-W2.5-P1.50-LS4.2-BR", {"Vin": "HV_5V", "GND": "N_OUT", "Vout": "HV_3V3"}, "C21583", "3.3 V LDO for the metering island"),
]


# --------------------------------------------------------------------------- layout: functional blocks
# One flat sheet.  Each block is a boxed region with a title / note, its parts at explicit positions (x, y, rot) and
# an explicit wire list ("REF.pin" endpoints, optional waypoints, or bare (x, y) points for rails).  Pins that are
# not wired get today's stub + label / power symbol, so PARTS stays the only source of pin -> net truth: every wire
# is checked against it and every wired net must still carry a label (or power symbol) so KiCad never auto-names it.
STUB = 2.54
DIRS = {0: (-1, 0), 180: (1, 0), 90: (0, 1), 270: (0, -1)}      # pin angle -> outward direction on the sheet (y down)

def snap(v):
    return round(round(v / 1.27) * 1.27, 2)

def rot_xy(px, py, rot):
    c, s = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[rot]
    return px * c - py * s, px * s + py * c

power_ref = [1]
def power_symbol(lib_id, value, x, y, rot=0):
    """rot turns the symbol so its graphic points along the stub: GND 0=down 90=right 180=up 270=left; +3V3/VBUS 0=up"""
    ref = f"#PWR{power_ref[0]:03d}"; power_ref[0] += 1
    ox, oy = (0, 3.81) if value == "GND" else (0, -3.81)
    for _ in range(rot // 90):
        ox, oy = oy, -ox
    return f'''
	(symbol
		(lib_id "{lib_id}")
		(at {x} {y} {rot})
		(unit 1)
		(body_style 1)
		(exclude_from_sim no)
		(in_bom yes)
		(on_board yes)
		(in_pos_files yes)
		(dnp no)
		(uuid "{U()}")
		(property "Reference" "{ref}"
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Value" "{value}"
			(at {snap(x + ox)} {snap(y + oy)} 0)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Footprint" ""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Datasheet" ""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(property "Description" "Power symbol creates a global label with name \\"{value}\\""
			(at {x} {y} 0)
			(hide yes)
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size 1.27 1.27)
				)
			)
		)
		(pin "1"
			(uuid "{U()}")
		)
		(instances
			(project "{NAME}"
				(path "/{ROOT_UUID}"
					(reference "{ref}")
					(unit 1)
				)
			)
		)
	)'''

def prop(name, value, x, y, hide=False, rot=0, size=1.27, justify=""):
    j = f"\n\t\t\t\t(justify {justify})" if justify else ""
    return f'''
		(property "{name}" "{value}"
			(at {x} {y} {rot})
{"			(hide yes)" if hide else ""}
			(show_name no)
			(do_not_autoplace no)
			(effects
				(font
					(size {size} {size})
				){j}
			)
		)'''.replace("\n\n", "\n")

def wire(x1, y1, x2, y2):
    return f'''
	(wire
		(pts
			(xy {x1} {y1}) (xy {x2} {y2})
		)
		(stroke
			(width 0)
			(type default)
		)
		(uuid "{U()}")
	)'''

def wire_path(pts):
    out = []
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        if (x1, y1) == (x2, y2):
            continue
        if x1 != x2 and y1 != y2:
            sys.exit(f"wire segment not axis-aligned: {(x1, y1)} -> {(x2, y2)}")
        out.append(wire(x1, y1, x2, y2))
    return "".join(out)

def junction(x, y):
    return f'''
	(junction
		(at {x} {y})
		(diameter 0)
		(color 0 0 0 0)
		(uuid "{U()}")
	)'''

def rect(x0, y0, x1, y1, width=0.25, kind="default"):
    return f'''
	(rectangle
		(start {x0} {y0})
		(end {x1} {y1})
		(stroke
			(width {width})
			(type {kind})
		)
		(fill
			(type none)
		)
		(uuid "{U()}")
	)'''

def polyline(pts, width=0.5, kind="dash"):
    xy = " ".join(f"(xy {x} {y})" for x, y in pts)
    return f'''
	(polyline
		(pts
			{xy}
		)
		(stroke
			(width {width})
			(type {kind})
		)
		(uuid "{U()}")
	)'''

def label(text, x, y, rot, justify):
    return f'''
	(label "{text}"
		(at {x} {y} {rot})
		(effects
			(font
				(size 1.27 1.27)
			)
			(justify {justify})
		)
		(uuid "{U()}")
	)'''

def no_connect(x, y):
    return f'''
	(no_connect
		(at {x} {y})
		(uuid "{U()}")
	)'''

def text_note(s, x, y, size=1.5, bold=False, justify="left bottom"):
    s = s.replace('"', '\\"')
    b = "\n\t\t\t\t(bold yes)" if bold else ""
    return f'''
	(text "{s}"
		(exclude_from_sim no)
		(at {x} {y} 0)
		(effects
			(font
				(size {size} {size}){b}
			)
			(justify {justify})
		)
		(uuid "{U()}")
	)'''

def esc(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')

def instance(part, x, y, rot=0, wired=(), text=None):
    """Place one symbol.  Returns (sexpr, pins): pins maps pin number AND pin name -> (cx, cy, (dx, dy)) on the sheet.
    Pins whose number is in `wired` (or that share a location with one) get no stub/label: the block wires them.
    `text` = (rx, ry, vx, vy) offsets of the Reference / Value text from (x, y); default depends on the part's shape."""
    blk = lib_block(part["lib_id"])
    pins = lib_pins(blk)
    geo = {}                                    # number -> (cx, cy, dir)
    for num, name, px, py, ang, ln in pins:
        rx, ry = rot_xy(px, py, rot)
        geo[num] = (snap(x + rx), snap(y - ry), DIRS[(ang + rot) % 360], name)
    if text:
        rx_, ry_, vx_, vy_ = text
    elif geo and len(pins) <= 2:
        xs = {g[0] for g in geo.values()}; ys = {g[1] for g in geo.values()}
        if len(xs) == 1:                        # vertical two-pin part: texts to the right of the body
            rx_, ry_, vx_, vy_ = 2.54, -1.9, 2.54, 1.9
        else:                                   # horizontal: reference above, value below
            rx_, ry_, vx_, vy_ = -3.81, -3.3, -3.81, 3.3
    elif geo:
        wx = max(abs(g[0] - x) for g in geo.values()); hy = max(abs(g[1] - y) for g in geo.values())
        rx_, ry_, vx_, vy_ = -wx + 1.27, -hy - 2.54, -wx + 1.27, hy + 3.81
    else:
        rx_, ry_, vx_, vy_ = -5.08, -5.08, -5.08, 5.08
    out = []
    pin_uuids = "".join(f'\n\t\t(pin "{num}"\n\t\t\t(uuid "{U()}")\n\t\t)' for num, *_ in pins)
    trot = 90 if rot in (90, 270) else 0
    props = prop("Reference", part["ref"], snap(x + rx_), snap(y + ry_), rot=trot, justify="left") \
          + prop("Value", esc(part["value"]), snap(x + vx_), snap(y + vy_), rot=trot, justify="left") \
          + prop("Footprint", esc(part["fp"]), x, y, hide=True) \
          + prop("Datasheet", esc(part["ds"]), x, y, hide=True) \
          + prop("Description", esc(part["desc"]), x, y, hide=True)
    if part["lcsc"]:
        props += prop("LCSC", part["lcsc"], x, y, hide=True)
    out.append(f'''
	(symbol
		(lib_id "{part["lib_id"]}")
		(at {x} {y} {rot})
		(unit 1)
		(body_style 1)
		(exclude_from_sim no)
		(in_bom yes)
		(on_board yes)
		(in_pos_files yes)
		(dnp {"yes" if part["dnp"] else "no"})
		(fields_autoplaced yes)
		(uuid "{U()}"){props}{pin_uuids}
		(instances
			(project "{NAME}"
				(path "/{ROOT_UUID}"
					(reference "{part["ref"]}")
					(unit 1)
				)
			)
		)
	)''')
    bykey = {}
    for num, (cx, cy, d, name) in geo.items():
        bykey[num] = (cx, cy, d); bykey.setdefault(name, (cx, cy, d))
    wired_pts = {geo[n][:2] for n in wired if n in geo}
    seen = set()
    for key, net in part["pins"].items():
        if key not in bykey:
            sys.exit(f'{part["ref"]}: pin {key} not in {part["lib_id"]} pins {[(p[0], p[1]) for p in pins]}')
        cx, cy, (dx, dy) = bykey[key]
        if (cx, cy) in seen:        # several numbers at the same spot (stacked GND pins): one stub is enough
            continue
        seen.add((cx, cy))
        if net == "NC":
            out.append(no_connect(cx, cy)); continue
        if (cx, cy) in wired_pts:   # the block draws the wire; the net name comes from the block's names / another pin
            continue
        ex, ey = snap(cx + dx * STUB), snap(cy + dy * STUB)
        out.append(wire(cx, cy, ex, ey))
        if net in POWER:
            prot = ({(0, 1): 0, (1, 0): 90, (0, -1): 180, (-1, 0): 270} if net == "GND" else
                    {(0, -1): 0, (1, 0): 270, (0, 1): 180, (-1, 0): 90})[(dx, dy)]
            out.append(power_symbol(POWER[net], net, ex, ey, prot))
        else:
            rot_, just = {(-1, 0): (180, "right bottom"), (1, 0): (0, "left bottom"),
                          (0, -1): (90, "left bottom"), (0, 1): (270, "right bottom")}[(dx, dy)]
            out.append(label(net, ex, ey, rot_, just))
    # unlisted pins get a no-connect so ERC stays quiet (must be a deliberate choice: check the PARTS table)
    for num, name, px, py, ang, ln in pins:
        if num not in part["pins"] and name not in part["pins"] and geo[num][:2] not in seen:
            seen.add(geo[num][:2]); out.append(no_connect(*geo[num][:2]))
            print(f"note: {part['ref']} pin {num} ({name}) left unconnected")
    return "".join(out), bykey

PARTS_BY_REF = {p["ref"]: p for p in PARTS}
def pin_net(ref, key):
    p = PARTS_BY_REF[ref]
    if key in p["pins"]:
        return p["pins"][key]
    # the wire may name the pin by name while PARTS uses the number (or vice versa)
    for num, name, *_ in lib_pins(lib_block(p["lib_id"])):
        if key in (num, name):
            alt = name if key == num else num
            if alt in p["pins"]:
                return p["pins"][alt]
    sys.exit(f"{ref}.{key}: pin not in PARTS")

def render_block(blk):
    """Place the block's parts, draw its wires / junctions / net names, its box, title and note."""
    out = []; pinpos = {}
    key = blk["key"]
    # which pins are wired (by ref -> set of pin numbers)
    ends = []
    for w in blk.get("wires", []):
        for e in w[:2]:
            if isinstance(e, str):
                ends.append(e)
    wired = {}
    for e in ends:
        ref, pin = e.split(".", 1)
        wired.setdefault(ref, set()).add(pin)
    for ref, spec in blk["place"].items():
        if ref not in PARTS_BY_REF:
            sys.exit(f"{key}: unknown ref {ref}")
        x, y, rot = spec[:3]; opts = spec[3] if len(spec) > 3 else {}
        part = PARTS_BY_REF[ref]
        bk = {}
        for num, name, *_ in lib_pins(lib_block(part["lib_id"])):
            bk[num] = num; bk.setdefault(name, num)
        wnums = {bk[p] for p in wired.get(ref, ()) if p in bk}
        for p in wired.get(ref, ()):
            if p not in bk:
                sys.exit(f"{key}: {ref}.{p} is not a pin of {part['lib_id']}")
        txt, pins = instance(part, snap(x), snap(y), rot, wired=wnums, text=opts.get("text"))
        out.append(txt)
        for k, v in pins.items():
            pinpos[f"{ref}.{k}"] = v[:2]
    # wires
    segs = []                                   # ((x1,y1),(x2,y2))
    pin_pts = {}                                # (x,y) -> net (from PARTS) for wired pin ends
    for w in blk.get("wires", []):
        a, b = w[0], w[1]; way = list(w[2]) if len(w) > 2 else []
        pts = []
        for e in (a, b):
            if isinstance(e, str):
                if e not in pinpos:
                    sys.exit(f"{key}: wire endpoint {e} not placed in this block")
                pts.append(pinpos[e]); ref, pin = e.split(".", 1)
                net = pin_net(ref, pin)
                if pin_pts.get(pinpos[e], net) != net:
                    sys.exit(f"{key}: {e} ({net}) shares a point with net {pin_pts[pinpos[e]]}")
                pin_pts[pinpos[e]] = net
            else:
                pts.append((snap(e[0]), snap(e[1])))
        if isinstance(a, str) and isinstance(b, str):
            na, nb = pin_net(*a.split(".", 1)), pin_net(*b.split(".", 1))
            if na != nb:
                sys.exit(f"{key}: wire {a} ({na}) -> {b} ({nb}) joins different nets")
        path = [pts[0]] + [(snap(px), snap(py)) for px, py in way] + [pts[1]]
        out.append(wire_path(path))
        for p1, p2 in zip(path, path[1:]):
            if p1 != p2:
                segs.append((p1, p2))
    # connectivity: union-find over segment ends, T-junctions and pin points
    parent = {}
    def find(p):
        parent.setdefault(p, p)
        while parent[p] != p:
            parent[p] = parent[parent[p]]; p = parent[p]
        return p
    def union(a, b):
        parent[find(a)] = find(b)
    def on_seg(p, s):
        (x1, y1), (x2, y2) = s
        if x1 == x2:
            return p[0] == x1 and min(y1, y2) < p[1] < max(y1, y2)
        return p[1] == y1 and min(x1, x2) < p[0] < max(x1, x2)
    endcount = {}
    for s in segs:
        union(s[0], s[1])
        for p in s:
            endcount[p] = endcount.get(p, 0) + 1
    for p in pin_pts:
        endcount[p] = endcount.get(p, 0) + 1
    tjunc = set()
    for p in list(endcount):
        for s in segs:
            if on_seg(p, s):
                union(p, s[0]); tjunc.add(p)
    for p, n in endcount.items():
        if n >= 3 or p in tjunc:
            out.append(junction(*p))
    # nets of each connected component, from PARTS
    comp_net = {}
    for p, net in pin_pts.items():
        r = find(p)
        if comp_net.get(r, net) != net:
            sys.exit(f"{key}: wires join {comp_net[r]} and {net} at {p}")
        comp_net[r] = net
    # explicit net names / power symbols on wire points
    named = set()
    for net, spots in blk.get("names", {}).items():
        if isinstance(spots, tuple) and spots and not isinstance(spots[0], tuple):
            spots = [spots]
        for spot in spots:
            p = (snap(spot[0]), snap(spot[1]))
            on_wire = p in endcount
            for s in segs:                      # a name in the middle of a run belongs to that run
                if on_seg(p, s):
                    union(p, s[0]); on_wire = True
            if not on_wire:
                sys.exit(f"{key}: name {net} at {p} is not on a wire")
            r = find(p)
            if r in comp_net and comp_net[r] != net:
                sys.exit(f"{key}: name {net} at {p} sits on net {comp_net[r]}")
            if r not in comp_net:
                sys.exit(f"{key}: name {net} at {p}: no pin on that wire run")
            if net in POWER:
                out.append(power_symbol(POWER[net], net, p[0], p[1], spot[2] if len(spot) > 2 else 0))
                if p not in endcount:
                    out.append(junction(*p))
            else:
                ori = spot[2] if len(spot) > 2 else 0
                just = spot[3] if len(spot) > 3 else {0: "left bottom", 180: "right bottom", 90: "left bottom", 270: "right bottom"}[ori]
                out.append(label(net, p[0], p[1], ori, just))
            named.add(r)
    # every wired run must be named somewhere: by a names entry, or by an unwired pin of the same net in this block
    unwired_nets = set()
    for ref in blk["place"]:
        part = PARTS_BY_REF[ref]
        for k, net in part["pins"].items():
            if f"{ref}.{k}" in pinpos and pinpos[f"{ref}.{k}"] not in pin_pts:
                unwired_nets.add(net)
    for r, net in comp_net.items():
        if r not in named and net not in unwired_nets:
            sys.exit(f"{key}: wired net {net} has no label / power symbol (add it to names)")
    # box, title, note
    x0, y0, x1, y1 = blk["box"]
    out.append(rect(x0, y0, x1, y1))
    out.append(text_note(blk["title"], snap(x0 + 1.27), snap(y0 - 1.27), 2.0, bold=True))
    if blk.get("note"):
        import textwrap
        width = max(20, int((x1 - x0 - 2.54) / 1.05))        # ~1.05 mm per character at 1.27 mm text
        lines = textwrap.wrap(blk["note"], width)
        out.append(text_note("\\n".join(lines), snap(x0 + 1.27), snap(y0 + 1.27), 1.27, justify="left top"))
    return "".join(out)

BLOCKS = []
exec(open(f"{HERE}/sch_layout.py", encoding="utf-8").read())      # defines BLOCKS, BARRIER_Y, PAPER, SHEET_NOTES

for _lid in POWER.values():      # power symbols are instantiated by power_symbol(), not via PARTS: embed their lib symbols
    lib_block(_lid)
new_text = []
placed = {}
for blk in BLOCKS:
    for ref in blk["place"]:
        if ref in placed:
            sys.exit(f"{ref} placed twice ({placed[ref]} and {blk['key']})")
        placed[ref] = blk["key"]
    new_text.append(render_block(blk))
unplaced = [p for p in PARTS if p["ref"] not in placed]
if unplaced:
    if "--allow-unplaced" not in sys.argv:
        sys.exit(f"{len(unplaced)} parts not in any block: {[p['ref'] for p in unplaced]} (run with --allow-unplaced while migrating)")
    gy = snap(max(b["box"][3] for b in BLOCKS) + 30) if BLOCKS else 45.72
    new_text.append(text_note(f"UNPLACED ({len(unplaced)} parts not yet in a block)", 50.8 - 15.24, gy - 14.0, 2.0, bold=True))
    for i, part in enumerate(unplaced):
        r, c = divmod(i, 10)
        new_text.append(instance(part, snap(50.8 + c * 50.8), snap(gy + r * 50.8), 0)[0])   # loose pitch: no stub may touch a neighbour
    print(f"UNPLACED: {[p['ref'] for p in unplaced]}")
new_text.append(polyline([(10.16, BARRIER_Y), (PAPER_W - 10.16, BARRIER_Y)], 0.5, "dash"))
new_text.append(text_note("ISOLATION BARRIER: everything below is mains-referenced (6.4 mm clearance and creepage on the board, 1.6 mm slot).  Signals cross it only through U8 / U9 / U10 / ZC1 and the relay K1.",
                          12.7, snap(BARRIER_Y - 1.27), 1.6, bold=True))
for s, x, y, size in SHEET_NOTES:
    new_text.append(text_note(s, x, y, size))


# --------------------------------------------------------------------------- assemble
lib_symbols_out = "\n\t(lib_symbols" + "".join("\n" + embedded[k] for k in sorted(embedded)) + "\n\t)"
header = f'''(kicad_sch
	(version 20260306)
	(generator "eeschema")
	(generator_version "10.0")
	(uuid "{ROOT_UUID}")
	(paper "{PAPER}")
	(title_block
		(title "{NAME}")
		(date "2026-11-21")
		(rev "B")
		(company "OHARARP LLC")
	)'''
body = [header, lib_symbols_out] + new_text
body.append('''
	(sheet_instances
		(path "/"
			(page "1")
		)
	)
	(embedded_fonts no)
)
''')
sch_path = f"{PROJ}/{NAME}.kicad_sch"
open(sch_path, "w", encoding="utf-8").write("".join(body))
print("wrote", sch_path, len("".join(body)), "bytes;", len(PARTS), "parts")

# --------------------------------------------------------------------------- .kicad_pro
pro = json.load(open(REV_A_PRO, encoding="utf-8"))
pro["meta"]["filename"] = f"{NAME}.kicad_pro"
pro["schematic"]["top_level_sheets"] = [{"filename": f"{NAME}.kicad_sch", "name": NAME, "uuid": ROOT_UUID}]
pro["sheets"] = [[ROOT_UUID, NAME]]
pro["boards"] = []
ds = pro["board"]["design_settings"]
ds["drc_exclusions"] = []
ds["rules"].update({"min_clearance": 0.15, "min_track_width": 0.15, "min_copper_edge_clearance": 0.3,
                    "min_via_diameter": 0.45, "min_via_annular_width": 0.13, "min_through_hole_diameter": 0.3,
                    "min_hole_clearance": 0.35, "min_hole_to_hole": 0.5, "min_through_hole_diameter": 0.2, "solder_mask_min_width": 0.1})
ds["rule_severities"].update({"lib_footprint_mismatch": "ignore", "annular_width": "warning", "courtyards_overlap": "error",
                              "missing_courtyard": "ignore", "footprint_symbol_field_mismatch": "ignore", "silk_over_copper": "ignore",
                              "silk_edge_clearance": "ignore", "silk_overlap": "warning"})
ns = pro["net_settings"]
default = [c for c in ns["classes"] if c["name"] == "Default"][0]
default.update({"clearance": 0.2, "track_width": 0.2, "via_diameter": 0.6, "via_drill": 0.3})
def klass(name, clearance, track, via_d, via_drill, color):
    c = dict(default); c.update({"name": name, "clearance": clearance, "track_width": track,
                                 "via_diameter": via_d, "via_drill": via_drill, "priority": 0,
                                 "pcb_color": color, "schematic_color": color})
    return c
ns["classes"] = [default,
                 klass("MAINS", 1.5, 3.0, 1.6, 0.8, "rgba(255, 64, 64, 0.800)"),
                 klass("ISLAND", 0.2, 0.3, 0.8, 0.4, "rgba(255, 160, 0, 0.800)"),
                 klass("PWR", 0.2, 0.5, 0.8, 0.4, "rgba(0, 160, 255, 0.800)"),
                 klass("USB", 0.2, 0.25, 0.6, 0.3, "rgba(0, 200, 120, 0.800)"),
                 klass("DIV", 0.6, 0.3, 0.8, 0.4, "rgba(255, 120, 200, 0.800)")]
ns["netclass_patterns"] = [
    *[{"netclass": "MAINS", "pattern": p} for p in ["/L_IN", "/L_FUSED", "/L_SW", "/E", "/SNUB*", "/DRP*"]],
    *[{"netclass": "ISLAND", "pattern": p} for p in ["/N_IN", "/N_OUT", "/HV_*", "/IP_F", "/IN_F", "/VP_F", "/CF_HV", "/CF1_HV", "/SEL_HV", "/CF_LED", "/CF1_LED"]],
    *[{"netclass": "PWR", "pattern": p} for p in ["VBUS", "/VIN", "/PSU_5V", "+3V3", "/RLY_COIL"]],
    *[{"netclass": "USB", "pattern": p} for p in ["/USB_D*"]],
    *[{"netclass": "DIV", "pattern": p} for p in ["/VDIV*", "/ZC_AC*"]],
]
ns.setdefault("netclass_assignments", {})
pro.setdefault("text_variables", {})["BOARD_REV"] = "B"
pro["text_variables"]["BOARD_NAME"] = NAME
pro_path = f"{PROJ}/{NAME}.kicad_pro"
json.dump(pro, open(pro_path, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
print("wrote", pro_path)

# --------------------------------------------------------------------------- .kicad_dru
open(f"{PROJ}/{NAME}.kicad_dru", "w").write('''(version 1)
# Mains (L/N and the mains-referenced metering island) vs the SELV side: reinforced-insulation spacing for 120 VAC.
(rule HV_to_LV_clearance
	(condition "(A.NetClass == 'MAINS' || A.NetClass == 'ISLAND' || A.NetClass == 'DIV') && (B.NetClass == 'Default' || B.NetClass == 'PWR' || B.NetClass == 'USB')")
	(constraint clearance (min 6.4mm)))
(rule HV_to_LV_creepage
	(condition "(A.NetClass == 'MAINS' || A.NetClass == 'ISLAND' || A.NetClass == 'DIV') && (B.NetClass == 'Default' || B.NetClass == 'PWR' || B.NetClass == 'USB')")
	(constraint creepage (min 6.4mm)))
# Mains L conductors vs the neutral-referenced island: functional spacing (170 V peak) only
(rule MAINS_to_ISLAND
	(condition "A.NetClass == 'MAINS' && B.NetClass == 'ISLAND'")
	(constraint clearance (min 1.5mm)))
(rule MAINS_edge
	(condition "A.NetClass == 'MAINS' || A.NetClass == 'ISLAND' || A.NetClass == 'DIV'")
	(constraint edge_clearance (min 2.0mm)))
(rule MAINS_min_track
	(condition "A.Type == 'Track' && (A.NetName == '/L_IN' || A.NetName == '/L_SW' || A.NetName == '/E')")
	(constraint track_width (min 1.0mm)))
# Hand-soldered through-hole pads next to signal tracks (solder bridges): J7 (OLED port) pins and the four USB-C shield pegs
# of J1 keep tracks and vias of other nets >= 0.4 mm away; board-wide the DRC hole clearance is 0.35 mm (JLC recommendation).
# J8 (DNP) stays at the class clearance.
(rule J7_pad_to_track
	(condition "A.memberOfFootprint('J7') && (B.Type == 'Track' || B.Type == 'Via') && A.NetName != B.NetName")
	(constraint clearance (min 0.4mm)))
(rule J1_peg_to_track
	(condition "A.memberOfFootprint('J1') && A.Pad_Type == 'Through-hole' && (B.Type == 'Track' || B.Type == 'Via') && A.NetName != B.NetName")
	(constraint clearance (min 0.4mm)))
# mains-corner mounting holes H3/H4 take metal lid screws that are touchable from outside: no copper within 3 mm of the
# hole on any layer except protective earth (the mains planes used to run 0.33 mm from the hole wall)
(rule mount_hole_mains_keepout
	(condition "(A.memberOfFootprint('H3') || A.memberOfFootprint('H4')) && B.NetName != '/E'")
	(constraint hole_clearance (min 3.0mm)))
# the 5 x 470k divider: ~34 V between neighbours, so a relaxed clearance within the chain (still 6.4 mm to LV, 1.5 mm to the island)
(rule DIV_to_ISLAND
	(condition "A.NetClass == 'DIV' && B.NetClass == 'ISLAND'")
	(constraint clearance (min 1.5mm)))
''')

# --------------------------------------------------------------------------- lib tables
open(f"{PROJ}/sym-lib-table", "w").write(f'''(sym_lib_table
  (version 7)
  (lib (name "{NAME}")(type "KiCad")(uri "${{KIPRJMOD}}/libs/{NAME}.kicad_sym")(options "")(descr "LCSC imports: relay, terminal blocks, BL0937, optos, LDO, USB-C, RGB LED, side switch"))
)
''')
open(f"{PROJ}/fp-lib-table", "w").write(f'''(fp_lib_table
  (version 7)
  (lib (name "{NAME}")(type "KiCad")(uri "${{KIPRJMOD}}/libs/{NAME}.pretty")(options "")(descr ""))
  (lib (name "easyeda2kicad")(type "KiCad")(uri "${{KIPRJMOD}}/libs/{NAME}.pretty")(options "")(descr "alias so easyeda2kicad:* footprint ids resolve"))
)
''')

# --------------------------------------------------------------------------- validate
if "--no-check" not in sys.argv:
    os.makedirs(f"{PROJ}/out", exist_ok=True)
    sys.path.insert(0, HERE)
    from netcheck import read_netlist
    net_path = f"{PROJ}/out/{NAME}.net"
    ref_path = sys.argv[sys.argv.index("--net-ref") + 1] if "--net-ref" in sys.argv else net_path
    ref_nets = read_netlist(ref_path)[0] if os.path.exists(ref_path) else None
    r = subprocess.run([KICAD_CLI, "sch", "export", "netlist", "--format", "kicadsexpr", "-o", net_path, sch_path],
                       capture_output=True, text=True)
    print("netlist:", r.returncode, (r.stdout + r.stderr).strip()[-400:])
    if ref_nets is not None:                       # regression: every (ref, pin) must sit on the same-named net as before
        def pinmap(nets):
            return {(ref, pin): name for name, nodes in nets.items() for ref, pin in nodes}
        before, after = pinmap(ref_nets), pinmap(read_netlist(net_path)[0])
        diff = [(k, before.get(k), after.get(k)) for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]
        if diff:
            for k, b_, a_ in diff[:40]:
                print(f"NET CHANGE {k[0]}.{k[1]}: {b_} -> {a_}")
            sys.exit(f"netlist differs from {os.path.basename(ref_path)} in {len(diff)} pins: not acceptable, fix the layout")
        print(f"netlist: identical to {os.path.basename(ref_path)} ({len(after)} pins, {len(ref_nets)} nets)")
    r = subprocess.run([KICAD_CLI, "sch", "erc", "--severity-all", "--format", "json", "-o", f"{PROJ}/out/erc.json", sch_path],
                       capture_output=True, text=True)
    erc = json.load(open(f"{PROJ}/out/erc.json")); viol = [v for sh in erc["sheets"] for v in sh["violations"]]
    nerr = sum(1 for v in viol if v["severity"] == "error")
    print(f"erc: {nerr} errors, {len(viol) - nerr} warnings")
    if nerr:
        for v in viol:
            if v["severity"] == "error":
                print("  ERC", v["type"], v["description"][:100], [i.get("description", "")[:40] for i in v["items"]])
        sys.exit("ERC errors")
    for f in os.listdir(PROJ):
        if f.endswith(".lck"):
            os.remove(f"{PROJ}/{f}")
