#!/usr/bin/env python3
"""ESP32-Relay-B enclosure LID as a SolidCraft design (port of the LID section of ../esp32_relay_b_case.py).

    python3 case/solidcraft/build_lid.py             # build, check against base, board and display, export
    python3 case/solidcraft/build_lid.py --no-board  # skip the board check
    python3 case/solidcraft/build_lid.py LIP_CLR=0.2 # what-if: override any parameter for one run

Needs base.sc (build_base.py) and oled.sc (build_oled.py) next to it. The lid is modelled where it sits on the base.

The lid: plate with a tab over the antenna blister, a lip that runs LIP_CLR inside the base's inner wall faces, four ears
with plain through holes (M3 x 10 button head screws sit on the ears, into the base's pilasters) whose hanging part stays EAR_CLR off the end wall and
EAR_Z_CLR off the pilaster top, four posts for the 1.3" OLED module (two take an M3 x 5, two carry a locating peg),
the display window, light-pipe holes over the status / RGB LEDs, vents over the PSU and relay. Body `Accent` is the
second colour: labels and symbols inlaid INLAY deep into the outer face.

What it does, in order:
  1. writes lid.json and builds lid.sc; checks bodies, bounding box, and that the inlay pockets equal the accents
  2. FIT CHECK, lid on base: exact interference, and the measured gap of each interface (lip, ear drops, display posts)
  3. BOARD CHECK: the board STEP on the standoffs against the lid and the display module
  4. only when every check passed: lid.step, lid.stl + lid_accent.stl (print orientation, registered to each other) and
     lid_2color.3mf (both bodies)

Differences from the Rhino lid: the two 1 mm notches in the lip beside the antenna blister are gone (the blister walls
they cleared no longer stand inside the cavity; the fit check confirms the lip is clear there), and the hanging part of
an ear ends on a flat face EAR_CLR off the end wall instead of following the wall's corner radius.
"""
import json, sys
from case_common import (GEO, EP, FT, BASE_PARAMS, FASTENER_PARAMS, OLED_PARAMS, LID_PARAMS, OVER, V, ev, EARS, OLED_SCREW_LEN, LID_SCREW_LEN, LID_SCREW_HEAD_D, LID_SCREW_HEAD_H, ISO7380_M3_LENGTHS,
                         Script, build, check_bbox, export, cleanup, run, run_script, board_insert_cmd, need, part_file, p)

BODY, ACC = "Lid", "Accent"
S = Script(BODY, BASE_PARAMS + FASTENER_PARAMS + OLED_PARAMS + LID_PARAMS)
box, cyl, fillet = S.box, S.cyl, S.fillet
ZC, ZT, ZP = "Z_CASE_TOP", "Z_LID_TOP", "OLED_ZP"
J = 0.1                                             # how far a feature under the plate runs into it, so the join is not face on face

