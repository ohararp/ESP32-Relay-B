#!/usr/bin/env python3
"""ESP32-Relay-B enclosure BASE as a SolidCraft design (port of the BASE section of ../esp32_relay_b_case.py).

    python3 case/solidcraft/build_base.py            # build, check against the board, export
    python3 case/solidcraft/build_base.py --no-board # build and export without the board check
    python3 case/solidcraft/build_base.py HEADROOM=30 # what-if: override any parameter for one run

Needs solidcraft-cli on PATH (SolidCraft 0.56+). No Rhino. Reads ../board_geometry.json and ../../out/ESP32-Relay-B.step.

What it does, in order:
  1. turns the parameters in case_common.py + board_geometry.json into a SolidCraft command script (base.json): every dimension
     is a named SolidCraft parameter, every feature position an expression of them, so base.sc stays editable in the app
  2. design-rule asserts (the ones the Rhino script had inline)
  3. builds base.sc with solidcraft-cli and checks volume / bounding box / closed body
  4. BUTTON FLEXURES: the five "diving board" tongues in the interface wall, measured on the built base (slots open and to
     width, tongue and pad thickness), with the wall left round them and the bending strain at full travel
  5. BOARD CHECK: the board STEP (262 solids) placed on the standoffs, exact interference + clearance against the base,
     and the gap from each button pad to its switch plunger
  6. only when every check passed: writes base.step and base.stl (floor down, as it prints)

Coordinates as in the Rhino script: X along the board (AC in at X-), Y across (interface edge at Y+), Z up, the board's
KiCad origin corner at (0, BH): X = x, Y = BH - y.
"""
import json, math, os, sys
from case_common import (GEO, EP, FT, BOARD_STEP, BASE_PARAMS, OVER as _over, V, ev, EARS, BOSSES, Script, run, p, run_script,
                         BTN_TRAVEL, BTN_FORCE, PETG_E)

# The parameters live in case_common.py (BASE_PARAMS), shared with the lid, clamp bar and assembly builds.
# ----------------------------------------------------------------------------- design rules (were inline asserts in Rhino)
assert V["AX1"] + V["ANT_WALL_R"] <= V["USB_X"] - V["USB_W"] / 2, "antenna blister wall runs into the USB-C opening"
assert V["CLAMP_SCREW_SPACING"] / 2 - V["POST_R"] >= V["CORD_OD"] / 2 + 0.2, "clamp posts cut into the cord channel"
for (_s, _ex, ey) in EARS:
    for jy in ("J3_Y", "J4_Y"):
        assert abs(ev(ey) - V[jy]) >= V["CLAMP_W"] / 2 + V["EAR_R"] + 1.0, "lid ear runs into a cord boss"

# ----------------------------------------------------------------------------- button flexures ("diving boards")
# One tongue per side switch in the interface wall. It leans 45 deg (root low and toward X+, tip at the plunger) so every
# slot edge is a 45 deg overhang at worst and the base still prints floor down without support; bending then loads the
# layers half in tension, half in shear instead of pulling them straight apart as an upright tongue would.
# Tongue coordinates: s along the tongue from the plunger centre toward the tip, n across it.
N_BTN = len(EP["buttons"])
_C45 = math.sqrt(0.5)
BTN_ZC = V["Z_TOP"] + V["BTN_Z"]
def flex_xz(i, s, n):
    """World (x, z) of tongue point (s, n) of button i (0-based)."""
    return (V["BTN%d_X" % (i + 1)] + (n - s) * _C45, BTN_ZC + (s + n) * _C45)
_W, _G, _LB = V["BTN_BEAM_W"], V["BTN_SLOT"], V["BTN_BEAM_L"]
_S1 = V["BTN_PAD_TIP"]                                   # tongue tip
_S0 = -_LB - V["BTN_ROOT"]                               # end of the thinned zone, past the root
_NO = _W / 2 + _G                                        # outer edge of the slots
_RC = [(-_LB, sg * (_W / 2 + _G / 2)) for sg in (-1, 1)] # relief hole centres at the slot ends
def flex_rect(i, s0, s1, n0, n1):
    return [flex_xz(i, s, n) for (s, n) in ((s0, n0), (s1, n0), (s1, n1), (s0, n1))]
