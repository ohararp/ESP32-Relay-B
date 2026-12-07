#!/usr/bin/env python3
"""Build ESP32-Relay-B.kicad_pcb from the kicad-cli netlist with KiCad's bundled python (pcbnew 10).

Run:  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 tools/build_pcb.py
Idempotent: regenerates the board from scratch every time.  Coordinates in mm, origin top-left, y down.

Floor plan (142 x 86 mm):
  y 0..33     LV area: WROOM (antenna over the top edge), USB-C / microSD / five side buttons (A B C, RST, BOOT) flush with the top edge,
              Qwiic + OLED ports, EEPROM, LDO.  LV copper stays y <= 33 (plus the PSU DC-pin bay).
  y 36        isolation slot (gaps where the PSU DC pins, the relay and the optocouplers cross)
  y 39.5..84  mains strip.  Row of THT parts y 39.5-60 (J3, fuse, MOV, PSU AC end, relay contacts, X2 cap),
              B.Cu bus lanes: N_IN y 63-69, L_IN y 70.5-76.5, E y 81.5-83.5; F.Cu: L_FUSED run y 80,
              island (F.Cu, x 105-126) under the optocouplers, dropper (F.Cu, x 84-104) under the relay,
              snubber (DNP) on B.Cu under the relay.
"""
import os, sys, json, subprocess
import pcbnew
import math
from pcbnew import VECTOR2I_MM as MM, FromMM

HERE = os.path.dirname(os.path.abspath(__file__)); PROJ = os.path.dirname(HERE); NAME = "ESP32-Relay-B"
sys.path.insert(0, HERE)
from netcheck import read_netlist

KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
STOCK = "/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints/"
LIBS = {"SamacSys_Parts": "/Users/ohararp/My Drive/OHARARP/KiCad/MyLibrary/SamacSys/SamacSys_Parts.pretty",
        NAME: f"{PROJ}/libs/{NAME}.pretty", "easyeda2kicad": f"{PROJ}/libs/{NAME}.pretty"}

W, H = 146.0, 86.0
YB = 36.0                 # slot centre line
SLOT_W = 1.6
R_CORNER = 3.0
LV_MAX, HV_MIN = 33.0, 39.5
# PSU DC-pin bay (LV copper allowed inside the mains strip, kept >= 6.4 mm from mains copper)
BAY = (66.0, 71.2, LV_MAX, 56.4)

# ----------------------------------------------------------------------------- placement (x, y, rot)
POS = {
 # --- LV: top edge, left to right ---------------------------------------------------------------
 "H1": (4.0, 4.0, 0), "H2": (142.0, 4.0, 0), "H3": (4.0, 82.0, 0), "H4": (142.0, 82.0, 0),
 "J5": (11.8, 4.5, 180), "J6": (19.3, 4.5, 180),                      # Qwiic, openings toward the top edge
 "J7": (26.0, 5.5, 0),                                                 # JST-XH OLED, pins x 26..33.5
 "PWRLED1": (30.0, 13.0, 0), "R4": (30.0, 16.5, 0),
 "C1": (37.3, 6.3, 90), "C2": (37.3, 10.3, 90), "R3": (37.3, 14.3, 90), "C4": (37.3, 18.3, 90),
 "U1": (49.0, 8.0, 0),                                                 # WROOM, antenna overhangs the top edge by 4.8 mm
 "J1": (66.0, 4.2, 180),                                               # USB-C, opening at the top edge (1 mm overhang)
 "U3": (66.0, 11.0, 0), "R1": (75.8, 6.3, 180), "R2": (78.9, 6.3, 0),               # CC pull-downs side by side under button A: GND | CC1 CC2 | GND
 "BA1": (76.5, 2.4, 0), "BB1": (86.0, 2.4, 0), "BC1": (95.5, 2.4, 0),  # side-actuated buttons, tips 1 mm past the edge
 "SLED1": (89.5, 6.9, 0), "R8": (93.97, 6.9, 180),                 # status LED + series R in the open band under buttons B/C (anode faces R8;
                                                                     #  R8 pin 1 sits over the STATUS_LED via at x = 94.79; y keeps the LED's GND via off the EN track)
 "NP1": (100.4, 11.0, 0), "C19": (100.4, 15.0, 90), "R9": (100.4, 19.0, 90),
 "Card1": (110.0, 9.82, 180),                                          # microSD, card opening flush with the top edge
 "U4": (109.0, 22.5, 0), "C5": (114.0, 22.5, 90), "R5": (116.5, 22.5, 90),
 "R10": (108.0, 26.8, 90), "C8": (110.5, 26.8, 90),
 "R23": (118.0, 26.8, 90), "R22": (120.5, 26.8, 90), "R20": (123.0, 26.8, 90), "RZ3": (125.5, 29.5, 0),
 "SW1": (123.0, 2.4, 0), "SW2": (132.0, 2.4, 0),                       # RESET / BOOT: side-actuated at the edge, right of the microSD, above the coin cell
 "B1": (131.5, 15.0, 90),                                               # CR1220 holder
 "U6": (136.0, 29.0, 0), "C6": (141.0, 32.0, 90), "R6": (144.0, 26.0, 90), "R7": (144.0, 29.5, 90),
 "J8": (51.0, 30.68, 270),                                              # EXP header (DNP), pins x 51..28.1
 "TP1": (75.0, 29.8, 0), "TP2": (75.0, 32.3, 0), "TP3": (115.0, 18.5, 0),
 "D5": (40.0, 25.3, 0), "D6": (47.0, 25.3, 0),                        # ORing diodes
 "U2": (60.0, 26.0, 0), "C16": (54.5, 24.5, 90), "C17": (52.0, 24.05, 90), "C18": (52.0, 27.32, 90),
 "C14": (71.0, 25.0, 0), "C15": (71.0, 20.5, 0),
 "Q1": (66.5, 30.8, 0), "R25": (70.0, 31.0, 0), "R26": (57.0, 31.0, 0),
 "D1": (33.0, 25.0, 0), "R27": (29.5, 20.5, 0), "D2": (33.5, 20.5, 0),
 # --- straddling the slot ---------------------------------------------------------------------
 "K1": (90.0, 36.0, 180),      # coil pads (84.9/95.1, 28.4) LV; contacts pin2 (81.1,43.6) L_IN, pin5 (98.9,41.1) L_SW
 "U10": (107.0, 36.0, 180), "U9": (113.0, 36.0, 0), "U8": (119.0, 36.0, 0), "ZC1": (130.0, 36.0, 0),
 # --- mains strip -----------------------------------------------------------------------------
 "J3": (8.0, 60.0, 270),       # AC IN: L (8,52.4) N (8,60) E (8,67.6); wire entry at the left edge
 "J4": (138.0, 60.0, 90),      # AC OUT: L (138,52.4) N (138,60) E (138,67.6)
 "F1": (19.5, 43.5, 270),      # TR5 fuse: pad1 (19.5,40.96) L_IN, pad2 (19.5,46.04) L_FUSED
 "RV1": (20.5, 52.0, 270),     # MOV: pad1 (19.5,54) L_FUSED, pad2 (17.3,61.5) N_IN
 "PS1": (31.0, 44.0, 0),       # IRM-10-5: AC/N (31,44) AC/L (31,54.75) | +Vo (69.5,46.75) -Vo (69.5,54.75)
 "RS1": (89.0, 45.0, 0), "RS2": (96.5, 49.5, 0), "CS1": (104.0, 51.5, 90),   # snubber, B.Cu under the relay (DNP), strung along the L_IN | L_SW split so it does not choke the live column
 "JP1": (82.6, 50.0, 0),       # snubber enable link (1206 0R / solder bridge, DNP), B.Cu, in the L_IN feed of the snubber
 "CD1": (86.5, 59.0, 0),       # X2 cap: pad1 (86.5,59) DRP1, pad2 (101.5,59) DRP2
 "RD1": (88.5, 66.0, 0), "RD2": (94.8, 66.0, 0), "D3": (102.7, 68.5, 90), "D4": (99.0, 67.5, 270),   # anodes of D4/ZD1 face the open pour; D3 next to U12
 "ZD1": (89.5, 71.5, 180), "CD2": (119.5, 74.2, 0), "CD3": (106.5, 70.5, 0), "U12": (109.0, 67.0, 0),
 "R24": (108.85, 51.5, 180), "C12": (108.0, 54.0, 270), "C13": (108.0, 58.0, 270),   # R24 (SEL pull-up) tucked between U7 and C12 so it does not fence U10.3 off the island pour
 "U7": (113.0, 52.0, 0),       # top row 8..5 = SEL CF1 CF GND (toward the optos), bottom row 1..4 = VDD IP IN VP
 "R21": (112.0, 45.0, 90), "R19": (117.0, 45.0, 90),
 "C9": (112.0, 60.5, 180), "C10": (124.0, 52.0, 0), "R11": (116.0, 60.5, 180), "R12": (127.5, 57.0, 90),
 "RSH1": (122.0, 57.0, 0),     # shunt: pad1 (119.04,57) N_IN, pad2 (124.96,57) N_OUT
 "R18": (112.0, 69.6, 180), "C11": (116.0, 69.6, 180),
 "R13": (103.0, 79.0, 0), "R14": (108.0, 79.0, 0), "R15": (113.0, 79.0, 0), "R16": (118.0, 79.0, 0), "R17": (123.0, 79.0, 0),   # L_FUSED at the left end, VP_F at the right end
 "RZ1": (128.5, 45.0, 90), "RZ2": (132.0, 45.0, 90),
}