# ----------------------------------------------------------------------------- design rules
_ox0, _ox1 = V["OLED_X"] - V["OLED_PCB_W"] / 2, V["OLED_X"] + V["OLED_PCB_W"] / 2          # module PCB, board coords
_oy0, _oy1 = V["OLED_EDGE_Y"], V["OLED_EDGE_Y"] + V["OLED_PCB_H"]
_lipx, _lipy = -V["GAP"] + V["LIP_CLR"] + V["LIP_T"], -V["GAP_IF"] + V["LIP_CLR"] + V["LIP_T"]   # lip inner faces, board coords
_ps1_y = FT["PS1"]["y"] - 11.2                      # IRM-10 body edge (pin 1 row is 11.2 mm inside the 25.4 mm body)
_ps1_gap = V["HEADROOM"] - 21.5 - (V["OLED_POST_H"] + V["OLED_PCB_T"])                     # PSU top -> back of the module PCB
_qw = (FT["J5"]["x"] + FT["J6"]["x"]) / 2
OLED_LIP_GAP = 0.5                                  # module PCB -> inner face of the lid lip, at least
assert V["LIP_DEPTH"] > V["LID_LIP"], "the lip does not reach below the base's rebate"
assert V["LIP_CLR"] < V["LIP_REBATE"], "LIP_CLR"
# lid screws: button heads on the ear's top face. The head must stay on the ear and keep a seat round the hole even with
# the screw pushed to one side of it, and the screw must be a length that is stocked.
LID_HEAD_SEAT = (LID_SCREW_HEAD_D - V["LID_SCREW_D"]) / 2 - (V["LID_SCREW_D"] - 3.0) / 2      # narrowest seat, screw hard over
assert LID_SCREW_LEN in ISO7380_M3_LENGTHS, "M3 x %g is not a standard button head length" % LID_SCREW_LEN
assert LID_HEAD_SEAT >= 0.3, "lid screw head: %.2f mm of seat left round the hole" % LID_HEAD_SEAT
assert V["EAR_R"] - LID_SCREW_HEAD_D / 2 - (V["LID_SCREW_D"] - 3.0) / 2 >= 0.5, "lid screw head reaches the rim of the ear"
assert V["EAR_OUT"] - V["LID_SCREW_D"] / 2 >= V["EAR_CLR"] + 0.8, "lid screw hole breaks out through the flat of the ear drop"
assert V["OLED_POST_H"] >= V["OLED_GLASS"] + 0.1, "OLED post height"
assert V["OLED_POST_H"] + V["WALL"] - V["OLED_PILOT_DEPTH"] >= 0.69, "OLED pilot hole breaks through the lid"
assert V["OLED_PILOT_DEPTH"] >= OLED_SCREW_LEN - V["OLED_PCB_T"] + 0.3, "OLED screw bottoms out in its pilot"
assert all(abs(V["OLED_X"] + s * V["OLED_HOLE_DX"] / 2 - _qw) > 11 for s in (-1, 1)), "inlaid label over an OLED pilot (thin skin)"
assert _ox0 >= -V["GAP"] + 0.2 and _oy0 >= -V["GAP_IF"] + 0.1, "OLED module hits a wall"
assert _oy1 <= _ps1_y - 0.3 or _ps1_gap >= V["OLED_BACK"] + 0.3, "OLED module hits the PSU (gap %.2f)" % _ps1_gap
assert _ox0 - _lipx >= OLED_LIP_GAP and _oy0 - _lipy >= OLED_LIP_GAP, "OLED PCB under the lid lip (x %.2f, y %.2f)" % (_ox0 - _lipx, _oy0 - _lipy)
assert V["OLED_X"] + 3.81 + 0.4 <= FT["J7"]["x"] - 1.5, "OLED header pins over the J7 pins"
# every display post stands free inside the lip, never on or under it
assert V["OLED_CX"] - V["OLED_HOLE_DX"] / 2 - V["OLED_POST_R"] >= V["LIPX0"] + V["LIP_T"] + 0.15, "OLED post touches the lid lip (end wall side)"
assert V["OLED_CY"] + V["OLED_HOLE_DY"] / 2 + V["OLED_POST_R"] <= V["LIPY1"] - V["LIP_T"] - 0.15, "OLED post touches the lid lip (interface side)"

# ----------------------------------------------------------------------------- plate, antenna tab, ears
box("Plate", "OX0", "OY0", ZC, "OX1", "OY1", ZT, "new")
fillet("PlateCorners", [(x, y, "Z_CASE_TOP + WALL/2") for x in ("OX0", "OX1") for y in ("OY0", "OY1")], "R_OUT")
box("AntennaTab", "AX0 - WALL_IF", "IY1 - 1", ZC, "AX1 + ANT_WALL_R", "IY1 + ANT_OVERHANG + WALL_IF", ZT, "join")
for i, (side, ex, ey) in enumerate(EARS):          # in the lid plane the ears merge with the plate
    cyl("Ear%d" % (i + 1), ex, ey, ZC, ZT, "EAR_R", "join")
    xa, xb = (ex, "OX0 + 2") if side < 0 else ("OX1 - 2", ex)
    box("EarWeb%d" % (i + 1), xa, ey + " - EAR_R", ZC, xb, ey + " + EAR_R", ZT, "join")

# ----------------------------------------------------------------------------- lip: a ring LIP_CLR inside the inner wall faces
box("LipOuter", "LIPX0", "LIPY0", "Z_CASE_TOP - LIP_DEPTH", "LIPX1", "LIPY1", "Z_CASE_TOP + %s" % J, "new", body="Lip")
fillet("LipCorners", [(x, y, "Z_CASE_TOP - LIP_DEPTH/2") for x in ("LIPX0", "LIPX1") for y in ("LIPY0", "LIPY1")], "R_OUT - WALL - LIP_CLR", body="Lip")
box("LipInner", "LIPX0 + LIP_T", "LIPY0 + LIP_T", "Z_CASE_TOP - LIP_DEPTH - 1", "LIPX1 - LIP_T", "LIPY1 - LIP_T", "Z_CASE_TOP + 1", "cut", body="Lip")
fillet("LipInnerCorners", [(x, y, "Z_CASE_TOP - LIP_DEPTH/2") for x in ("LIPX0 + LIP_T", "LIPX1 - LIP_T") for y in ("LIPY0 + LIP_T", "LIPY1 - LIP_T")], "LIP_R_IN", body="Lip")
S.combine("LipJoin", ["Lip"])