def flex_u(i):
    """The U-shaped slot round the tongue."""
    return [flex_xz(i, s, n) for (s, n) in ((-_LB, -_NO), (_S1 + _G, -_NO), (_S1 + _G, _NO), (-_LB, _NO),
                                             (-_LB, _W / 2), (_S1, _W / 2), (_S1, -_W / 2), (-_LB, -_W / 2))]
def _seg_d(p, a, b):
    ax, ay = b[0] - a[0], b[1] - a[1]; t = max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / (ax * ax + ay * ay)))
    return math.hypot(p[0] - a[0] - t * ax, p[1] - a[1] - t * ay)
def _inside(p, poly):                                    # convex polygon, either winding
    sg = [(poly[(k + 1) % len(poly)][0] - q[0]) * (p[1] - q[1]) - (poly[(k + 1) % len(poly)][1] - q[1]) * (p[0] - q[0]) for k, q in enumerate(poly)]
    return all(v >= 0 for v in sg) or all(v <= 0 for v in sg)
def poly_gap(A, B):
    """Distance between two convex polygons that do not cross (0 when a corner of one lies in the other)."""
    if any(_inside(q, B) for q in A) or any(_inside(q, A) for q in B): return 0.0
    return min(min(_seg_d(q, B[k], B[(k + 1) % len(B)]) for q in A for k in range(len(B))),
               min(_seg_d(q, A[k], A[(k + 1) % len(A)]) for q in B for k in range(len(A))))
def flex_cut(i):
    """Everything cut for button i, as convex pieces in the wall plane: the thinned zone with its slots, the relief holes."""
    r = V["BTN_RELIEF_D"] / 2
    return [flex_rect(i, _S0, _S1 + _G, -_NO, _NO)] + [flex_rect(i, cs - r, cs + r, cn - r, cn + r) for (cs, cn) in _RC]
def _wall_rect(x0, x1, z0, z1): return [(ev(x0), ev(z0)), (ev(x1), ev(z0)), (ev(x1), ev(z1)), (ev(x0), ev(z1))]
WALL_OPENINGS = {"USB-C": _wall_rect("USB_X - USB_W/2", "USB_X + USB_W/2", "Z_TOP + USB_Z - USB_H/2", "Z_TOP + USB_Z + USB_H/2"),
                 "microSD": _wall_rect("SD_X - SD_W/2", "SD_X + SD_W/2", "Z_TOP + SD_Z - SD_H/2", "Z_TOP + SD_Z + SD_H/2"),
                 "microSD notch": _wall_rect("SD_X - SD_NOTCH_W/2", "SD_X + SD_NOTCH_W/2", "Z_TOP + SD_Z + SD_H/2", "Z_TOP + SD_Z + SD_H/2 + SD_NOTCH_H"),
                 "Qwiic": _wall_rect("QW_X0 - QW_W/2", "QW_X1 + QW_W/2", "Z_TOP + QW_Z - QW_H/2", "Z_TOP + QW_Z + QW_H/2"),
                 "antenna blister": _wall_rect("AX0 - WALL_IF", "AX1 + ANT_WALL_R", 0, "Z_CASE_TOP")}