# ----------------------------------------------------------------------------- board + footprints
board = pcbnew.BOARD()
LAYERS = 6     # In1 GND, In2 +3V3 (LV area); In3 Line, In4 Neutral (mains strip); F/B signals
board.SetCopperLayerCount(LAYERS)
ds = board.GetDesignSettings()
ds.SetAuxOrigin(MM(0, H)); ds.SetGridOrigin(MM(0, H))

nets, comps = read_netlist(f"{PROJ}/out/{NAME}.net")
netinfo = {}
def net(name):
    if name not in netinfo:
        n = pcbnew.NETINFO_ITEM(board, name); board.Add(n); netinfo[name] = n
    return netinfo[name]
pin_net = {(ref, pin): nname for nname, nodes in nets.items() for ref, pin in nodes}
BOTTOM = {"RS1", "RS2", "CS1", "JP1"}

fps = {}
for ref, c in comps.items():
    if not c["fp"]:
        continue
    nick, name = c["fp"].split(":", 1)
    fp = pcbnew.FootprintLoad(LIBS.get(nick, STOCK + nick + ".pretty"), name)
    if fp is None:
        sys.exit(f"footprint not found: {ref} {c['fp']}")
    fp.SetFPID(pcbnew.LIB_ID(nick, name))
    fp.SetReference(ref); fp.SetValue(c["value"])
    fp.SetPath(pcbnew.KIID_PATH("/" + c["tstamp"])); fp.SetSheetfile(f"{NAME}.kicad_sch"); fp.SetSheetname("/")
    if c["dnp"]:
        fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_DNP)
    if ref == "B1":            # the CR1220 cell in the holder (tools/make_3d_models.py); the holder's own model comes with the library footprint
        m3_ = pcbnew.FP_3DMODEL(); m3_.m_Filename = "${KIPRJMOD}/libs/" + NAME + ".3dshapes/CR1220.wrl"; fp.Models().push_back(m3_)
    if c.get("nobom"):
        fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_EXCLUDE_FROM_BOM)
    else:
        fp.SetAttributes(fp.GetAttributes() & ~pcbnew.FP_EXCLUDE_FROM_BOM)
    for fname, fval in c["fields"].items():
        if fname not in ("Reference", "Value", "Footprint") and fval:
            try:
                fp.SetField(fname, fval)
            except Exception:
                pass
    for f in fp.GetFields():
        if not f.IsReference():
            f.SetVisible(False)
            if f.IsValue():
                f.SetLayer(pcbnew.F_Fab); f.SetVisible(True)
    if ref not in POS:
        print("WARNING: no position for", ref); POS[ref] = (W / 2, H / 2, 0)
    x, y, rot = POS[ref]
    board.Add(fp)
    if ref in BOTTOM:
        fp.Flip(MM(x, y), False)
    fp.SetPosition(MM(x, y)); fp.SetOrientationDegrees(rot)
    for pad in fp.Pads():
        nn = pin_net.get((ref, pad.GetNumber()))
        if nn:
            pad.SetNet(net(nn))
    fps[ref] = fp
    if ref == "Card1":                      # LCSC footprint: 1.2 mm locating pegs drawn as plated pads with no ring -> plain holes
        for pad_ in fp.Pads():
            if not pad_.GetNumber() and pad_.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
                pad_.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
    if ref == "U1":                         # WROOM thermal pad: 12 x 0.2 mm holes -> 0.3 mm like every other via (0.6 mm pad keeps a 0.15 ring)
        for pad_ in fp.Pads():
            if pad_.GetNumber() == "41" and pad_.GetDrillSize().x == FromMM(0.2):
                pad_.SetDrillSize(pcbnew.VECTOR2I(FromMM(0.3), FromMM(0.3)))

def P(ref, num):
    for p in fps[ref].Pads():
        if p.GetNumber() == str(num):
            return round(p.GetPosition().x / 1e6, 3), round(p.GetPosition().y / 1e6, 3)
    raise KeyError((ref, num))

def shape(layer, width=0.1):
    s = pcbnew.PCB_SHAPE(board); s.SetLayer(layer); s.SetWidth(FromMM(width)); return s
def line(x1, y1, x2, y2, layer=pcbnew.Edge_Cuts, width=0.1):
    s = shape(layer, width); s.SetShape(pcbnew.SHAPE_T_SEGMENT); s.SetStart(MM(x1, y1)); s.SetEnd(MM(x2, y2)); board.Add(s)
def arc(sx, sy, mx, my, ex, ey, layer=pcbnew.Edge_Cuts, width=0.1):
    s = shape(layer, width); s.SetShape(pcbnew.SHAPE_T_ARC); s.SetArcGeometry(MM(sx, sy), MM(mx, my), MM(ex, ey)); board.Add(s)
def text(t, x, y, layer=pcbnew.F_SilkS, size=1.2, rot=0, bold=False):
    tx = pcbnew.PCB_TEXT(board); tx.SetText(t); tx.SetLayer(layer); tx.SetPosition(MM(x, y))
    tx.SetTextSize(pcbnew.VECTOR2I(FromMM(size), FromMM(size))); tx.SetTextThickness(FromMM(size * 0.15))
    tx.SetTextAngleDegrees(rot); tx.SetBold(bold)
    if layer in (pcbnew.B_SilkS, pcbnew.B_Cu, pcbnew.B_Mask):
        tx.SetMirrored(True)
    board.Add(tx); return tx
def mitre(pts, width):
    """Replace 90-degree corners of an orthogonal polyline by 45-degree chamfers (hand routes look like the router's)."""
    pts = [tuple(p) for p in pts]
    if len(pts) < 3:
        return pts
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        (ax, ay), (bx, by), (cx, cy) = out[-1], pts[i], pts[i + 1]
        d1, d2 = (bx - ax, by - ay), (cx - bx, cy - by)
        orth = (abs(d1[0]) < 1e-6 or abs(d1[1]) < 1e-6) and (abs(d2[0]) < 1e-6 or abs(d2[1]) < 1e-6) and abs(d1[0] * d2[0] + d1[1] * d2[1]) < 1e-6
        l1, l2 = math.hypot(*d1), math.hypot(*d2)
        c = min(max(2.0 * width, 0.6), l1 * 0.5, l2 * 0.5)
        if not orth or c < 0.2:
            out.append((bx, by)); continue
        u1, u2 = (d1[0] / l1, d1[1] / l1), (d2[0] / l2, d2[1] / l2)
        out.append((bx - u1[0] * c, by - u1[1] * c)); out.append((bx + u2[0] * c, by + u2[1] * c))
    out.append(pts[-1])
    return out
def dogleg(pts, first=False):
    """Any segment off the 45-degree grid becomes straight + 45-degree diagonal (diagonal first if `first`)."""
    out = [tuple(pts[0])]
    for (ax, ay), (bx, by) in zip(pts, pts[1:]):
        dx, dy = bx - ax, by - ay; dd = min(abs(dx), abs(dy)); sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
        if dd > 0.02 and abs(abs(dx) - abs(dy)) > 0.02:
            out.append((ax + sx * dd, ay + sy * dd) if first else (bx - sx * dd, by - sy * dd))
        out.append((bx, by))
    return out
def track(netname, layer, width, pts, mitred=True, diag_first=False):
    n = net(netname); pts = mitre(pts, width) if mitred else [tuple(p) for p in pts]; pts = dogleg(pts, diag_first)
    for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
        t = pcbnew.PCB_TRACK(board); t.SetStart(MM(x1, y1)); t.SetEnd(MM(x2, y2)); t.SetWidth(FromMM(width)); t.SetLayer(layer); t.SetNet(n); board.Add(t)
def via(netname, x, y, d=0.8, drill=0.4):
    v = pcbnew.PCB_VIA(board); v.SetPosition(MM(x, y)); v.SetWidth(FromMM(d)); v.SetDrill(FromMM(drill)); v.SetNet(net(netname))
    v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); board.Add(v)
def via_row(netname, x1, y1, x2, y2, n, d=1.2, drill=0.6):
    for i in range(n):
        f = i / max(n - 1, 1); via(netname, x1 + (x2 - x1) * f, y1 + (y2 - y1) * f, d, drill)
def zone(netname, layer, pts, name, priority=0, clearance=0.3, minw=0.25):
    z = pcbnew.ZONE(board); z.SetLayer(layer); z.SetNet(net(netname)); ol = z.Outline(); ol.NewOutline()
    for x, y in pts: ol.Append(MM(x, y))
    z.SetMinThickness(FromMM(minw)); z.SetLocalClearance(FromMM(clearance)); z.SetZoneName(name); z.SetAssignedPriority(priority)
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL); z.SetThermalReliefGap(FromMM(0.4)); z.SetThermalReliefSpokeWidth(FromMM(0.6))
    board.Add(z); return z