# ----------------------------------------------------------------------------- ear drops: below the lid plane, outside the end wall
for i, (side, ex, ey) in enumerate(EARS):
    b = "EarDrop%d" % (i + 1)
    z0 = "EAR_TOP + EAR_Z_CLR"
    cyl(b, ex, ey, z0, "Z_CASE_TOP + %s" % J, "EAR_R", "new", body=b)
    # the flat side toward the wall stops EAR_CLR short of it
    if side < 0:
        box(b + "Web", ex, ey + " - EAR_R", z0, "OX0 - EAR_CLR", ey + " + EAR_R", "Z_CASE_TOP + %s" % J, "join", body=b)
        box(b + "Trim", "OX0 - EAR_CLR", ey + " - EAR_R - 1", "EAR_TOP - 1", "OX0 + EAR_R", ey + " + EAR_R + 1", "Z_CASE_TOP + 1", "cut", body=b)
    else:
        box(b + "Web", "OX1 + EAR_CLR", ey + " - EAR_R", z0, ex, ey + " + EAR_R", "Z_CASE_TOP + %s" % J, "join", body=b)
        box(b + "Trim", "OX1 - EAR_R", ey + " - EAR_R - 1", "EAR_TOP - 1", "OX1 + EAR_CLR", ey + " + EAR_R + 1", "Z_CASE_TOP + 1", "cut", body=b)
    S.combine(b + "Join", [b])

# ----------------------------------------------------------------------------- OLED posts
# the module hangs under the lid, glass in the window: two screw posts on the header side (toward the interface wall),
# two peg posts on the other side; every post is cut flat where the glass sits beside it
POSTS = []
for sx, tag in ((-1, "a"), (1, "b")):
    hx = "OLED_CX + %d*OLED_HOLE_DX/2" % sx
    hy = "OLED_CY + OLED_HOLE_DY/2"                # header side, glass on the -Y side
    b = "PostScrew_" + tag
    cyl(b, hx, hy, ZP, "Z_CASE_TOP + %s" % J, "OLED_POST_R", "new", body=b)
    box(b + "Flat", hx + " - 6", hy + " - 6", "OLED_ZP - 1", hx + " + 6", hy + " - OLED_FLAT_POST", "Z_CASE_TOP + 1", "cut", body=b)
    S.combine(b + "Join", [b])
    hy = "OLED_CY - OLED_HOLE_DY/2"                # far side, glass on the +Y side
    b = "PostPeg_" + tag
    cyl(b, hx, hy, ZP, "Z_CASE_TOP + %s" % J, "OLED_PEG_POST_R", "new", body=b)
    box(b + "Flat", hx + " - 6", hy + " + OLED_FLAT_PEG", "OLED_ZP - 1", hx + " + 6", hy + " + 6", "Z_CASE_TOP + 1", "cut", body=b)
    cyl("Peg_" + tag, hx, hy, "OLED_ZP - OLED_PEG_H", "OLED_ZP + %s" % J, "OLED_PEG_D/2", "join", body=b)
    S.combine(b + "Join", [b])
    POSTS.append((hx, hy))
assert V["OLED_PEG_D"] / 2 <= V["OLED_FLAT_PEG"], "the peg stands over the flat of its post"

# ----------------------------------------------------------------------------- cuts
box("Window", "OLED_CX - OLED_WIN_W/2", "OLED_CY + OLED_WIN_DY - OLED_WIN_H/2", "Z_CASE_TOP - 1", "OLED_CX + OLED_WIN_W/2", "OLED_CY + OLED_WIN_DY + OLED_WIN_H/2", "Z_LID_TOP + 1", "cut")
for sx, tag in ((-1, "a"), (1, "b")):              # pilot holes for M3 x 5 in the header-side posts, from the post tip
    hx, hy = "OLED_CX + %d*OLED_HOLE_DX/2" % sx, "OLED_CY + OLED_HOLE_DY/2"
    cyl("Pilot_" + tag, hx, hy, "OLED_ZP - 1", "OLED_ZP + OLED_PILOT_DEPTH", "OLED_PILOT_D/2", "cut")
    cyl("PilotLead_" + tag, hx, hy, "OLED_ZP - 1", "OLED_ZP + OLED_LEAD_DEPTH", "OLED_LEAD_D/2", "cut")
for ref in ("SLED1", "NP1"):                       # light pipes over the status / RGB LEDs
    cyl("LED_" + ref, ref + "_X", ref + "_Y", "Z_CASE_TOP - 1", "Z_LID_TOP + 1", "LED_HOLE_D/2", "cut")
for i, (side, ex, ey) in enumerate(EARS):          # plain clearance hole: the button head sits on the ear's top face
    cyl("EarScrew%d" % (i + 1), ex, ey, "EAR_TOP - 1", "Z_LID_TOP + 1", "LID_SCREW_D/2", "cut")
N_VENT_SHORT = 0
for ref in ("PS1", "K1"):                          # vents over the PSU and the relay
    for i in range(-3, 4):
        vx = "%s_X + %d*VENT_PITCH" % (ref, i)
        vy0, vy1 = ref + "_Y - LID_VENT_L/2", ref + "_Y + LID_VENT_L/2"
        for (px, py) in POSTS:                     # a slot that would run into an OLED peg post stops short of it
            if abs(ev(vx) - ev(px)) < V["OLED_PEG_POST_R"] + V["VENT_W"] / 2 + 0.6 and ev(vy0) < ev(py) < ev(vy1) + V["OLED_PEG_POST_R"] + V["LID_VENT_GAP"]:
                if ev(py + " - OLED_PEG_POST_R - LID_VENT_GAP") < ev(vy1):
                    vy1 = py + " - OLED_PEG_POST_R - LID_VENT_GAP"; N_VENT_SHORT += 1
        box("Vent_%s_%d" % (ref, i + 4), vx + " - VENT_W/2", vy0, "Z_CASE_TOP - 1", vx + " + VENT_W/2", vy1, "Z_LID_TOP + 1", "cut")