BTN_LAND = 0.7                                           # least wall left between a flexure and anything else cut in the wall
BTN_PAD_MARGIN = 0.2                                     # pad beyond the plunger face, all round
BTN_STRAIN_MAX = 0.010                                   # bending strain at the root at full travel
BTN_PAD_T = V["WALL_IF"] - (V["BTN_TIP"] - V["GAP_IF"] + V["BTN_GAP"])       # what is left of the wall at the pad
BTN_DEFL = V["BTN_GAP"] + BTN_TRAVEL                     # pad travel at the plunger to close the switch
BTN_STRAIN = 1.5 * V["BTN_BEAM_T"] * BTN_DEFL / _LB ** 2
BTN_K = PETG_E * _W * V["BTN_BEAM_T"] ** 3 / (4 * _LB ** 3)                  # N/mm at the plunger
def flex_rules():
    lands = {}
    for i in range(N_BTN):
        cut = flex_cut(i)
        assert min(z for poly in cut for (_x, z) in poly) >= V["WALL"] + 0.5, "button %d: the flexure runs into the floor" % (i + 1)
        assert max(z for poly in cut for (_x, z) in poly) <= V["Z_CASE_TOP"] - V["LID_LIP"] - 2.0, "button %d: the flexure runs into the lid lip" % (i + 1)
        assert max(x for poly in cut for (x, _z) in poly) <= V["IX1"] - (V["R_OUT"] - V["WALL"]) - 1.0, "button %d: the flexure runs into the case corner" % (i + 1)
        others = dict(WALL_OPENINGS)
        for j in range(N_BTN):
            if j != i: others["button %d" % (j + 1)] = None
        for name, poly in others.items():
            d = min(poly_gap(a, b) for a in cut for b in ([poly] if poly else flex_cut(int(name.split()[1]) - 1)))
            k = "between tongues" if poly is None else "tongue -> " + name
            if k not in lands or d < lands[k][0]: lands[k] = (d, i + 1)
        # the pad over the plunger face (a rectangle, seen along the tongue and across it)
        bw, bh = EP["buttons"][i]["width"], EP["buttons"][i]["height"]
        reach = (bw + bh) / 2 * _C45
        assert _W / 2 - reach >= BTN_PAD_MARGIN - 1e-9 and min(V["BTN_PAD_TIP"], V["BTN_PAD_L"]) - reach >= BTN_PAD_MARGIN - 1e-9, \
            "button %d: the pad does not cover the plunger face by %.1f mm" % (i + 1, BTN_PAD_MARGIN)
    assert V["BTN_TIP"] - V["GAP_IF"] + V["BTN_GAP"] > 0, "the plunger stops short of the wall: the pad would have to stand proud of the inner face"
    assert BTN_PAD_T >= V["BTN_BEAM_T"], "the pad is thinner than the tongue"
    # the plunger stands 0.85 mm proud of the switch housing (sliced from the board STEP): the pad must not reach the housing first
    assert BTN_TRAVEL <= V["BTN_TIP"] - 0.05 - 0.2, "the pad meets the switch housing before the switch closes"
    assert V["BTN_RELIEF_D"] > V["BTN_SLOT"] and V["BTN_ROOT"] >= V["BTN_RELIEF_D"] / 2, "relief holes: smaller than the slot, or outside the thinned zone"
    assert V["BTN_SLOT"] >= 0.45, "a slot under 0.45 mm welds shut on a 0.4 mm nozzle"
    assert BTN_STRAIN <= BTN_STRAIN_MAX, "button tongue: %.2f %% bending strain at the root, over %.1f %%" % (BTN_STRAIN * 100, BTN_STRAIN_MAX * 100)
    for k, (d, i) in lands.items():
        assert d >= BTN_LAND - 1e-9, "%s: %.2f mm of wall left at button %d, under %.1f" % (k, d, i, BTN_LAND)
    return lands
BTN_LANDS = flex_rules()

# ----------------------------------------------------------------------------- command script
BODY = "Base"
S = Script(BODY, BASE_PARAMS)
C, box, cyl, fillet = S.C, S.box, S.cyl, S.fillet

# tray: rounded outer block, cavity, rounded inner corners
box("Outer", "OX0", "OY0", 0, "OX1", "OY1", "Z_CASE_TOP", "new")
fillet("OuterCorners", [(x, y, "Z_CASE_TOP/2") for x in ("OX0", "OX1") for y in ("OY0", "OY1")], "R_OUT")
box("Cavity", "IX0", "IY0", "WALL", "IX1", "IY1", "Z_CASE_TOP + 1", "cut")
fillet("InnerCorners", [(x, y, "(WALL + Z_CASE_TOP)/2") for x in ("IX0", "IX1") for y in ("IY0", "IY1")], "R_OUT - WALL")

# antenna blister: the interface wall pushed out where the WROOM antenna overhangs the board edge (walls start AT the
# inner wall face, never inside the cavity)
box("Blister", "AX0 - WALL_IF", "IY1", 0, "AX1 + ANT_WALL_R", "IY1 + ANT_OVERHANG + WALL_IF", "Z_CASE_TOP", "join")
# standoffs (M3 heat-set inserts; the board is screwed down inside the case)
for h in ("H1", "H2", "H3", "H4"):
    cyl("Standoff_" + h, h + "_X", h + "_Y", "WALL - 0.1", "Z_BOARD", "STANDOFF_R", "join")