# ----------------------------------------------------------------------------- outline + slot
r = R_CORNER; k = r * (1 - 0.70710678)
line(r, 0, W - r, 0); line(W, r, W, H - r); line(W - r, H, r, H); line(0, H - r, 0, r)
arc(W - r, 0, W - k, k, W, r); arc(W, H - r, W - k, H - k, W - r, H); arc(r, H, k, H - k, 0, H - r); arc(0, r, k, k, r, 0)
hw = SLOT_W / 2
SLOTS = [(10, 64), (75, 87), (93, 134)]      # gaps: PSU DC-pin bay, relay body centre
for x1, x2 in SLOTS:
    s = shape(pcbnew.Edge_Cuts); s.SetShape(pcbnew.SHAPE_T_POLY); p = pcbnew.SHAPE_POLY_SET(); p.NewOutline()
    for x, y in [(x1, YB - hw), (x2, YB - hw), (x2, YB + hw), (x1, YB + hw)]: p.Append(MM(x, y))
    s.SetPolyShape(p); s.SetFilled(False); board.Add(s)

# ----------------------------------------------------------------------------- mains copper
# 6-layer stack: F.Cu/B.Cu signals, In1 = GND plane, In2 = +3V3 plane (LV area), In3 = Line planes (L_IN | L_SW),
# In4 = Neutral planes (N_IN | N_OUT).  The 20 A paths are the inner planes (THT pads connect solidly); the SMD shunt gets via stubs.
F, B = pcbnew.F_Cu, pcbnew.B_Cu
In1, In2, In3, In4 = pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.In3_Cu, pcbnew.In4_Cu
E_Y, LF_Y = 82.5, 82.3
j3l, j3n, j3e = P("J3", 1), P("J3", 2), P("J3", 3)
j4l, j4n, j4e = P("J4", 3), P("J4", 2), P("J4", 1)
k2, k5 = P("K1", 2), P("K1", 5)
psn, psl, psm, psp = P("PS1", 1), P("PS1", 2), P("PS1", 3), P("PS1", 4)
f1, f2 = P("F1", 1), P("F1", 2)
mv1, mv2 = P("RV1", 1), P("RV1", 2)
sh1, sh2 = P("RSH1", 1), P("RSH1", 2)
assert f1[1] < f2[1] and mv2[1] > mv1[1], (f1, f2, mv1, mv2)
MX0, MX1, MY0, MY1 = 2.5, W - 2.5, HV_MIN, H - 2.5           # mains plane extents (2.5 mm from the edges)
BX0, BX1, BY1 = BAY[0] - 6.4, BAY[1] + 6.4, BAY[3] + 6.4       # PSU DC bay + 6.4 mm, cut out of every mains plane
def mains_zone(netname, layer, pts, name):
    z = zone(netname, layer, pts, name, clearance=1.5, minw=0.5); z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL); return z   # 1.5 mm = MAINS class / MAINS_to_ISLAND rule
LSPLIT = 93.0                                                  # L_IN | L_SW split (1.5 mm gap), between the two relay contact pins
mains_zone("/L_IN", In3, [(MX0, MY0), (BX0, MY0), (BX0, BY1), (BX1, BY1), (BX1, MY0), (LSPLIT, MY0), (LSPLIT, MY1), (MX0, MY1)], "L_IN_PLANE")
mains_zone("/L_SW", In3, [(LSPLIT + 1.5, MY0), (MX1, MY0), (MX1, MY1), (LSPLIT + 1.5, MY1)], "L_SW_PLANE")
mains_zone("/N_IN", In4, [(MX0, MY0), (BX0, MY0), (BX0, BY1), (BX1, BY1), (BX1, MY0), (134.5, MY0), (134.5, 48.5), (121.5, 48.5), (121.5, MY1), (MX0, MY1)], "N_IN_PLANE")
mains_zone("/N_OUT", In4, [(123.0, 50.0), (MX1, 50.0), (MX1, MY1), (123.0, MY1)], "N_OUT_PLANE")
# B.Cu (2 oz) pours in parallel with the 0.5 oz inner planes: the inner copper alone is good for only ~4-7 A at a 20 K rise
# (IPC-2221, 7-16 mm necks).  One layer carries all four nets, so L and N share the strip: L_IN takes the upper half of the
# left block and the upper lane under the PSU bay, N_IN the lower lane and the lower-left corner (J3.2), then rises to the
# shunt via field east of the live column; L_SW takes the band along the relay / J4.3, N_OUT the rest of the right end.
mains_zone("/L_IN", B, [(MX0, MY0), (BX0, MY0), (BX0, BY1), (BX1, BY1), (BX1, MY0), (LSPLIT, MY0), (LSPLIT, 70.6), (19.5, 70.6), (19.5, 56.5), (MX0, 56.5)], "L_IN_B")
mains_zone("/N_IN", B, [(MX0, 58.0), (18.0, 58.0), (18.0, 72.1), (LSPLIT + 1.5, 72.1), (LSPLIT + 1.5, 51.5), (121.5, 51.5), (121.5, MY1), (MX0, MY1)], "N_IN_B")
mains_zone("/L_SW", B, [(LSPLIT + 1.5, MY0), (MX1, MY0), (MX1, 54.2), (130.0, 54.2), (130.0, 50.0), (LSPLIT + 1.5, 50.0)], "L_SW_B")
mains_zone("/N_OUT", B, [(123.0, 51.5), (128.5, 51.5), (128.5, 55.7), (MX1, 55.7), (MX1, MY1), (123.0, MY1)], "N_OUT_B")
# L_IN: J3.1, F1.1 and the relay contact are THT -> plane; fuse feed stays as a short F.Cu link too; snubber tap on B.Cu
track("/L_IN", F, 1.5, [j3l, (12.5, j3l[1]), (12.5, f1[1]), f1])
track("/L_IN", B, 1.0, [k2, (k2[0], P("JP1", 1)[1]), P("JP1", 1)])
track("/SNUB0", B, 1.0, [P("JP1", 2), (P("RS1", 1)[0], P("JP1", 2)[1]), P("RS1", 1)])   # JP1 (enable link) -> RS1
# L_FUSED: fuse -> MOV -> PSU AC/L -> F.Cu run along the bottom -> dropper RD1, divider R13, ZCD RZ1
track("/L_FUSED", F, 1.5, [f2, mv1])
track("/L_FUSED", F, 1.5, [mv1, (29.0, mv1[1]), psl])
track("/L_FUSED", F, 1.5, [psl, (psl[0], LF_Y), (131.0, LF_Y), (131.0, 50.5), (P("RZ1", 1)[0], 50.5), P("RZ1", 1)])
track("/L_FUSED", F, 1.0, [(82.5, LF_Y), (82.5, P("RD1", 1)[1]), P("RD1", 1)])
track("/L_FUSED", F, 1.0, [(P("R13", 1)[0], LF_Y), P("R13", 1)])
# N_IN: shunt pad 1 -> F.Cu stub down -> vias into the N_IN plane; Kelvin sense R11; ZCD resistor fed from a plane finger via
SHV_Y = (59.0, 60.15, 61.3, 62.45, 63.6)    # 3 x 5 via field (1.0 / 0.6 mm, 1.15 pitch) under each shunt pad: ~0.7 mm2 of plated copper per side (~29 A at 20 K)
SHV_X = (-1.15, 0.0, 1.15)
track("/N_IN", F, 3.3, [(sh1[0], 58.0), (sh1[0], 64.2)])   # starts inside the pad, clear of the sense vias above it
for _vx in SHV_X:
    for _vy in SHV_Y:
        via("/N_IN", sh1[0] + _vx, _vy, 1.0, 0.6)
track("/N_IN", F, 0.4, [sh1, (117.3, sh1[1]), (117.3, 60.0), P("R11", 1)])      # Kelvin sense tap at the pad itself
via("/N_IN", 133.5, 47.8, 1.0, 0.5); track("/N_IN", F, 0.5, [(133.5, 47.8), (P("RZ2", 1)[0], 47.3), P("RZ2", 1)])
# N_OUT: shunt pad 2 -> F.Cu stub down -> vias into the N_OUT plane; Kelvin sense R12; island pour attaches to the pad
track("/N_OUT", F, 3.3, [(sh2[0], 58.0), (sh2[0], 64.2)])
for _vx in SHV_X:
    for _vy in SHV_Y:
        via("/N_OUT", sh2[0] + _vx, _vy, 1.0, 0.6)