# ----------------------------------------------------------------------------- accents: body `Accent`, inlaid in the outer face
# Everything is drawn in board coordinates (x, y as in KiCad) and mapped with Y = BH - y. The accent body is built
# whole, INLAY thick with its top in the lid's outer face, then cut out of the lid: pocket and inlay are the same solid.
ZA = "Z_LID_TOP - INLAY"
def Y(by): return "BH - %s" % by
# frame around the OLED window
WX0, WX1 = "OLED_CX - OLED_WIN_W/2", "OLED_CX + OLED_WIN_W/2"
WY0, WY1 = "OLED_CY + OLED_WIN_DY - OLED_WIN_H/2", "OLED_CY + OLED_WIN_DY + OLED_WIN_H/2"
box("AccFrame", WX0 + " - 2.4", WY0 + " - 2.4", ZA, WX1 + " + 2.4", WY1 + " + 2.4", ZT, "new", body=ACC)
fillet("AccFrameCorners", [(x, y, "Z_LID_TOP - INLAY/2") for x in (WX0 + " - 2.4", WX1 + " + 2.4") for y in (WY0 + " - 2.4", WY1 + " + 2.4")], 2.4, body=ACC)
box("AccFrameInner", WX0 + " - 1.0", WY0 + " - 1.0", "Z_LID_TOP - INLAY - 1", WX1 + " + 1.0", WY1 + " + 1.0", "Z_LID_TOP + 1", "cut", body=ACC)
fillet("AccFrameInnerCorners", [(x, y, "Z_LID_TOP - INLAY/2") for x in (WX0 + " - 1.0", WX1 + " + 1.0") for y in (WY0 + " - 1.0", WY1 + " + 1.0")], 1.0, body=ACC)
# mains strip: AC IN -> relay contact -> AC OUT
FY, LW = Y(71.0), 1.6
box("AccLineIn", 37.0, FY + " - %s" % (LW / 2), ZA, 62.0, FY + " + %s" % (LW / 2), ZT, "join", body=ACC)
cyl("AccDotIn", 62.0, FY, ZA, ZT, 1.6, "join", body=ACC)
cyl("AccDotOut", 78.0, FY, ZA, ZT, 1.6, "join", body=ACC)
box("AccLineOut", 78.0, FY + " - %s" % (LW / 2), ZA, 99.0, FY + " + %s" % (LW / 2), ZT, "join", body=ACC)
def bar_pts(x0, y0, x1, y1, w):
    dx, dy = x1 - x0, y1 - y0; L = (dx * dx + dy * dy) ** 0.5; nx, ny = -dy / L * w / 2, dx / L * w / 2
    return [(x0 + nx, y0 + ny), (x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny)]
fy = ev(FY); bx, by = 42.0, ev(Y(80.0))
POLYS = [bar_pts(62.0, fy, 75.5, fy + 5.5, LW),                                           # open relay contact
         [(98.5, fy + 2.8), (98.5, fy - 2.8), (104.5, fy)],                               # arrow head toward AC OUT
         [(bx + 1.2, by + 3.6), (bx - 2.2, by - 0.5), (bx - 0.2, by - 0.5), (bx - 1.2, by - 3.6), (bx + 2.2, by + 0.5), (bx + 0.2, by + 0.5)]]   # lightning bolt
S.cmd("sketch.create", plane="XY", offset=ZT, name="AccSymbolsSketch")
n = 0
for pts in POLYS:
    S.cmd("sketch.line", points=[[round(x, 4), round(y, 4)] for (x, y) in pts], closed=True)
    n += len(pts)
S.cmd("sketch.constraint.fix", entities=["l%d" % (k + 1) for k in range(n)])
S.cmd("sketch.finish")
S.cmd("solid.extrude", sketch="AccSymbolsSketch", distance="INLAY", direction="negative", operation="join", targets=[ACC], name="AccSymbols")
# labels: Arial bold, capital height h, centred on (x, y) in board coordinates; read from above
LABELS = [("QWIIC", "(QW_X0 + QW_X1)/2", 1.3, "LABEL_H"), ("USB", "USB_X", 1.3, "LABEL_H"), ("SD", "SD_X", 1.3, "LABEL_H"),
          ("A", "BTN1_X", 1.3, "LABEL_H"), ("B", "BTN2_X", 1.3, "LABEL_H"), ("C", "BTN3_X", 1.3, "LABEL_H"),
          ("RST", "BTN4_X - 1.2", 1.3, 3.0),      # narrower than LABEL_H so RST and BOOT do not run into each other
          ("BOOT", "BTN5_X + 1.0", 1.3, 2.7),
          ("AC IN", 21.0, 71.0, 6.0), ("AC OUT", 124.0, 71.0, 6.0), ("20 A MAX", 124.0, 79.0, "LABEL_H"), ("ESP32-RELAY-B", 73.0, 80.0, 4.5)]