# barrier rib on the floor under the HV/LV slot line
box("BarrierRib", "IX0 - 0.1", "HVB_Y - RIB_T/2", "WALL - 0.1", "IX1 + 0.1", "HVB_Y + RIB_T/2", "Z_BOARD - RIB_CLEAR", "join")
# strain-relief bosses OUTSIDE the end walls: block up to the cord axis, two insert posts that locate the clamp bar
for (ref, side, jy, x0, x1) in BOSSES:
    box("Boss_" + ref, x0, jy + " - CLAMP_W/2", 0, x1, jy + " + CLAMP_W/2", "CORD_CZ", "join")
    for s, tag in ((-1, "a"), (1, "b")):
        cyl("Post_%s%s" % (ref, tag), "((%s) + (%s))/2" % (x0, x1), "%s + %d*CLAMP_SCREW_SPACING/2" % (jy, s), 0, "CORD_CZ + POST_H", "POST_R", "join")
# lid ears: pilasters outside the end walls near the corners, heat-set insert in the top (lid screws never pass the board)
for i, (side, ex, ey) in enumerate(EARS):
    cyl("Ear%d" % (i + 1), ex, ey, 0, "EAR_TOP", "EAR_R", "join")
    xa, xb = (ex, "OX0 + 2") if side < 0 else ("OX1 - 2", ex)
    box("EarWeb%d" % (i + 1), xa, ey + " - EAR_R", 0, xb, ey + " + EAR_R", "EAR_TOP", "join")

# ---- cuts
box("BlisterPocket", "AX0", "IY1 - 1", "WALL", "AX1", "IY1 + ANT_OVERHANG", "Z_CASE_TOP + 1", "cut")
for h in ("H1", "H2", "H3", "H4"):
    cyl("Insert_" + h, h + "_X", h + "_Y", "Z_BOARD - INSERT_DEPTH", "Z_BOARD + 1", "INSERT_D/2", "cut")
for i, (side, ex, ey) in enumerate(EARS):
    cyl("EarInsert%d" % (i + 1), ex, ey, "EAR_TOP - INSERT_DEPTH", "Z_CASE_TOP + 1", "INSERT_D/2", "cut")
for (ref, side, jy, x0, x1) in BOSSES:
    # round bore through the boss and the wall; the half-channel open to the top exists only over the boss
    xa, xb = ("(%s) - 1" % x0, "IX0 + 1") if side < 0 else ("IX1 - 1", "(%s) + 1" % x1)
    cyl("CordBore_" + ref, jy, "CORD_CZ", xa, xb, "CORD_OD/2 + 0.2", "cut", axis="X")
    box("CordChannel_" + ref, "(%s) - 1" % x0, jy + " - CORD_OD/2 - 0.2", "CORD_CZ", "(%s) + 1" % x1, jy + " + CORD_OD/2 + 0.2", "CORD_CZ + 20", "cut")
    for s, tag in ((-1, "a"), (1, "b")):
        cyl("PostInsert_%s%s" % (ref, tag), "((%s) + (%s))/2" % (x0, x1), "%s + %d*CLAMP_SCREW_SPACING/2" % (jy, s),
            "CORD_CZ + POST_H - INSERT_DEPTH", "CORD_CZ + POST_H + 1", "INSERT_D/2", "cut")
# interface wall openings (Y+)
box("USB", "USB_X - USB_W/2", "IY1 - 1", "Z_TOP + USB_Z - USB_H/2", "USB_X + USB_W/2", "OY1 + 1", "Z_TOP + USB_Z + USB_H/2", "cut")
box("SDSlot", "SD_X - SD_W/2", "IY1 - 1", "Z_TOP + SD_Z - SD_H/2", "SD_X + SD_W/2", "OY1 + 1", "Z_TOP + SD_Z + SD_H/2", "cut")
box("SDNotch", "SD_X - SD_NOTCH_W/2", "IY1 - 1", "Z_TOP + SD_Z + SD_H/2 - 0.1", "SD_X + SD_NOTCH_W/2", "OY1 + 1", "Z_TOP + SD_Z + SD_H/2 + SD_NOTCH_H", "cut")
# buttons: the tongues. Sketches on the inner wall face (0.2 mm inside it: clear of the H2 standoff), fixed outlines whose
# positions come from the BTNn_X / BTN_* values above; the depths are expressions.
def wall_sketch(name, polys, distance):
    S.cmd("sketch.create", plane="XZ", offset="IY1 - 0.2", name=name + "Sketch")
    n = 0
    for pts in polys:
        S.cmd("sketch.line", points=[[round(x, 4), round(-z, 4)] for (x, z) in pts], closed=True)      # sketch y = -Z on this plane
        n += len(pts)
    S.cmd("sketch.constraint.fix", entities=["l%d" % (k + 1) for k in range(n)])
    S.cmd("sketch.finish")
    S.cmd("solid.extrude", sketch=name + "Sketch", distance=distance, direction="positive", operation="cut", targets=[BODY], name=name)