track("/N_OUT", F, 0.4, [sh2, (126.3, P("R12", 1)[1]), P("R12", 1)])
# L_SW: relay contact 5 (THT) -> plane; snubber cap tap on B.Cu
track("/L_SW", B, 1.0, [P("CS1", 2), (P("CS1", 2)[0], k5[1] + (P("CS1", 2)[0] - k5[0])), k5])
# E: J3.3 -> B.Cu track along the bottom -> J4.1 (no plane: protective earth only)
track("/E", B, 2.0, [j3e, (j3e[0], E_Y), (j4e[0], E_Y), j4e])
# snubber chain (B.Cu, DNP)
track("/SNUB1", B, 1.0, [P("RS1", 2), (P("RS1", 2)[0], P("RS2", 1)[1]), P("RS2", 1)])
track("/SNUB", B, 1.0, [P("RS2", 2), (P("RS2", 2)[0], P("CS1", 1)[1]), P("CS1", 1)])
# dropper mains side
track("/DRP1", F, 0.5, [P("CD1", 1), (P("CD1", 1)[0], 61.0), (P("RD1", 2)[0], 61.0), P("RD1", 2)])
track("/DRP1", F, 0.5, [P("RD1", 2), P("RD2", 1)])
track("/DRP2", F, 0.5, [P("CD1", 2), (100.8, 61.0), (100.8, max(P("D4", 1)[1], P("D3", 2)[1]))])
track("/DRP2", F, 0.5, [(100.8, P("D4", 1)[1]), (97.2, P("D4", 1)[1]), P("RD2", 2)])
track("/DRP2", F, 0.5, [(100.8, P("D4", 1)[1]), P("D4", 1)])
track("/DRP2", F, 0.5, [(100.8, P("D3", 2)[1]), P("D3", 2)])
# pour stitches: dropper region <-> upper island (left of the LDO tab), lower island <-> U7 GND pad through the U7 pad gap
# (the island pour is one piece on F.Cu: no B.Cu stitches, which would cut the B.Cu mains pours)
# dropper island side (HV_5V); HV_3V3 and the rest of the island are left to the autorouter
# HV_5V runs straight ZD1 -> D3 -> CD3 -> LDO tab, and to CD2 along y 72.8: no copper wall around the dropper's neutral pocket
track("/HV_5V", F, 0.5, [P("ZD1", 1), (101.0, P("ZD1", 1)[1]), (102.0, P("D3", 1)[1]), P("D3", 1)])
track("/HV_5V", F, 0.5, [P("D3", 1), P("CD3", 1)]); track("/HV_5V", F, 0.5, [P("CD3", 1), (106.2, 69.5), (107.0, 69.5), (107.0, 67.0)])   # into the LDO tab pad
track("/HV_5V", F, 0.5, [P("CD3", 1), (P("CD3", 1)[0], 72.8), (P("CD2", 1)[0] - 0.7, 72.8), (P("CD2", 1)[0], 73.5), P("CD2", 1)])
# metering island (F.Cu; N_OUT through the pour).  U7 rot 0: top row y 49.32 = 8 SEL (110.09) 7 CF1 (111.37) 6 CF (112.63) 5 GND;
# bottom row y 54.68 = 1 VDD (110.09) 2 IP (111.37) 3 IN (112.63) 4 VP (113.9)
u7 = {n: P("U7", n) for n in range(1, 9)}
track("/SEL_HV", F, 0.25, [P("U10", 4), (P("U10", 4)[0], 47.3), (u7[8][0], 47.3), u7[8]], mitred=False)   # R24 branch taps the corner
track("/SEL_HV", F, 0.25, [P("R24", 1), (P("R24", 1)[0], u7[8][1] + 0.63), u7[8]])
track("/CF1_HV", F, 0.25, [P("R21", 1), (u7[7][0], 46.6), u7[7]])
track("/CF_HV", F, 0.25, [P("R19", 1), (P("R19", 1)[0], 47.0), (u7[6][0], 47.9), u7[6]])
track("/CF_LED", F, 0.3, [P("U8", 1), P("R19", 2)]); track("/CF1_LED", F, 0.3, [P("U9", 1), P("R21", 2)])
t3 = 106.8                                                                     # HV_3V3 trunk column
track("/HV_3V3", F, 0.3, [P("U12", 3), (P("U12", 3)[0], 61.0), (t3, 61.0), (t3, P("R24", 2)[1]), P("R24", 2)])
track("/HV_3V3", F, 0.3, [(t3, P("C13", 1)[1]), P("C13", 1)]); track("/HV_3V3", F, 0.3, [(t3, P("C12", 1)[1]), P("C12", 1)])
track("/HV_3V3", F, 0.3, [(t3, 55.9), (u7[1][0], 55.9), u7[1]])
track("/IP_F", F, 0.25, [P("R11", 2), P("C9", 1)]); track("/IP_F", F, 0.25, [P("C9", 1), (P("C9", 1)[0], 59.0), (u7[2][0], 57.5), u7[2]])
via("/IN_F", u7[3][0], 55.9, 0.6, 0.3); via("/IN_F", 126.5, 55.9, 0.6, 0.3)
track("/IN_F", F, 0.25, [u7[3], (u7[3][0], 55.9)]); track("/IN_F", B, 0.25, [(u7[3][0], 55.9), (126.5, 55.9)])
track("/IN_F", F, 0.25, [(126.5, 55.9), P("R12", 2)]); track("/IN_F", F, 0.25, [(126.5, 55.9), (126.5, 54.8), (P("C10", 1)[0], 54.8), P("C10", 1)])
# VP_F: over the top of the sense block, down on B.Cu between the N_IN riser and the N_OUT band (keeps the F.Cu pour in one piece)
VPX = 122.0                                   # riser x: centred in the 1.6 mm gap between the two shunt via fields
track("/VP_F", F, 0.25, [u7[4], (u7[4][0] + 0.9, u7[4][1]), (u7[4][0] + 0.9, 54.9), (VPX, 54.9), (VPX, 57.0)])
via("/VP_F", VPX, 57.0, 0.6, 0.3); track("/VP_F", B, 0.25, [(VPX, 57.0), (VPX, 79.0), (125.3, 79.0)]); via("/VP_F", VPX, 72.0, 0.6, 0.3)
via("/VP_F", 125.3, 79.0, 0.6, 0.3); track("/VP_F", F, 0.25, [(125.3, 79.0), P("R17", 2)])   # divider top fed on B.Cu: keeps the island pour's lower-right corner open
track("/VP_F", F, 0.25, [(VPX, 72.0), (118.3, 72.0), (P("C11", 1)[0], 70.6), P("C11", 1)])
track("/VP_F", F, 0.25, [P("C11", 1), (P("C11", 1)[0], 68.0), (P("R18", 1)[0], 68.0), P("R18", 1)])
# divider chain, zero-cross LED legs
for a_, b_ in (("R13", "R14"), ("R14", "R15"), ("R15", "R16"), ("R16", "R17")):
    track(pin_net[(a_, "2")], F, 0.3, [P(a_, 2), P(b_, 1)])
track("/ZC_AC1", F, 0.3, [P("RZ1", 2), P("ZC1", 1)]); track("/ZC_AC2", F, 0.3, [P("RZ2", 2), P("ZC1", 2)])