S.cmd("sketch.create", plane="XY", offset=ZT, name="AccLabelsSketch")
for (text, x, by_, h) in LABELS:
    S.cmd("sketch.text", text=text, at=[str(x), "BH - %s - (%s)/2" % (by_, h)], height=str(h), font="Arial", bold=True, align="center")
S.cmd("sketch.finish")
S.cmd("solid.extrude", sketch="AccLabelsSketch", distance="INLAY", direction="negative", operation="join", targets=[ACC], name="AccLabels")
S.combine("InlayPockets", [ACC], op="cut", keep_tools=True)
S.cmd("appearance.assign", bodies=[BODY], color="#1c1c1e")
S.cmd("appearance.assign", bodies=[ACC], color="#ffd000")
PRINT_PT = [60.0, 25.0, V["Z_LID_TOP"]]
S.cmd("body.print_face", body=BODY, point=PRINT_PT)       # outer face down, lip and OLED posts up
I_POCKET = len(S.C) - 4                                    # the InlayPockets step

# ----------------------------------------------------------------------------- checks
def oled_matrix():
    return [1, 0, 0, V["OLED_CX"], 0, 1, 0, V["OLED_CY"], 0, 0, 1, V["OLED_ZP"]]

def pairs(reply, key, lid, others):
    """{other body: entry} of the pairs lid x other in an inspect reply's list."""
    out = {}
    for e in reply.get(key, []):
        a, b = e["a"], e["b"]
        if lid in (a, b) and (b if a == lid else a) in others:
            out[b if a == lid else a] = e
    return out