wall_sketch("BtnPadPocket", [flex_rect(i, _S0, _S1 + _G, -_NO, _NO) for i in range(N_BTN)], "0.2 + BTN_TIP - GAP_IF + BTN_GAP")
wall_sketch("BtnBeamPocket", [flex_rect(i, _S0, -V["BTN_PAD_L"], -_NO, _NO) for i in range(N_BTN)], "0.2 + WALL_IF - BTN_BEAM_T")
wall_sketch("BtnSlots", [flex_u(i) for i in range(N_BTN)], "WALL_IF + 1.2")
for i in range(N_BTN):
    for (cs, cn), tag in zip(_RC, "ab"):
        rx, rz = flex_xz(i, cs, cn)
        cyl("BtnRelief%d%s" % (i + 1, tag), round(rx, 4), round(rz, 4), "IY1 - 0.2", "OY1 + 1", "BTN_RELIEF_D/2", "cut", axis="Y")
box("Qwiic", "QW_X0 - QW_W/2", "IY1 - 1", "Z_TOP + QW_Z - QW_H/2", "QW_X1 + QW_W/2", "OY1 + 1", "Z_TOP + QW_Z + QW_H/2", "cut")
# vents in the mains wall (Y-) over the PSU and relay
for ref in ("PS1", "K1"):
    for i in range(-2, 3):
        vx = "%s_X + %d*VENT_PITCH" % (ref, i)
        box("Vent_%s_%d" % (ref, i + 3), vx + " - VENT_W/2", "OY0 - 1", "Z_TOP + VENT_Z", vx + " + VENT_W/2", "IY0 + 1", "Z_TOP + VENT_Z + VENT_L", "cut")
# lid lip rebate round the top inner edge: a rounded block (its inside is the cavity, already empty)
box("LipTool", "IX0 - LIP_REBATE", "IY0 - LIP_REBATE", "Z_CASE_TOP - LID_LIP", "IX1 + LIP_REBATE", "IY1 + LIP_REBATE", "Z_CASE_TOP + 1", "new", body="LipTool")
fillet("LipToolCorners", [(x, y, "Z_CASE_TOP") for x in ("IX0 - LIP_REBATE", "IX1 + LIP_REBATE") for y in ("IY0 - LIP_REBATE", "IY1 + LIP_REBATE")],
       "R_OUT - LIP_REBATE", body="LipTool")
C.append({"command": "solid.combine", "params": {"target": BODY, "tools": ["LipTool"], "operation": "cut", "name": "LipRebate"}})
C.append({"command": "appearance.assign", "params": {"bodies": [BODY], "color": "#1c1c1e"}})
C.append({"command": "body.print_face", "params": {"body": BODY, "point": [V["BW"] / 2, V["BH"] / 2 + 10, 0]}})

# ----------------------------------------------------------------------------- run
def main():
    json.dump({"commands": C}, open(p("base.json"), "w"), indent=1)
    n_feat = sum(1 for c in C if c["command"].startswith("solid."))
    r = run(["run", p("base.json"), "--save", p("base.sc"), "--json-out", p("base_measure.json"), "--quiet"])
    if r.returncode != 0:
        sys.exit("BUILD FAILED\n" + r.stderr[-3000:])
    m = json.load(open(p("base_measure.json")))
    for f in ("base_measure.json", "base.sc.bak"):
        if os.path.exists(p(f)): os.remove(p(f))
    bodies = {b["name"]: b for b in m["bodies"]}
    assert list(bodies) == [BODY], "expected one body, got %s" % list(bodies)
    b = bodies[BODY]
    assert b["closed"], "the base is not a closed solid"
    exp_min = [V["OX0"] - V["CLAMP_LEN"], V["OY0"], 0.0]
    exp_max = [V["OX1"] + V["CLAMP_LEN"], V["IY1"] + V["ANT_OVERHANG"] + V["WALL_IF"], V["Z_CASE_TOP"]]
    for k in range(3):
        assert abs(b["bbox"]["min"][k] - exp_min[k]) < 1e-3 and abs(b["bbox"]["max"][k] - exp_max[k]) < 1e-3, "bounding box is off: %s" % b["bbox"]
    print("BASE built: %d features, %d faces, volume %.1f mm3, %.1f x %.1f x %.1f mm" % (
        n_feat, b["faces"], b["volume_mm3"], exp_max[0] - exp_min[0], exp_max[1] - exp_min[1], exp_max[2]))
    flex_check()
    if "--no-board" not in sys.argv:
        board_check()
    if _over:                                    # a what-if run never touches base.sc / base.step / base.stl
        for f in ("base.json", "base.sc"):
            if os.path.exists(p(f)): os.remove(p(f))
        print("what-if run with %s: all checks passed, nothing written" % ", ".join("%s=%s" % kv for kv in _over.items()))
        return
    r = run(["run", "--in", p("base.sc"), "--out", p("base.step"), "--out", p("base.stl"), "--quality", "fine", "--quiet"])
    if r.returncode != 0:
        sys.exit("EXPORT FAILED\n" + r.stderr[-3000:])
    print("written: case/solidcraft/base.sc, base.step, base.stl (floor down, PETG or ABS, no supports)")