# ----------------------------------------------------------------------------- LV copper: PSU DC bay, relay coil feed (rest: autorouter)
# (PSU DC pins and relay coil pads are reached directly by the router: the bay is carved out of its keepout)
# J7 (OLED port, through-hole, hand-soldered): the autorouter hugged the neighbouring pads (0.3 mm), so the I2C tracks around
# the connector are hand-routed: straight out of the pads, >= 0.8 mm from every other pad, joining the autorouted continuation
# at the points below (autoroute.py drops the old segments inside FR_RIPUP_BOX; for a full re-route these are just fixed wires).
j7_scl, j7_sda = P("J7", "3"), P("J7", "4")
SDA_JOIN, SCL_JOIN_L, SCL_JOIN_R = (30.2424, 8.1224), (23.4865, 5.3033), (32.7682, 1.8930)
yd = j7_sda[1] + 1.9                                                              # 0.8 mm below the pad row
track("/SDA", F, 0.2, [j7_sda, (j7_sda[0], yd), (j7_sda[0] - (SDA_JOIN[1] - yd), SDA_JOIN[1]), SDA_JOIN], mitred=False)
track("/SCL", F, 0.2, [j7_scl, (j7_scl[0], yd), (SCL_JOIN_L[0], yd), SCL_JOIN_L], mitred=False)   # square corner: a 45 deg leg would graze pad 1
track("/SCL", F, 0.2, [j7_scl, (j7_scl[0], SCL_JOIN_R[1] + (SCL_JOIN_R[0] - j7_scl[0])), SCL_JOIN_R], mitred=False)
# USB-C connector -> ESD diode (U3) -> module, all hand-routed. Connector pad order along x: B7 A6 A7 B6 (0.5 mm pitch):
# the D+ pads are joined ABOVE the pad row (under the connector body), the D- pads below it, so nothing crosses.
a4, a9 = P("J1", "A4"), P("J1", "A9"); a6, b6, a7, b7 = P("J1", "A6"), P("J1", "B6"), P("J1", "A7"), P("J1", "B7")
u3 = {n: P("U3", n) for n in range(1, 7)}
# VBUS: both connector pads joined on B.Cu (keeps F.Cu open for the data pads), then to the ESD VBUS pin
track("VBUS", F, 0.5, [a9, (a9[0], 8.3)]); via("VBUS", a9[0], 8.3, 0.6, 0.3); via("VBUS", a4[0], 8.3, 0.6, 0.3); track("VBUS", F, 0.5, [a4, (a4[0], 8.3)])
track("VBUS", B, 0.5, [(a9[0], 8.3), (a9[0], 7.7), (a4[0], 7.7), (a4[0], 8.3), (a4[0], u3[5][1]), (68.3, u3[5][1])]); via("VBUS", 68.3, u3[5][1], 0.6, 0.3)
track("VBUS", F, 0.5, [(68.3, u3[5][1]), u3[5]])
# D+: A6/B6 joined above the pads, then from B6 down the left of U3 into pin 3
track("/USB_DP_C", F, 0.25, [a6, (a6[0], 5.6), (b6[0], 5.6), b6], mitred=False)      # 0.5 mm pitch: square corners only
track("/USB_DP_C", F, 0.25, [b6, (b6[0], 7.9), (63.85, 9.1), (63.85, 12.6), (u3[3][0], 12.6), u3[3]])
# D-: A7/B7 joined below the pads, then B.Cu to just below pin 1
track("/USB_DN_C", F, 0.25, [b7, (b7[0], 7.6), (a7[0], 7.6), a7], mitred=False); track("/USB_DN_C", F, 0.25, [(b7[0], 7.6), (b7[0], 8.8)]); via("/USB_DN_C", b7[0], 8.8, 0.6, 0.3)
track("/USB_DN_C", B, 0.25, [(b7[0], 8.8), (u3[1][0], 8.8), (u3[1][0], 9.2)]); via("/USB_DN_C", u3[1][0], 9.2, 0.6, 0.3); track("/USB_DN_C", F, 0.25, [(u3[1][0], 9.2), u3[1]])
# module side: differential pair from the WROOM to U3 pins 4 / 6
dn, dp = P("U1", 13), P("U1", 14)
track("/USB_DN", F, 0.25, [dn, (38.3, dn[1]), (38.3, 22.25), (65.5, 22.25), (69.1, 18.65), (69.1, u3[6][1]), u3[6]])
track("/USB_DP", F, 0.25, [dp, (38.9, dp[1]), (38.9, 21.8), (65.0, 21.8), (u3[4][0], 19.65), u3[4]])
# USB-C shield pegs (through-hole, soldered from the back): the router ran CC2 past the lower-right peg at 0.29 mm and
# BTN_B past the lower-left one at 0.49 mm. CC1 / CC2 and the BTN_A / BTN_B segments around the connector are hand-routed
# instead, >= 0.8 mm from every peg: the CC tracks leave the pad row under the connector body, pass between the upper and
# lower pegs on the gap centre line (y = 3.87) and run on B.Cu to the pull-downs R1 / R2, which sit side by side in the
# free strip under button A (the user wanted them away from the connector). Re-applied with
# FR_RIPUP="/CC1,/CC2,/BTN_A,/BTN_B" FR_RIPUP_BOX="59.9,2.5,74.5,10.8" (drops the router copper of those nets in the box).
a5, b5, r1_cc, r2_cc = P("J1", "A5"), P("J1", "B5"), P("R1", "1"), P("R2", "1")
GAP_Y = 3.87                                                                      # centre line between the upper and lower pegs
# CC2: up out of B5, via, B.Cu through the gap at y = 4.0 (0.45 mm below button A's mounting holes) to under button A, via, into R2
track("/CC2", F, 0.2, [b5, (b5[0], 4.075), (b5[0] + 0.475, 3.6), (66.5, 3.6)], mitred=False); via("/CC2", 66.5, 3.6, 0.6, 0.3)
track("/CC2", B, 0.2, [(66.5, 3.6), (66.9, 4.0), (r2_cc[0], 4.0), (r2_cc[0], 5.2)], mitred=False); via("/CC2", r2_cc[0], 5.2, 0.6, 0.3)
track("/CC2", F, 0.2, [(r2_cc[0], 5.2), r2_cc], mitred=False)
# CC1: up out of A5 and through the gap on F.Cu, via right of the pegs, B.Cu 0.7 mm below the CC2 run, via, into R1
track("/CC1", F, 0.2, [a5, (a5[0], 4.45), (a5[0] + 0.58, GAP_Y), (71.07, GAP_Y), (71.9, 4.7)], mitred=False); via("/CC1", 71.9, 4.7, 0.6, 0.3)
track("/CC1", B, 0.2, [(71.9, 4.7), (r1_cc[0] - 0.55, 4.7), (r1_cc[0], 5.25)], mitred=False); via("/CC1", r1_cc[0], 5.25, 0.6, 0.3)
track("/CC1", F, 0.2, [(r1_cc[0], 5.25), r1_cc], mitred=False)
# status LED: anode straight down into R8 (the router looped around the LED's ground via when the LED faced the other way);
# LED pair moved under buttons B/C (2026-11-27): the router's STATUS_LED run (B.Cu diagonal to its via at 94.79,7.83) is kept and
# the last stub is hand-routed; re-applied with FR_REUSE=1 FR_RIPUP="/STATUS_LED,/SLED_A" FR_RIPUP_BOX="94.5,1.5,101.0,8.2"
track("/SLED_A", F, 0.2, [P("SLED1", "2"), P("R8", "2")], mitred=False)
via("/STATUS_LED", 94.79, 7.83, 0.6, 0.3)
track("/STATUS_LED", F, 0.2, [(94.79, 7.83), P("R8", "1")], mitred=False)
# BTN_B: B.Cu from the module along y = 4.12 (0.8 mm above the lower-left peg), then the same 45 deg run as before to the right
BB_Y, BB_C = 4.12, 61.8175                                                        # diagonal x - y = BB_C: 0.8 mm to the peg, 0.3 mm to the BTN_A via
track("/BTN_B", B, 0.2, [(60.191, 9.09), (60.191, BB_Y), (BB_C + BB_Y, BB_Y), (BB_C + 10.209, 10.209), (74.31, 10.209)], mitred=False); via("/BTN_B", 60.191, 9.09, 0.6, 0.3)
# BTN_A: straight down from the button pad, then 45 deg past the lower-right peg (1.0 mm) to its B.Cu via
track("/BTN_A", F, 0.2, [P("BA1", "1"), (74.15, 5.0), (70.239, 8.911), (69.736, 8.911)], mitred=False); via("/BTN_A", 69.736, 8.911, 0.6, 0.3)
track("/BTN_A", B, 0.2, [(69.736, 8.911), (69.736, 10.546)], mitred=False)

# ----------------------------------------------------------------------------- NPTH keepouts + zones
for fp_ in fps.values():
    for pad in fp_.Pads():
        if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
            cx, cy = pad.GetPosition().x / 1e6, pad.GetPosition().y / 1e6
            rr = max(pad.GetDrillSize().x, pad.GetDrillSize().y) / 2e6 + 0.4
            z = pcbnew.ZONE(board); z.SetIsRuleArea(True); z.SetDoNotAllowZoneFills(True); z.SetDoNotAllowTracks(False); z.SetDoNotAllowVias(False)
            z.SetLayerSet(pcbnew.LSET.AllCuMask(LAYERS)); ol = z.Outline(); ol.NewOutline()
            for i in range(12):
                ol.Append(MM(cx + rr * math.cos(i * math.pi / 6), cy + rr * math.sin(i * math.pi / 6)))
            board.Add(z)

LV_IN = 1.5
AX0, AX1, AY = 38.5, 59.5, 4.5          # antenna relief: planes stay 4.5 mm from the top edge under the WROOM antenna
LV_POLY = [(LV_IN, LV_IN), (AX0, LV_IN), (AX0, AY), (AX1, AY), (AX1, LV_IN), (W - LV_IN, LV_IN), (W - LV_IN, LV_MAX - 0.5), (BAY[1], LV_MAX - 0.5),
           (BAY[1], BAY[3]), (BAY[0], BAY[3]), (BAY[0], LV_MAX), (LV_IN, LV_MAX)]
zone("GND", In1, LV_POLY, "GND_PLANE_In1", clearance=0.3, minw=0.3)
zone("+3V3", In2, LV_POLY, "3V3_PLANE_In2", clearance=0.3, minw=0.3)
ISLAND_PTS = [(103.5, 39.8), (128.0, 39.8), (128.0, 77.5), (84.0, 77.5), (84.0, 60.0), (103.5, 60.0)]
_hv = lambda n_: n_ in ("/L_IN", "/L_FUSED", "/L_SW", "/E") or n_.startswith(("/SNUB", "/DRP", "/VDIV", "/ZC_AC"))   # MAINS + DIV classes
_ix0, _iy0, _ix1, _iy1 = 84.0 - 1.6, 39.8 - 1.6, 128.0 + 1.6, 77.5 + 1.6
def _fill_keepout(pts_):
    z_ = pcbnew.ZONE(board); z_.SetIsRuleArea(True); z_.SetDoNotAllowZoneFills(True); z_.SetDoNotAllowTracks(False); z_.SetDoNotAllowVias(False)
    z_.SetLayer(F); z_.SetZoneName("island_gap"); ol_ = z_.Outline(); ol_.NewOutline()
    for x_, y_ in pts_: ol_.Append(MM(x_, y_))
    board.Add(z_)
def _near(bb_): return bb_.GetRight() / 1e6 > _ix0 and bb_.GetLeft() / 1e6 < _ix1 and bb_.GetBottom() / 1e6 > _iy0 and bb_.GetTop() / 1e6 < _iy1
for fp_ in fps.values():
    for pad in fp_.Pads():
        if _hv(pad.GetNetname()) and _near(pad.GetBoundingBox()) and (pad.GetAttribute() != pcbnew.PAD_ATTRIB_SMD or pad.GetLayer() == F):
            bb = pad.GetBoundingBox(); x0_, y0_, x1_, y1_ = bb.GetLeft() / 1e6 - 1.5, bb.GetTop() / 1e6 - 1.5, bb.GetRight() / 1e6 + 1.5, bb.GetBottom() / 1e6 + 1.5
            _fill_keepout([(x0_, y0_), (x1_, y0_), (x1_, y1_), (x0_, y1_)])