def fit_check(with_board):
    """The lid where it sits against the base, the display module and the board model.
    The lid plate on the wall tops and the display PCB on its posts are the contacts that are allowed."""
    # probes: pieces of the lid below the lid plane, one per interface, so each gap is measured on the built lid
    zc, e = V["Z_CASE_TOP"], 0.02
    def probe(name, boxes):
        cmds = []
        for k, (x0, y0, z0, x1, y1, z1, op) in enumerate(boxes):
            pr = {"length": x1 - x0, "width": y1 - y0, "height": z1 - z0, "corner": [x0, y0, z0], "operation": op, "name": "%s_%d" % (name, k)}
            if op == "new": pr["body_name"] = name
            else: pr["targets"] = [name]
            cmds.append({"command": "solid.box", "params": pr})
        cmds.append({"command": "solid.combine", "params": {"target": name, "tools": [BODY], "operation": "intersect", "keep_tools": True, "name": name + "_cut"}})
        return cmds
    li = V["LIP_T"] + 0.05
    ex0, ex1 = V["OX0"] - V["EAR_OUT"] - V["EAR_R"] - 1, V["OX1"] + V["EAR_OUT"] + V["EAR_R"] + 1
    px0 = max(V["OLED_CX"] - V["OLED_HOLE_DX"] / 2 - 4, V["LIPX0"] + li); px1 = V["OLED_CX"] + V["OLED_HOLE_DX"] / 2 + 4
    py0 = V["OLED_CY"] - V["OLED_HOLE_DY"] / 2 - 4; py1 = min(V["OLED_CY"] + V["OLED_HOLE_DY"] / 2 + 4, V["LIPY1"] - li)
    PROBES = {
        "ProbeLip": [(V["IX0"] - 1, V["IY0"] - 1, zc - V["LIP_DEPTH"] - 1, V["IX1"] + 1, V["IY1"] + 1, zc - e, "new"),
                     (V["LIPX0"] + li, V["LIPY0"] + li, zc - V["LIP_DEPTH"] - 2, V["LIPX1"] - li, V["LIPY1"] - li, zc, "cut")],
        "ProbeEars": [(ex0, V["OY0"] - 1, V["EAR_TOP"] - 1, V["OX0"], V["OY1"] + 1, zc - e, "new"),
                      (V["OX1"], V["OY0"] - 1, V["EAR_TOP"] - 1, ex1, V["OY1"] + 1, zc - e, "join")],
        # the top of the drops only: farther from the pilaster top than EAR_CLR, so this one measures the gap to the wall
        "ProbeEarsSide": [(ex0, V["OY0"] - 1, zc - 1.2, V["OX0"], V["OY1"] + 1, zc - e, "new"),
                          (V["OX1"], V["OY0"] - 1, zc - 1.2, ex1, V["OY1"] + 1, zc - e, "join")],
        "ProbePosts": [(px0, py0, V["OLED_ZP"] - V["OLED_PEG_H"] - 1, px1, py1, zc - e, "new")],
    }
    assert V["EAR_DROP"] - 1.2 > V["EAR_CLR"] + 0.2, "ProbeEarsSide would see the pilaster top"
    cmds = []
    for name, boxes in PROBES.items(): cmds += probe(name, boxes)
    i_base = len(cmds); cmds.append({"command": "component.insert_design", "params": {"path": part_file("base.sc"), "name": "Base"}})
    i_oled = len(cmds); cmds.append({"command": "component.insert_design", "params": {"path": part_file("oled.sc"), "name": "OLED", "matrix": oled_matrix()}})
    if with_board:
        i_pcb = len(cmds); cmds.append(board_insert_cmd())
    res = run_script(cmds, p("lid.sc"), "lidfit", save=p("_lidfit.sc"))
    base, oled = res[i_base]["bodies"], res[i_oled]["bodies"]
    assert len(base) == 1, "expected one base body: %s" % base
    probes = {name: [b for b in res[i_base - 1]["bodies"] if b == name or b.startswith(name + " (")] for name in PROBES}
    for name, bs in probes.items(): assert bs, "probe %s is empty: no lid there" % name
    allp = [b for bs in probes.values() for b in bs]
    oled_real = [b for b in oled if "Active" not in b and "Back" not in b]       # Back is an allowance, Active a marker
    back = [b for b in oled if "Back" in b]
    chk = [{"command": "inspect.interference", "params": {"bodies": [BODY], "against": base + oled_real}},
           {"command": "inspect.clearance", "params": {"bodies": allp, "against": base, "clearance": 5.0}},
           {"command": "inspect.clearance", "params": {"bodies": [BODY], "against": oled_real, "clearance": 1.0}},
           {"command": "inspect.clearance", "params": {"bodies": oled, "against": base, "clearance": 3.0}},
           {"command": "inspect.measure", "params": {"bodies": allp}}]
    if with_board:
        parts = res[i_pcb]["bodies"]
        pcb = [n for n in parts if n.endswith("_PCB")]
        assert len(pcb) == 1, "no board body in the STEP: %s" % pcb
        chk += [{"command": "inspect.interference", "params": {"bodies": [BODY] + oled, "against": parts}},
                {"command": "inspect.clearance", "params": {"bodies": [BODY], "against": parts, "clearance": 3.0}},
                {"command": "inspect.clearance", "params": {"bodies": oled, "against": parts, "clearance": 3.0}}]
    out = run_script(chk, p("_lidfit.sc"), "lidchk")
    cleanup("_lidfit.sc", "_lidfit.sc.bak")
    inter, clr_probe, clr_oled, clr_oled_base, meas = out[:5]

    # ---- lid on base
    print("Fit check, lid on base (exact solids):")
    bad = [(i["a"], i["b"], i.get("volume_mm3")) for i in inter.get("interferences", [])]
    unchecked = [u for r in out for u in r.get("unchecked", [])]
    print("  interferences lid x base, lid x display module: %d, unchecked pairs: %d" % (len(bad), len(unchecked)))
    for x in bad[:8]: print("  INTERFERES: %s x %s (%s mm3)" % x)
    for u in unchecked[:8]: print("  UNCHECKED: %s x %s: %s" % (u["a"], u["b"], u["reason"][:120]))
    assert not bad, "the lid interferes with the base or the display module"
    assert not unchecked, "pairs the kernel could not check"
    gap = {}
    for name, bs in probes.items():
        ds = [(n["distance_mm"], n["from"] if n["a"] in bs else n["to"]) for n in clr_probe.get("near", []) if n["a"] in bs or n["b"] in bs]
        ov = [o for o in clr_probe.get("overlaps", []) if o["a"] in bs or o["b"] in bs]
        assert not ov, "%s overlaps the base" % name
        assert ds, "%s: nothing of the base within 5 mm" % name
        gap[name] = min(ds)
    vol = {b["name"]: b["volume_mm3"] for b in meas["bodies"]}
    def line(label, name, need):
        d, at = gap[name]
        print("  %-44s min %.2f mm  (need %.2f; at board x %.1f y %.1f, %.1f mm under the lid; %d piece%s, %.0f mm3)" % (
            label, d, need, at[0], V["BH"] - at[1], V["Z_CASE_TOP"] - at[2], len(probes[name]), "" if len(probes[name]) == 1 else "s", sum(vol[b] for b in probes[name])))
    line("lip -> inner wall face", "ProbeLip", V["LIP_CLR"])
    line("ear drop -> pilaster top / wall (true gap)", "ProbeEars", V["EAR_Z_CLR"])
    line("ear drop -> end wall, sideways", "ProbeEarsSide", V["EAR_CLR"])
    line("display posts -> base", "ProbePosts", 1.0)
    assert gap["ProbeLip"][0] >= V["LIP_CLR"] - 0.02, "lip closer to the wall than LIP_CLR"
    assert gap["ProbeEarsSide"][0] >= V["EAR_CLR"] - 0.02, "ear closer to the end wall than EAR_CLR"
    assert gap["ProbeEars"][0] >= V["EAR_Z_CLR"] - 0.02, "ear closer to the pilaster than EAR_Z_CLR"
    assert gap["ProbePosts"][0] >= 1.0, "display post near the base"

    # ---- display module on its posts
    near = pairs(clr_oled, "near", BODY, oled_real)
    ov = pairs(clr_oled, "overlaps", BODY, oled_real)
    assert not ov, "display module overlaps the lid: %s" % list(ov)
    pcb_o = [b for b in oled if "PCB" in b]; glass = [b for b in oled if "Glass" in b]
    assert pcb_o[0] in near and near[pcb_o[0]]["distance_mm"] < 1e-3, "the display PCB does not sit on the lid posts"
    # the glass outline is nominal and drawn with its far edge on the flats of the peg posts, so glass x lid is a contact
    # sideways; the gap that matters is glass face -> lid underside, OLED_POST_H - OLED_GLASS (a design rule above)
    assert glass[0] in near, "the glass is more than 1 mm from the lid"
    print("Display module on the lid posts: no interference (%d solids)" % len(oled_real))
    print("  %-44s contact (as designed)" % "module PCB -> post tips")
    print("  %-44s %.2f mm sideways (glass edge on the peg-post flats), %.2f mm face -> lid underside" % (
        "glass -> lid", near[glass[0]]["distance_mm"], V["OLED_POST_H"] - V["OLED_GLASS"]))
    ob = [n["distance_mm"] for n in clr_oled_base.get("near", [])]
    assert not clr_oled_base.get("overlaps"), "display module overlaps the base"
    print("  %-44s %s" % ("module -> base", ("min %.2f mm" % min(ob)) if ob else "more than 3 mm"))
    assert not ob or min(ob) >= 0.3, "display module touches the base"

    # ---- board model
    if not with_board:
        print("BOARD CHECK SKIPPED (--no-board)"); return
    inter_b, clr_lid, clr_ob = out[5:8]
    bad = [(i["a"], i["b"], i.get("volume_mm3")) for i in inter_b.get("interferences", [])] + \
          [(o["a"], o["b"], o["volume_mm3"]) for r in (clr_lid, clr_ob) for o in r.get("overlaps", [])]
    print("Board check, %d board solids against the lid and the display module:" % len(parts))
    print("  interferences: %d" % len(bad))
    for x in bad[:8]: print("  INTERFERES: %s x %s (%s mm3)" % x)
    assert not bad, "the board model interferes with the lid or the display module"
    def tight(reply, mine):
        best = None
        for n in reply.get("near", []):
            part, at = (n["b"], n["to"]) if n["a"] in mine else (n["a"], n["from"])
            if best is None or n["distance_mm"] < best[0]: best = (n["distance_mm"], part, at)
        return best
    for label, reply, mine, need, msg in (("parts -> lid", clr_lid, [BODY], 1.0, "a part is closer than 1 mm to the lid"),
                                          ("parts -> display module (with %.1f mm behind its PCB)" % V["OLED_BACK"], clr_ob, oled, 0.3, "a part touches the display module")):
        t = tight(reply, mine)
        if t is None:
            print("  %-56s more than 3 mm" % label)
        else:
            print("  %-56s min %.2f mm  (%s, board x %.1f y %.1f, %.1f mm above the board)" % (label, t[0], t[1], t[2][0], V["BH"] - t[2][1], t[2][2] - V["Z_TOP"]))
            assert t[0] >= need, msg