def flex_check():
    """The button tongues as built: every slot open and as wide as drawn, the tongue and pad as thick as drawn.
    Probes are pins through the wall: thin ones on the slot centre lines, thicker ones through the tongue and the pad."""
    y0, y1, rs, rt = V["IY1"] - 0.15, V["OY1"] + 1.5, 0.1, 0.5      # barely into the cavity: the H2 standoff is 0.8 mm behind the wall
    cmds, slot, thick = [], {}, {}
    def pin(name, s, n, r, i):
        x, z = flex_xz(i, s, n)
        cmds.append({"command": "solid.cylinder", "params": {"radius": r, "height": y1 - y0, "base": [x, y0, z], "axis": "Y", "operation": "new", "body_name": name, "name": name}})
    for i in range(N_BTN):
        nm = _W / 2 + _G / 2
        for tag, (s, n) in (("under", ((_S1 - _LB) / 2, -nm)), ("over", ((_S1 - _LB) / 2, nm)), ("tip", (_S1 + _G / 2, 0.0)), ("under_root", (-_LB + 1.0, -nm)), ("over_root", (-_LB + 1.0, nm))):
            slot["PS%d_%s" % (i + 1, tag)] = i; pin("PS%d_%s" % (i + 1, tag), s, n, rs, i)
        for tag, s in (("beam", -(_LB + V["BTN_PAD_L"]) / 2), ("root", -_LB - V["BTN_ROOT"] / 2), ("pad", 0.0)):
            thick["PT%d_%s" % (i + 1, tag)] = i; pin("PT%d_%s" % (i + 1, tag), s, 0.0, rt, i)
    cmds += [{"command": "inspect.interference", "params": {"bodies": [BODY], "against": list(slot) + list(thick)}},
             {"command": "inspect.clearance", "params": {"bodies": [BODY], "against": list(slot), "clearance": 1.0}}]
    inter, clr = run_script(cmds, p("base.sc"), "flex")[-2:]
    unchecked = inter.get("unchecked", []) + clr.get("unchecked", [])
    assert not unchecked, "button probes the kernel could not check: %s" % unchecked[:3]
    vol = {}
    for e in inter.get("interferences", []) + clr.get("overlaps", []):
        vol[e["b"] if e["a"] == BODY else e["a"]] = e.get("volume_mm3")
    gap = {}
    for e in clr.get("near", []):
        gap[e["b"] if e["a"] == BODY else e["a"]] = e["distance_mm"]
    closed = [n for n in slot if n in vol]
    assert not closed, "button slots that are not open: %s" % closed
    assert all(n in gap for n in slot), "button slot probes with nothing near: %s" % [n for n in slot if n not in gap]
    w = {n: 2 * (gap[n] + rs) for n in slot}
    t = {n: vol[n] / (math.pi * rt * rt) if n in vol and vol[n] else 0.0 for n in thick}
    print("Button flexures, %d tongues measured on the built base:" % N_BTN)
    print("  %-72s %.2f .. %.2f mm  (drawn %.2f)" % ("slot width, 5 places per tongue", min(w.values()), max(w.values()), _G))
    for tag, want in (("beam", V["BTN_BEAM_T"]), ("root", V["BTN_BEAM_T"]), ("pad", BTN_PAD_T)):
        ts = [t[n] for n in thick if n.endswith(tag)]
        print("  %-72s %.2f .. %.2f mm  (drawn %.2f)" % ("wall left at the tongue %s" % {"beam": "(mid length)", "root": "root, past the slot ends", "pad": "pad, over the plunger"}[tag], min(ts), max(ts), want))
        assert all(abs(x - want) < 0.02 for x in ts), "tongue %s thickness is off: %s" % (tag, ts)
    assert all(abs(x - _G) < 0.02 for x in w.values()), "a button slot is not %.2f mm wide: %s" % (_G, w)
    for k in sorted(BTN_LANDS):
        print("  %-72s min %.2f mm  (button %d, need %.1f)" % ("wall left, " + k, BTN_LANDS[k][0], BTN_LANDS[k][1], BTN_LAND))
    print("  %-72s %.2f mm at the plunger (%.2f gap + %.2f travel, the travel assumed)" % ("pad travel to close the switch", BTN_DEFL, V["BTN_GAP"], BTN_TRAVEL))
    print("  %-72s %.2f %% at the root (limit %.1f %%), %.1f N/mm: %.1f N for the tongue + %.1f N for the switch" % (
        "bending strain / stiffness (PETG, E %.0f MPa)" % PETG_E, BTN_STRAIN * 100, BTN_STRAIN_MAX * 100, BTN_K, BTN_K * BTN_DEFL, BTN_FORCE))