for t_ in list(board.Tracks()):
    if not _hv(t_.GetNetname()) or not _near(t_.GetBoundingBox()):
        continue
    if t_.GetClass() == "PCB_VIA":
        bb = t_.GetBoundingBox(); x0_, y0_, x1_, y1_ = bb.GetLeft() / 1e6 - 1.5, bb.GetTop() / 1e6 - 1.5, bb.GetRight() / 1e6 + 1.5, bb.GetBottom() / 1e6 + 1.5
        _fill_keepout([(x0_, y0_), (x1_, y0_), (x1_, y1_), (x0_, y1_)])
    elif t_.GetLayer() == F:
        (ax_, ay_), (bx_, by_) = (t_.GetStart().x / 1e6, t_.GetStart().y / 1e6), (t_.GetEnd().x / 1e6, t_.GetEnd().y / 1e6)
        m_ = t_.GetWidth() / 2e6 + 1.5; L_ = math.hypot(bx_ - ax_, by_ - ay_) or 1.0; ux_, uy_ = (bx_ - ax_) / L_, (by_ - ay_) / L_
        _fill_keepout([(ax_ - ux_ * m_ - uy_ * m_, ay_ - uy_ * m_ + ux_ * m_), (bx_ + ux_ * m_ - uy_ * m_, by_ + uy_ * m_ + ux_ * m_),
                       (bx_ + ux_ * m_ + uy_ * m_, by_ + uy_ * m_ - ux_ * m_), (ax_ - ux_ * m_ + uy_ * m_, ay_ - uy_ * m_ - ux_ * m_)])
zone("/N_OUT", F, ISLAND_PTS, "ISLAND_GND", priority=1)   # island + dropper

# every GND / +3V3 SMD pad on the LV side gets a via into its plane (or a short link to a same-net pad of the same part
# that already has one), so the router never touches the power nets
_occ = []                                   # (x0, y0, x1, y1, owner, net[, segment]) copper boxes; track segments also carry their exact geometry
def _pkey(fp_, pad):
    return (fp_.GetReference(), pad.GetNumber(), round(pad.GetPosition().x / 1e6, 2), round(pad.GetPosition().y / 1e6, 2))
for fp_ in fps.values():
    for pad in fp_.Pads():
        bb = pad.GetBoundingBox(); _occ.append((bb.GetLeft() / 1e6, bb.GetTop() / 1e6, bb.GetRight() / 1e6, bb.GetBottom() / 1e6, _pkey(fp_, pad), pad.GetNetname()))
for t_ in board.GetTracks():
    bb = t_.GetBoundingBox()
    seg = None if isinstance(t_, pcbnew.PCB_VIA) else (t_.GetStart().x / 1e6, t_.GetStart().y / 1e6, t_.GetEnd().x / 1e6, t_.GetEnd().y / 1e6, t_.GetWidth() / 2e6)
    _occ.append((bb.GetLeft() / 1e6, bb.GetTop() / 1e6, bb.GetRight() / 1e6, bb.GetBottom() / 1e6, None, t_.GetNetname(), seg))
_curnet = [None]
def _segdist(ax, ay, bx, by, x, y):
    dx, dy = bx - ax, by - ay; l2 = dx * dx + dy * dy
    k = 0.0 if l2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / l2))
    return math.hypot(x - ax - k * dx, y - ay - k * dy)
def _free(x, y, r=0.3, m=0.25, skip=()):
    for e_ in _occ:
        x0, y0, x1, y1, own, onet = e_[:6]
        if own in skip or (onet == _curnet[0] and own is not None):      # same-net pads are not obstacles
            continue
        if x0 - m < x + r and x1 + m > x - r and y0 - m < y + r and y1 + m > y - r:
            if len(e_) > 6 and e_[6] is not None:                           # track: exact distance (a long 45 deg segment's box would block its whole square)
                ax, ay, bx, by, hw = e_[6]
                if _segdist(ax, ay, bx, by, x, y) >= r + m + hw:
                    continue
            return False
    return True
def _path_free(a, b_, skip=()):
    return all(_free(a[0] + (b_[0] - a[0]) * k / 6, a[1] + (b_[1] - a[1]) * k / 6, 0.15, 0.22, skip) for k in range(1, 6))
def _in_lv_plane(x, y):
    return 1.6 < x < W - 1.6 and 1.6 < y < LV_MAX - 0.6 and not (AX0 - 0.3 < x < AX1 + 0.3 and y < AY + 0.5)
_done = {}                                  # (ref, net) -> list of pad centres already tied to the plane
_missed = []
for fp_ in fps.values():                    # through-hole GND / 3V3 pads are on the plane already: SMD neighbours link to them with a track
    for pad in fp_.Pads():
        if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH and pad.GetNetname() in ("GND", "+3V3") and pad.GetPosition().y / 1e6 <= LV_MAX:
            _done.setdefault((fp_.GetReference(), pad.GetNetname()), []).append((pad.GetPosition().x / 1e6, pad.GetPosition().y / 1e6, _pkey(fp_, pad)))
for fp_ in sorted(fps.values(), key=lambda f_: (f_.GetReference() != "U1", f_.GetReference())):   # the module first: its corner pads have the least room
    ref = fp_.GetReference()
    for pad in sorted(fp_.Pads(), key=lambda p_: (p_.GetNumber(), p_.GetPosition().x)):
        nn = pad.GetNetname()
        if nn not in ("GND", "+3V3") or pad.GetAttribute() != pcbnew.PAD_ATTRIB_SMD or pad.GetLayer() != F:
            continue
        cx, cy = pad.GetPosition().x / 1e6, pad.GetPosition().y / 1e6
        if cy > LV_MAX or any(q.GetNumber() == pad.GetNumber() and q.GetAttribute() == pcbnew.PAD_ATTRIB_PTH for q in fp_.Pads()):
            continue                            # (thermal pads with their own through-hole vias are already on the plane)
        _curnet[0] = nn
        own = {_pkey(fp_, pad)}
        # link to a neighbouring same-net pad of the same part that is already tied in
        linked = False
        for (px, py, pid) in [q for k_, v_ in _done.items() if k_[1] == nn for q in v_]:
            if (px - cx) ** 2 + (py - cy) ** 2 <= 2.2 ** 2 and _path_free((cx, cy), (px, py), own | {pid}):
                track(nn, F, 0.3, [(cx, cy), (px, py)]); _occ.append((min(cx, px) - 0.15, min(cy, py) - 0.15, max(cx, px) + 0.15, max(cy, py) + 0.15, None, nn))
                linked = True; break
        if linked:
            _done.setdefault((ref, nn), []).append((cx, cy, _pkey(fp_, pad))); continue
        spot = None
        for d in (1.0, 1.3, 1.6, 2.0, 2.4, 2.9, 3.4):
            for dx, dy in ((0, d), (0, -d), (d, 0), (-d, 0), (d, d), (-d, d), (d, -d), (-d, -d), (-d, 0.7), (-d, -0.7), (d, 0.7), (d, -0.7)):
                x, y = cx + dx, cy + dy
                if _in_lv_plane(x, y) and _free(x, y, 0.3, 0.25, own) and _path_free((cx, cy), (x, y), own):
                    spot = (x, y); break
            if spot: break
        if spot is None:
            _missed.append(ref + "." + pad.GetNumber()); continue
        via(nn, spot[0], spot[1], 0.6, 0.3); track(nn, F, 0.3, [(cx, cy), spot])
        _occ.append((spot[0] - 0.3, spot[1] - 0.3, spot[0] + 0.3, spot[1] + 0.3, None, nn))
        _occ.append((min(cx, spot[0]) - 0.15, min(cy, spot[1]) - 0.15, max(cx, spot[0]) + 0.15, max(cy, spot[1]) + 0.15, None, nn))
        _done.setdefault((ref, nn), []).append((cx, cy, _pkey(fp_, pad)))
track("GND", F, 0.3, [P("U6", 4), P("U6", 3)])      # EEPROM GND pin next to its grounded address pins
if _missed:
    print("WARNING: no via spot for", _missed)

# ----------------------------------------------------------------------------- silkscreen
text(f"{NAME}  rev B", 45, 70.0, size=1.2, bold=True)
text("DANGER 120 VAC - MAINS BELOW", 45, 38.3, size=1.2, bold=True)
text("LOAD PATH NOT FUSED: 20 A MAX, 15/20 A BRANCH BREAKER", 73, 85.0, size=0.9)
text("F1 1A T", 19.5, 48.75, size=0.8); text("MOV", 23.2, 62.5, size=0.8)
text("AC IN", 8, 46.0, size=1.1, bold=True); text("L", 15.4, j3l[1], size=1.0); text("N", 15.4, j3n[1], size=1.0); text("E", 15.4, j3e[1], size=1.0)
text("AC OUT", 138, 46.0, size=1.1, bold=True); text("L", 130.6, j4l[1], size=1.0); text("N", 130.6, j4n[1], size=1.0); text("E", 130.6, j4e[1], size=1.0)
text("LIVE METER ISLAND", 118, 84.2, size=0.8)
text("A", 76.5, 7.5, size=1.0); text("B", 86, 7.5, size=1.0); text("C", 95.5, 7.5, size=1.0)
text("OLED  G 3 C D", 29.75, 10.2, size=0.8); text("QWIIC", 15.55, 9.5, size=0.8)
text("RST", 123.0, 6.3, size=0.8); text("BOOT", 132.0, 6.3, size=0.8)
text(f"{NAME} rev B - 6 layer, 2 oz outer", 52, 63.5, layer=pcbnew.B_SilkS, size=1.0)
text("JLCJLCJLCJLC", 52, 65.3, layer=pcbnew.B_SilkS, size=1.0)         # JLCPCB order-number marker ('specify a location' option)
# the only bottom-side parts are the (DNP) snubber: print what to order and when to fit it next to them
for i_, t_ in enumerate(("SNUBBER (DNP): MOTOR LOADS", "JP1 0R 1206 C17888 = ON", "RS1 RS2 47R 1W 2512 C15261", "CS1 100nF 630V 1812 C304034")):
    text(t_, 91.5, 52.9 + 1.25 * i_, layer=pcbnew.B_SilkS, size=0.8)