def main():
    need("base.sc", "oled.sc")
    bodies = build(S, "lid", [BODY, ACC])
    b, a = bodies[BODY], bodies[ACC]
    check_bbox(b, [V["OX0"] - V["EAR_OUT"] - V["EAR_R"], V["OY0"], min(V["Z_CASE_TOP"] - V["LIP_DEPTH"], V["EAR_TOP"] + V["EAR_Z_CLR"], V["OLED_ZP"] - V["OLED_PEG_H"])],
               [V["OX1"] + V["EAR_OUT"] + V["EAR_R"], V["IY1"] + V["ANT_OVERHANG"] + V["WALL_IF"], V["Z_LID_TOP"]])
    assert abs(a["bbox"]["max"][2] - V["Z_LID_TOP"]) < 1e-3 and abs(a["bbox"]["min"][2] - (V["Z_LID_TOP"] - V["INLAY"])) < 1e-3, "accent is not in the outer face"
    print("LID built: %d features, %d faces, volume %.1f mm3, %.1f x %.1f x %.1f mm; accent %.1f mm3; %d vent slots shortened at the OLED posts" % (
        S.n_features(), b["faces"], b["volume_mm3"], b["bbox"]["max"][0] - b["bbox"]["min"][0], b["bbox"]["max"][1] - b["bbox"]["min"][1],
        b["bbox"]["max"][2] - b["bbox"]["min"][2], a["volume_mm3"], N_VENT_SHORT))
    # the inlay pockets are the accents: the lid without the pocket step is exactly one accent volume heavier
    pre = Script(BODY, [])
    pre.C = [c for k, c in enumerate(S.C) if k != I_POCKET]
    pre.write(p("_lidpre.json"))
    r = run(["eval", p("_lidpre.json"), "--json-out", p("_lidpre_m.json"), "--quiet"])
    assert r.returncode == 0, "lid without pockets failed to build\n" + r.stderr[-2000:]
    v0 = [x for x in json.load(open(p("_lidpre_m.json")))["bodies"] if x["name"] == BODY][0]["volume_mm3"]
    cleanup("_lidpre.json", "_lidpre_m.json")
    print("  inlay pockets %.1f mm3 = accents %.1f mm3" % (v0 - b["volume_mm3"], a["volume_mm3"]))
    assert abs((v0 - b["volume_mm3"]) - a["volume_mm3"]) < 0.01 * a["volume_mm3"], "lid inlay pockets do not match the accents"
    fit_check("--no-board" not in sys.argv)
    # screws
    under = V["EAR_DROP"] + V["WALL"]                           # head seat (lid top face) -> top of the base pilaster
    eng = LID_SCREW_LEN - under
    assert 3.0 <= eng <= V["INSERT_DEPTH"] - 0.3, "lid screw: engagement %.1f mm" % eng
    fits = [L for L in ISO7380_M3_LENGTHS if 3.0 <= L - under <= V["INSERT_DEPTH"] - 0.3]
    print("  lid   M3 x %d button head (ISO 7380-1): %.1f mm under the head, %.1f mm in the insert, head %.2f mm proud of the lid, %.2f mm of seat at worst" % (
        LID_SCREW_LEN, under, eng, LID_SCREW_HEAD_H, LID_HEAD_SEAT))
    print("        standard lengths that fit: %s" % ", ".join("M3 x %d (%.1f mm in the insert)" % (L, L - under) for L in fits))
    print("  oled  M3 x %d: %.1f mm PCB under the head, %.1f mm self-threaded into a %.1f mm pilot (%.1f deep, %.1f mm of lid left)" % (
        OLED_SCREW_LEN, V["OLED_PCB_T"], OLED_SCREW_LEN - V["OLED_PCB_T"], V["OLED_PILOT_D"], V["OLED_PILOT_DEPTH"], V["OLED_POST_H"] + V["WALL"] - V["OLED_PILOT_DEPTH"]))
    print("  display PCB inside the lid lip: %.2f mm (end wall side), %.2f mm (interface wall side); PSU %.1f mm under the module PCB" % (_ox0 - _lipx, _oy0 - _lipy, _ps1_gap))
    half = (V["OX1"] - V["OX0"]) / 2
    print("Tolerance budget along the length (half span %.0f mm; the first printed lid was 0.3 %% short):" % half)
    for name, c, d in (("lip -> inner wall", V["LIP_CLR"], "long"), ("ear drop -> end wall", V["EAR_CLR"], "short"),
                       ("lid screw in its hole", (V["LID_SCREW_D"] - 3.0) / 2, "short or long")):
        print("  %-28s %.2f mm per end -> lid may be %.2f %% %s" % (name, c, 100 * c / half, d))
    assert V["EAR_CLR"] / half >= 0.005 and (V["LID_SCREW_D"] - 3.0) / 2 / half >= 0.005, "less than 0.5 % shrink allowance"
    if OVER:
        cleanup("lid.json", "lid.sc")
        print("what-if run with %s: all checks passed, nothing written" % ", ".join("%s=%s" % kv for kv in OVER.items())); return
    export("lid", ["lid.step"])
    # print orientation: both bodies turned over together (outer face on Z = 0), so the two STLs load as one object
    flip = [1, 0, 0, 0, 0, -1, 0, V["OY0"] + V["OY1"], 0, 0, -1, V["Z_LID_TOP"]]
    run_script([{"command": "solid.move", "params": {"bodies": [BODY, ACC], "matrix": flip}},
                {"command": "file.export_stl", "params": {"path": p("lid.stl"), "bodies": [BODY], "quality": "fine"}},
                {"command": "file.export_stl", "params": {"path": p("lid_accent.stl"), "bodies": [ACC], "quality": "fine"}},
                {"command": "file.export_3mf", "params": {"path": p("lid_2color.3mf"), "bodies": [BODY, ACC], "quality": "fine"}}], p("lid.sc"), "lidstl")
    print("written: case/solidcraft/lid.sc, lid.step, lid.stl + lid_accent.stl (outer face down, same placement: load both as one")
    print("         object, accent = second filament), lid_2color.3mf (both bodies)")

if __name__ == "__main__":
    main()