def board_check():
    """The board STEP (every part a solid) on the standoffs against the base: no interference, measured clearances.
    The board resting on its standoffs is the one contact that is allowed."""
    if not os.path.exists(BOARD_STEP):
        sys.exit("BOARD CHECK FAILED: %s not found (run tools/make_outputs.sh), or pass --no-board" % BOARD_STEP)
    # KiCad STEP (--user-origin 0x0mm): x = board x, y = -board y, parts sit on z = BT, so the board underside is z = 0
    ins = {"commands": [{"command": "file.insert_step", "params": {"path": os.path.abspath(BOARD_STEP), "flatten": True, "name": "PCB", "link": False,
                                                                  "matrix": [1, 0, 0, 0, 0, 1, 0, "BH", 0, 0, 1, "Z_BOARD"]}}]}
    json.dump(ins, open(p("_check_insert.json"), "w"))
    r = run(["run", p("_check_insert.json"), "--in", p("base.sc"), "--save", p("_check.sc"), "--results", "--json-out", p("_check_insert_res.json"), "--quiet", "--allow-errors"])
    if r.returncode != 0:
        sys.exit("BOARD CHECK FAILED: board import\n" + r.stderr[-2000:])
    parts = json.load(open(p("_check_insert_res.json")))[0]["bodies"]
    pcb = [n for n in parts if n.endswith("_PCB")]
    assert len(pcb) == 1, "no board body in the STEP: %s" % pcb
    chk = {"commands": [{"command": "inspect.interference", "params": {"bodies": [BODY], "against": parts}},
                        {"command": "inspect.clearance", "params": {"bodies": [BODY], "against": parts, "clearance": 3.0}},
                        {"command": "inspect.measure", "params": {"bodies": pcb}}]}
    json.dump(chk, open(p("_check.json"), "w"))
    r = run(["run", p("_check.json"), "--in", p("_check.sc"), "--results", "--json-out", p("_check_res.json"), "--quiet", "--allow-errors"])
    if r.returncode != 0:
        sys.exit("BOARD CHECK FAILED: check run\n" + r.stderr[-2000:])
    inter, clr, meas = json.load(open(p("_check_res.json")))
    print("Board check, %d board solids against the base:" % len(parts))
    bad = [(i["a"], i["b"], i.get("volume_mm3")) for i in inter.get("interferences", [])] + [(o["a"], o["b"], o["volume_mm3"]) for o in clr.get("overlaps", [])]
    # the board on its standoffs: the only pair allowed to be left unchecked / in contact
    unchecked = [u for u in inter.get("unchecked", []) + clr.get("unchecked", []) if {u["a"], u["b"]} != {BODY, pcb[0]}]
    print("  interferences: %d, unchecked pairs: %d" % (len(bad), len(unchecked)))
    for x in bad[:8]: print("  INTERFERES: %s x %s (%s mm3)" % x)
    for u in unchecked[:8]: print("  UNCHECKED: %s x %s: %s" % (u["a"], u["b"], u["reason"][:120]))
    assert not bad, "the board model interferes with the base"
    assert not unchecked, "pairs the kernel could not check"
    # board outline -> walls, from the board body's own extents (its distance to the base is 0: it rests on the standoffs)
    pb = [b for b in meas["bodies"] if b["name"] == pcb[0]][0]["bbox"]
    edge = min(pb["min"][0] - V["IX0"], V["IX1"] - pb["max"][0], pb["min"][1] - V["IY0"], V["IY1"] - pb["max"][1])
    res = {}
    def note(k, d, who, at):
        if k not in res or d < res[k][0]: res[k] = (d, who, at)
    for nr in clr.get("near", []):
        part = nr["b"] if nr["a"] == BODY else nr["a"]
        if part == pcb[0]: continue
        at = nr["from"] if nr["a"] != BODY else nr["to"]            # the point on the board part
        if at[2] < V["Z_BOARD"] - 0.12: k = "leads under the board -> floor / rib / standoffs"
        elif V["IX0"] + 0.05 < at[0] < V["IX1"] - 0.05 and V["IY0"] + 0.05 < at[1] < V["IY1"] - 0.05: k = "parts -> walls, inside the case"
        else: k = "parts in their wall openings (buttons, USB-C, microSD, Qwiic, antenna)"
        note(k, nr["distance_mm"], part, at)
    print("  %-72s min %.2f mm" % ("board edge -> walls", edge))
    for k in ("leads under the board -> floor / rib / standoffs", "parts -> walls, inside the case"):
        if k not in res: print("  %-72s more than 3 mm" % k)
    for k in sorted(res):
        d, who, at = res[k]
        print("  %-72s min %.2f mm  (%s, board x %.1f y %.1f, %.1f mm above the board)" % (k, d, who, at[0], V["BH"] - at[1], at[2] - V["Z_TOP"]))
    # the button pads against the switch plungers: the gap the tongues are designed round, measured on the board model
    sw = {}
    for nr in clr.get("near", []):
        part = nr["b"] if nr["a"] == BODY else nr["a"]
        at = nr["from"] if nr["a"] != BODY else nr["to"]
        if part.startswith("SW-SMD_TS365CA") and at[1] > V["BH"] + V["GAP_IF"] - 0.05:
            sw[min(range(N_BTN), key=lambda i: abs(V["BTN%d_X" % (i + 1)] - at[0]))] = (nr["distance_mm"], at)
    assert sorted(sw) == list(range(N_BTN)), "plungers found at %d of %d button pads" % (len(sw), N_BTN)
    print("  %-72s %.2f .. %.2f mm  (drawn %.2f; plunger tips %.2f mm past the board edge)" % (
        "button pad -> plunger tip, %d switches" % N_BTN, min(d for d, _ in sw.values()), max(d for d, _ in sw.values()), V["BTN_GAP"],
        max(at[1] for _, at in sw.values()) - V["BH"]))
    for i, (d, at) in sw.items():
        assert abs(d - V["BTN_GAP"]) < 0.05, "button %d: pad %.2f mm from the plunger, drawn %.2f" % (i + 1, d, V["BTN_GAP"])
        s_, n_ = ((at[2] - BTN_ZC) - (at[0] - V["BTN%d_X" % (i + 1)])) * _C45, ((at[2] - BTN_ZC) + (at[0] - V["BTN%d_X" % (i + 1)])) * _C45
        assert -V["BTN_PAD_L"] <= s_ <= V["BTN_PAD_TIP"] and abs(n_) <= _W / 2, "button %d: the plunger is not behind its pad" % (i + 1)
    assert edge >= V["GAP_IF"] - 0.15, "board edge closer to a wall than GAP_IF"
    k = "parts -> walls, inside the case"
    assert k not in res or res[k][0] >= 0.3, "a part touches a wall"
    k = "leads under the board -> floor / rib / standoffs"
    assert k not in res or res[k][0] >= 1.0, "a lead under the board is closer than 1 mm to the base"
    for f in ("_check_insert.json", "_check_insert_res.json", "_check.json", "_check_res.json", "_check.sc", "_check.sc.bak"):
        if os.path.exists(p(f)): os.remove(p(f))

if __name__ == "__main__":
    main()