# functional blocks of the top side, bracketed and labelled on the back (mirrored): an L-shaped mark at each corner of the
# block's footprint envelope and the description at its centre, nudged only where the centre lands on a back-side pad,
# the slot or another mark. Vias are tented on both sides, so silk may cross them.
def _back_obstacles():
    obs = []
    for fp_ in fps.values():
        if fp_.GetLayer() == pcbnew.B_Cu:
            bb = fp_.GetBoundingBox(False, False); obs.append((bb.GetLeft() / 1e6 - 0.3, bb.GetTop() / 1e6 - 0.3, bb.GetRight() / 1e6 + 0.3, bb.GetBottom() / 1e6 + 0.3))
        for pad in fp_.Pads():
            if pad.IsOnLayer(pcbnew.B_Cu) or pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                bb = pad.GetBoundingBox(); obs.append((bb.GetLeft() / 1e6 - 0.3, bb.GetTop() / 1e6 - 0.3, bb.GetRight() / 1e6 + 0.3, bb.GetBottom() / 1e6 + 0.3))
    for d_ in board.GetDrawings():
        if d_.GetLayer() == pcbnew.B_SilkS and isinstance(d_, (pcbnew.PCB_TEXT, pcbnew.PCB_SHAPE)):
            bb = d_.GetBoundingBox(); obs.append((bb.GetLeft() / 1e6 - 0.2, bb.GetTop() / 1e6 - 0.2, bb.GetRight() / 1e6 + 0.2, bb.GetBottom() / 1e6 + 0.2))
    obs.append((-1.0, YB - SLOT_W / 2 - 0.6, W + 1.0, YB + SLOT_W / 2 + 0.6))       # the isolation slot
    return obs
def _hits(box_, obs):
    return [o for o in obs if o[0] < box_[2] and o[2] > box_[0] and o[1] < box_[3] and o[3] > box_[1]]
def block(label, x0, y0, x1, y1, size=0.9):
    obs = _back_obstacles()
    leg = min(3.0, 0.25 * min(x1 - x0, y1 - y0))
    for (cx, cy, sx, sy) in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        for (ax, ay, bx, by) in ((cx, cy, cx + sx * leg, cy), (cx, cy, cx, cy + sy * leg)):
            if _hits((min(ax, bx) + 0.2, min(ay, by) + 0.2, max(ax, bx) - 0.2, max(ay, by) - 0.2), obs[:-1]):   # (obstacles already carry 0.3 mm)
                print(f"WARNING: block {label.splitlines()[0]!r}: corner mark at ({cx},{cy}) touches a back-side pad/part/mark")
            line(ax, ay, bx, by, pcbnew.B_SilkS, 0.15)
    obs = _back_obstacles()                                                           # the marks are obstacles for the label
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    tx = text(label, cx, cy, layer=pcbnew.B_SilkS, size=size, rot=90 if (y1 - y0) > (x1 - x0) else 0)
    def ok(x, y):
        tx.SetPosition(MM(x, y)); bb = tx.GetBoundingBox()
        t = (bb.GetLeft() / 1e6, bb.GetTop() / 1e6, bb.GetRight() / 1e6, bb.GetBottom() / 1e6)
        if t[0] < max(x0, 1.0) + 0.4 or t[2] > min(x1, W - 1.0) - 0.4 or t[1] < max(y0, 1.0) + 0.4 or t[3] > min(y1, H - 1.0) - 0.4:
            return False
        return not _hits(t, obs)
    for dx, dy in sorted(((dx, dy) for dx in range(-40, 41) for dy in range(-40, 41)), key=lambda d: d[0] ** 2 + d[1] ** 2):
        if ok(cx + dx * 0.5, cy + dy * 0.5):
            if dx or dy:
                print(f"block label {label.splitlines()[0]!r} nudged {dx * 0.5:+.1f}, {dy * 0.5:+.1f} mm off centre")
            break
    else:
        tx.SetPosition(MM(cx, cy)); print(f"WARNING: no free spot for block label {label!r}")
for args_ in (("ESP32-S3-WROOM-1 + USB-C / ESD\n(U1 J1 U3)", 36.0, 0.8, 69.2, 21.6),
              ("QWIIC x2 + OLED PORT (I2C)\nPWR LEDS", 8.0, 0.8, 35.5, 21.6),
              ("BUTTONS A B C + STATUS / RGB LED", 72.4, 0.8, 102.2, 21.6),
              ("microSD +\nRTC U4", 102.7, 0.8, 118.4, 24.6),
              ("RESET / BOOT\nCR1220 B1", 118.8, 0.8, 137.5, 21.6),
              ("EEPROM U6", 134.5, 25.0, 145.2, 33.6),
              ("OPTOS U8 U9 U10", 104.2, 25.2, 123.8, 42.8),
              ("ZCD ZC1", 124.2, 25.2, 134.0, 47.6),
              ("LDO U2 3V3 + ORING D5 D6 + Q1 RELAY DRIVER\nEXP HEADER J8 (DNP)", 26.0, 22.0, 74.8, 33.6),
              ("AC IN: FUSE 1A T, MOV", 1.0, 38.2, 25.5, 72.2),
              ("IRM-10-5 AC/DC 5V PSU", 26.5, 38.0, 73.8, 59.0),
              ("RELAY K1 HF105F-1\n30A, LINE ONLY", 75.3, 22.0, 103.4, 42.6),
              ("CAP DROPPER\nCD1 RD1 ZD1 D3 D4", 81.8, 57.9, 99.6, 73.8),
              ("METER ISLAND (LIVE)\nBL0937B U7 + SHUNT RSH1", 106.8, 48.0, 128.5, 60.3),
              ("ISLAND 3V3 LDO U12 + CD2\nDIVIDER R13-R17 5x470k", 100.4, 61.0, 125.7, 80.6),
              ("AC OUT L N E", 132.5, 38.2, 145.2, 72.2)):
    block(*args_)

# ----------------------------------------------------------------------------- reference labels: auto-placed clear of parts, texts, edges and each other
def _bb(b_): return (b_.GetLeft() / 1e6, b_.GetTop() / 1e6, b_.GetRight() / 1e6, b_.GetBottom() / 1e6)
def _hit(a, b, gap=0.15): return not (a[2] + gap <= b[0] or b[2] + gap <= a[0] or a[3] + gap <= b[1] or b[3] + gap <= a[1])
def _area(a, b):
    w_ = min(a[2], b[2]) - max(a[0], b[0]); h_ = min(a[3], b[3]) - max(a[1], b[1]); return max(w_, 0) * max(h_, 0)
_prect = {}; _obst = {True: [], False: []}; _pads = {True: [], False: []}            # footprint rects; obstacles per side (True = front)
for fp_ in fps.values():
    front_ = fp_.GetLayer() == pcbnew.F_Cu
    cy_ = fp_.GetCourtyard(pcbnew.F_CrtYd if front_ else pcbnew.B_CrtYd)
    r_ = _bb(cy_.BBox()) if cy_.OutlineCount() else _bb(fp_.GetBoundingBox(False, False))   # the WROOM's bbox spans its antenna keepout: use the courtyard
    for g_ in fp_.GraphicalItems():             # silkscreen outlines / pin-1 marks that poke out of the courtyard
        if g_.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
            c_ = _bb(g_.GetBoundingBox()); r_ = (min(r_[0], c_[0]), min(r_[1], c_[1]), max(r_[2], c_[2]), max(r_[3], c_[3]))
    _prect[fp_.GetReference()] = r_
    _obst[front_].append(r_)
    for pad in fp_.Pads():                      # pads are obstacles in their own right (LCSC courtyards are often body-only, and a
        pb_ = _bb(pad.GetBoundingBox())         # label must not sit on its own pads either); through-hole pads block both sides
        if pad.IsOnLayer(pcbnew.F_Cu): _obst[True].append(pb_); _pads[True].append(pb_)
        if pad.IsOnLayer(pcbnew.B_Cu): _obst[False].append(pb_); _pads[False].append(pb_)
for d_ in board.GetDrawings():
    if isinstance(d_, pcbnew.PCB_TEXT) and d_.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
        _obst[d_.GetLayer() == pcbnew.F_SilkS].append(_bb(d_.GetBoundingBox()))
for x0_, x1_ in SLOTS:
    for side_ in (True, False):
        _obst[side_].append((x0_, YB - 0.8, x1_, YB + 0.8))
_placed = {True: [], False: []}
_unplaced = []
def _place_text(fp_, lab, centre_first=False):
    """Place one footprint text (reference or value) clear of pads, parts, other texts and the edges."""
    ref = fp_.GetReference(); front_ = fp_.GetLayer() == pcbnew.F_Cu
    lab.SetKeepUpright(True)
    x0_, y0_, x1_, y1_ = _prect[ref]; cx_, cy_ = (x0_ + x1_) / 2, (y0_ + y1_) / 2
    cands = []
    for size_ in (0.8,):                  # JLC prints 0.8 mm silk text; smaller labels used to be allowed here
        lab.SetTextSize(pcbnew.VECTOR2I(FromMM(size_), FromMM(size_))); lab.SetTextThickness(FromMM(round(size_ * 0.16, 2)))
        lab.SetTextAngleDegrees(0); lab.SetPosition(MM(cx_, cy_)); lb_ = _bb(lab.GetBoundingBox()); lw_, lh_ = lb_[2] - lb_[0], lb_[3] - lb_[1]
        if centre_first:                      # a value may sit on its own body (fab layer convention) if it fits between the pads
            cands += [(cx_, cy_, 0, size_), (cx_, cy_, 90, size_)]
        for g_ in (0.3, 0.8, 1.5, 2.5, 4.0):
            for rot_ in (0, 90):
                w_, h_ = (lw_, lh_) if rot_ == 0 else (lh_, lw_)
                spots = [(cx_, y0_ - g_ - h_ / 2), (cx_, y1_ + g_ + h_ / 2), (x1_ + g_ + w_ / 2, cy_), (x0_ - g_ - w_ / 2, cy_),
                         (x0_ + w_ / 2, y0_ - g_ - h_ / 2), (x1_ - w_ / 2, y0_ - g_ - h_ / 2), (x0_ + w_ / 2, y1_ + g_ + h_ / 2), (x1_ - w_ / 2, y1_ + g_ + h_ / 2),
                         (x1_ + g_ + w_ / 2, y0_ + h_ / 2), (x1_ + g_ + w_ / 2, y1_ - h_ / 2), (x0_ - g_ - w_ / 2, y0_ + h_ / 2), (x0_ - g_ - w_ / 2, y1_ - h_ / 2),
                         (x1_ + g_ + w_ / 2, y0_ - g_ - h_ / 2), (x0_ - g_ - w_ / 2, y0_ - g_ - h_ / 2), (x1_ + g_ + w_ / 2, y1_ + g_ + h_ / 2), (x0_ - g_ - w_ / 2, y1_ + g_ + h_ / 2)]
                cands += [(sx_, sy_, rot_, size_) for sx_, sy_ in spots]
    best = None
    for sx_, sy_, rot_, size_ in cands:
        lab.SetTextSize(pcbnew.VECTOR2I(FromMM(size_), FromMM(size_))); lab.SetTextThickness(FromMM(round(size_ * 0.16, 2)))
        lab.SetTextAngleDegrees(rot_); lab.SetPosition(MM(sx_, sy_)); lb_ = _bb(lab.GetBoundingBox())
        if lb_[0] < 0.6 or lb_[1] < 0.6 or lb_[2] > W - 0.6 or lb_[3] > H - 0.6:
            continue
        bad = (sum(_area(lb_, o_) for o_ in _obst[front_] if o_ is not _prect[ref]) + sum(_area(lb_, o_) for o_ in _placed[front_])
               + 50 * sum(_area(lb_, o_) for o_ in _pads[front_]))        # fallback: anything but a pad
        touch = any(_hit(lb_, o_) for o_ in _obst[front_] if o_ is not _prect[ref]) or any(_hit(lb_, o_) for o_ in _placed[front_])
        if not touch:
            best = (sx_, sy_, rot_, lb_, size_); break
        if best is None or bad < best[5]:
            best = (sx_, sy_, rot_, lb_, size_, bad)
    sx_, sy_, rot_, lb_, size_ = best[:5]
    if len(best) == 6:
        _unplaced.append(f"{ref}:{lab.GetText()}({best[5]:.2f}mm2 at {sx_:.1f},{sy_:.1f})")
    lab.SetTextSize(pcbnew.VECTOR2I(FromMM(size_), FromMM(size_))); lab.SetTextThickness(FromMM(round(size_ * 0.16, 2)))
    lab.SetTextAngleDegrees(rot_); lab.SetPosition(MM(sx_, sy_)); _placed[front_].append(lb_)
    if centre_first and any(_hit(lb_, o_, 0.0) for o_ in _pads[front_]):   # a value with no pad-free spot is hidden (BOM has it)
        lab.SetVisible(False); _placed[front_].pop(); _unplaced.append(f"{ref}:{lab.GetText()} hidden")
_order = sorted(fps.values(), key=lambda f_: ((_prect[f_.GetReference()][2] - _prect[f_.GetReference()][0]) * (_prect[f_.GetReference()][3] - _prect[f_.GetReference()][1])))
for fp_ in _order:                                    # silkscreen references first (they matter for assembly)
    _place_text(fp_, fp_.Reference())
for fp_ in _order:                                    # then the fab-layer values (view only), on the body where they fit
    val = fp_.Value(); val.SetLayer(pcbnew.F_Fab if fp_.GetLayer() == pcbnew.F_Cu else pcbnew.B_Fab)
    if val.IsVisible():
        _place_text(fp_, val, centre_first=True)
if _unplaced:
    print("WARNING: reference labels placed with overlap:", _unplaced)

# ----------------------------------------------------------------------------- save (+ 2 oz stackup), refill zones
out = f"{PROJ}/{NAME}.kicad_pcb"
pcbnew.SaveBoard(out, board, True)
t = open(out, encoding="utf-8").read()
stack = '''(stackup
			(layer "F.SilkS" (type "Top Silk Screen"))
			(layer "F.Paste" (type "Top Solder Paste"))
			(layer "F.Mask" (type "Top Solder Mask") (thickness 0.01))
			(layer "F.Cu" (type "copper") (thickness 0.07))
			(layer "dielectric 1" (type "prepreg") (thickness 0.1) (material "FR4") (epsilon_r 4.4) (loss_tangent 0.02))
			(layer "In1.Cu" (type "copper") (thickness 0.0152))
			(layer "dielectric 2" (type "core") (thickness 0.5) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
			(layer "In2.Cu" (type "copper") (thickness 0.0152))
			(layer "dielectric 3" (type "prepreg") (thickness 0.2) (material "FR4") (epsilon_r 4.4) (loss_tangent 0.02))
			(layer "In3.Cu" (type "copper") (thickness 0.0152))
			(layer "dielectric 4" (type "core") (thickness 0.5) (material "FR4") (epsilon_r 4.6) (loss_tangent 0.02))
			(layer "In4.Cu" (type "copper") (thickness 0.0152))
			(layer "dielectric 5" (type "prepreg") (thickness 0.1) (material "FR4") (epsilon_r 4.4) (loss_tangent 0.02))
			(layer "B.Cu" (type "copper") (thickness 0.07))
			(layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.01))
			(layer "B.Paste" (type "Bottom Solder Paste"))
			(layer "B.SilkS" (type "Bottom Silk Screen"))
			(copper_finish "None")
			(dielectric_constraints no)
		)
		'''
if "(stackup" not in t:
    t = t.replace("(setup\n", "(setup\n\t\t" + stack, 1)
open(out, "w", encoding="utf-8").write(t)
if os.environ.get("NOFILL") is None:
    b2 = pcbnew.LoadBoard(out); pcbnew.ZONE_FILLER(b2).Fill(b2.Zones()); pcbnew.SaveBoard(out, b2, True)
import shutil; shutil.copy(out, f"{PROJ}/out/pre_autoroute.kicad_pcb")      # tools/autoroute.py starts from this snapshot
print("wrote", out, "footprints:", len(fps), "nets:", len(netinfo))

# board geometry for the enclosure script
feat = ("U1", "J1", "Card1", "BA1", "BB1", "BC1", "SLED1", "NP1", "J3", "J4", "K1", "PS1", "J5", "J6", "J7", "F1", "CD1", "SW1", "SW2", "RV1")
geo = {"board": {"w": W, "h": H, "corner_r": R_CORNER, "thickness": 1.6, "layers": LAYERS}, "hv_boundary_y": YB, "slots": SLOTS,
       "lv_edge": "y=0", "mains_edge": f"y={H}",
       "holes": {ref: {"x": POS[ref][0], "y": POS[ref][1], "d": 3.2} for ref in ("H1", "H2", "H3", "H4")},
       "features": {ref: {"x": POS[ref][0], "y": POS[ref][1], "rot": POS[ref][2]} for ref in feat},
       "edge_parts": {"usb_c": {"x": 66.0, "width": 9.0, "height": 3.3}, "microsd": {"x": 110.0, "width": 15.0, "height": 2.0},
                      "buttons": [{"x": x, "width": 3.2, "height": 1.6} for x in (76.5, 86.0, 95.5, 123.0, 132.0)],   # A B C, RST, BOOT
                      "antenna": {"x0": 40.0, "x1": 58.0, "overhang": 4.8, "plane_relief_y": 4.5}}}
json.dump(geo, open(f"{PROJ}/case/board_geometry.json", "w"), indent=2)

if "--no-check" not in sys.argv:
    os.makedirs(f"{PROJ}/out", exist_ok=True)
    r = subprocess.run([KICAD_CLI, "pcb", "drc", "--schematic-parity", "--severity-all", "--refill-zones", "--format", "json",
                        "-o", f"{PROJ}/out/drc.json", out], capture_output=True, text=True)
    print("drc:", r.returncode, (r.stdout + r.stderr).strip()[-300:])
    for f in os.listdir(PROJ):
        if f.endswith(".lck"): os.remove(f"{PROJ}/{f}")
