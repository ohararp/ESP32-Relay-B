#! python 3
"""ESP32-Relay-B enclosure - Rhino 8 Python (RhinoCommon) script.

Run inside Rhino 8 (ScriptEditor > open this file > Run) with the document units set to millimetres, or from a shell
with Rhino running:  "/Applications/Rhino 8.app/Contents/Resources/bin/rhinocode" script <path to this file>
(the path must not contain spaces: symlink the project folder somewhere like /tmp/relayb first).
It reads board_geometry.json (written by tools/build_pcb.py next to this script) and builds, on CASE::* layers:

  * BASE   - tray: floor, walls, 4 board standoffs (M3 heat-set inserts, the board is screwed down with 4 x M3 x 8 inside
             the case), 4 lid ears outside the end walls (inserts; the lid screws never pass the board), cord entries through both end walls with clamp-bar strain-relief bosses on the
             OUTSIDE of the walls (AC in at X-, AC out at X+; inside, the terminal blocks sit right at the board edge),
             a thin "interface" wall on the LV side (Y+) with the USB-C opening, the
             microSD slot + finger notch, five button holes for the side-actuated switches (A/B/C, RESET, BOOT), two
             openings for the Qwiic jacks J5/J6 (external I2C sensors; the lid OLED uses the internal J7 port), an antenna blister
             (the WROOM antenna overhangs the board edge), vent slots over the PSU / relay, a barrier rib on the floor
             under the HV/LV slot line (stops 2.5 mm below the board so clipped THT leads clear it).
  * LID    - plate with a window + 4 posts for a 0.96" I2C OLED module, light-pipe holes over the status / RGB LEDs,
             vents, 4 ears with flush counterbores for M3 x 8 socket head cap screws.
  * CLAMP  - two strain-relief clamp bars (M3 x 10 screws) for 14/3 SJT cord (OD ~8.6 mm); pockets on the flat face
             drop over the two insert posts of the boss, which locate the bar.
  * BOARD  - 1.6 mm board placeholder.
  * PCB    - the real board with all 3D models, imported from out/ESP32-Relay-B.wrl (set IMPORT_BOARD below; the VRML
             export carries the LCSC .wrl models that the STEP export leaves out: PSU, relay, terminal blocks, USB-C,
             microSD, buttons). Falls back to out/ESP32-Relay-B.step.

Coordinates: X along the board length (AC in at X-), Y across the board (LV / interface edge at Y+), Z up.
KiCad board coordinates (x right, y DOWN) map with X = x, Y = board_h - y.
All dimensions are parameters below; re-running the script deletes its previous output.
With EXPORT_STL on, the script also writes one binary STL per printable part into case/stl/, already in print
orientation (base floor down, lid top face down, clamp bar flat face down; mm units, no supports needed).
"""
import json, os, math
import Rhino
import Rhino.Geometry as rg
import scriptcontext as sc
import rhinoscriptsyntax as rs

# ----------------------------------------------------------------------------- parameters (mm)
HERE = os.path.dirname(os.path.abspath(__file__)) if "__file__" in globals() else rs.DocumentPath() or os.getcwd()
GEO = json.load(open(os.path.join(HERE, "board_geometry.json")))
BW, BH, BT = GEO["board"]["w"], GEO["board"]["h"], GEO["board"]["thickness"]
EP = GEO["edge_parts"]

WALL = 2.4                 # wall / floor / lid thickness
WALL_IF = 1.6              # thinner interface wall on the LV edge (buttons must be reachable)
GAP = 1.5                  # board edge -> inner wall (X ends and mains side)
GAP_IF = 0.6               # board edge -> inner interface wall (USB-C face, SD socket face, button tips)
STANDOFF_H = 6.0           # floor top -> board underside (clears THT leads; B.Cu carries mains!)
STANDOFF_R = 4.0
# Fasteners: ONE insert and ONE screw everywhere (4 board standoffs, 4 lid ears, 4 cord-clamp posts):
# brass heat-set insert M3 x 5.7 mm, ~4.6 mm knurl OD (ruthex RX-M3x5.7 style) in a 4.0 mm hole, and
# M3 x 8 socket head cap screws (DIN 912, black oxide, 2.5 mm hex key) with the heads sunk flush.
INSERT_D, INSERT_DEPTH, INSERT_LEN = 4.0, 7.0, 5.7
SCREW_LEN = 8.0
HEAD_D, HEAD_DEPTH = 6.0, 3.2         # counterbore for the 5.5 x 3.0 mm cap head
EAR_R, EAR_OUT, EAR_INSET, EAR_DROP = 4.5, 3.5, 6.0, 3.0   # lid ears on the end walls: radius, centre outside the wall face,
                                      # centre from the long-wall outer face, how far the lid ear hangs below the lid plane
SCREW_CLEAR_D = 3.4
HEADROOM = 24.0            # board top -> lid underside (IRM-10 21.5, relay ~20, terminal blocks 15)
LID_LIP = 1.6
RIB_CLEAR = 2.5            # barrier rib under the HV/LV slot line: floor -> board underside minus this (THT leads)
RIB_T = 1.6

CORD_OD = 8.6              # 14/3 SJT
CORD_Z = 9.0               # cord axis above the board top (terminal screw level)
CLAMP_LEN, CLAMP_W, CLAMP_SCREW_SPACING = 16.0, 26.0, 18.0
POST_H, POST_R = 4.0, 4.0             # insert posts standing proud of the boss top face: they locate the clamp bar
CLAMP_T, CLAMP_BAR_W = 10.0, 30.0     # clamp bar thickness / width (overhangs the 26 mm boss 2 mm per side)
POCKET_CLR = 0.3                      # radial + depth clearance of the clamp-bar pockets around the posts

USB_W, USB_H, USB_Z = 12.0, 7.0, 1.7          # opening in the interface wall, centre above the board top
SD_W, SD_H, SD_Z = 16.0, 3.4, 1.4              # card slot
SD_NOTCH_W, SD_NOTCH_H = 9.0, 5.0              # finger notch below the slot (card is recessed by the wall)
BTN_HOLE_D, BTN_Z = 3.8, 1.75                  # side-actuated TS365CA: button 3 x 1.5 mm, 3.5 mm tall body
QW_W, QW_H, QW_Z = 9.0, 5.5, 2.45              # Qwiic jack openings: JST SH plug ~6 x 4.2 mm with latch, receptacle 2.9 mm tall
ANT_OVERHANG = EP["antenna"]["overhang"] + 0.5
ANT_MARGIN_L, ANT_MARGIN_R, ANT_WALL_R = 2.0, 0.7, 1.2   # blister pocket margins; the X+ side is thin and tight because the
                                                         # USB-C opening (J1 at x 66, 12 mm wide) starts only 2 mm past the module
LED_HOLE_D = 3.2
VENT_W, VENT_PITCH, VENT_L = 1.8, 4.0, 16.0

# 0.96" SSD1306 module (common 4-pin, 27 x 27.8 mm PCB, 4 x 2 mm holes at 23.5 x 23.8, active area ~22 x 11)
OLED_X, OLED_Y = 25.0, 22.0                    # module centre in KiCad board coords (over the Qwiic / OLED-port corner)
OLED_PCB_W, OLED_PCB_H = 27.0, 27.8
OLED_HOLE_DX, OLED_HOLE_DY, OLED_HOLE_D = 23.5, 23.8, 2.0
OLED_WIN_W, OLED_WIN_H, OLED_WIN_DY = 24.0, 13.0, -1.0   # window size, offset of the glass centre from the PCB centre
OLED_POST_H = 3.0                               # lid underside -> module PCB (glass flush-ish with the lid)

EXPORT_STL = True                               # write case/stl/*.stl (print orientation, mm) after building
STL_DIR = os.path.join(HERE, "stl")
STL_ANGLE_DEG = 6.0                             # curved-surface facet angle (6 deg -> smooth cylinders / fillets)
IMPORT_BOARD = True                             # import out/ESP32-Relay-B.wrl (or .step) and place it in the case
BOARD_MODELS = [os.path.join(HERE, "..", "out", "ESP32-Relay-B.wrl"), os.path.join(HERE, "..", "out", "ESP32-Relay-B.step")]

TOL = sc.doc.ModelAbsoluteTolerance or 0.01

# ----------------------------------------------------------------------------- helpers
def X(x): return x
def Y(y): return BH - y
def pt(x, y, z): return rg.Point3d(x, y, z)

def box(x0, y0, z0, x1, y1, z1):
    bb = rg.BoundingBox(pt(min(x0, x1), min(y0, y1), min(z0, z1)), pt(max(x0, x1), max(y0, y1), max(z0, z1)))
    return rg.Brep.CreateFromBox(bb)

def cyl(cx, cy, z0, z1, r):
    circle = rg.Circle(rg.Plane(pt(cx, cy, min(z0, z1)), rg.Vector3d.ZAxis), r)
    return rg.Cylinder(circle, abs(z1 - z0)).ToBrep(True, True)

def cyl_x(cy, cz, x0, x1, r):
    circle = rg.Circle(rg.Plane(pt(min(x0, x1), cy, cz), rg.Vector3d.XAxis), r)
    return rg.Cylinder(circle, abs(x1 - x0)).ToBrep(True, True)

def cyl_y(cx, cz, y0, y1, r):
    circle = rg.Circle(rg.Plane(pt(cx, min(y0, y1), cz), rg.Vector3d.YAxis), r)
    return rg.Cylinder(circle, abs(y1 - y0)).ToBrep(True, True)

def rounded_box(x0, y0, z0, x1, y1, z1, r):
    rect = rg.Rectangle3d(rg.Plane(pt(0, 0, min(z0, z1)), rg.Vector3d.ZAxis), rg.Interval(x0, x1), rg.Interval(y0, y1))
    crv = rect.ToNurbsCurve()
    crv = rg.Curve.CreateFilletCornersCurve(crv, r, TOL, 1.0) or crv
    return rg.Extrusion.Create(crv, abs(z1 - z0), True).ToBrep()

def union(breps):
    breps = [b for b in breps if b]
    if len(breps) == 1: return breps[0]
    res = rg.Brep.CreateBooleanUnion(breps, TOL)
    if res and len(res) == 1: return res[0]
    acc = breps[0]
    for b in breps[1:]:
        r = rg.Brep.CreateBooleanUnion([acc, b], TOL)
        acc = r[0] if r and len(r) == 1 else acc
    return acc

def cut(solid, cutters):
    cutters = [c for c in cutters if c]
    if not cutters: return solid
    res = rg.Brep.CreateBooleanDifference([solid], cutters, TOL)
    if res and len(res) >= 1:
        return max(res, key=lambda b: b.GetVolume())
    acc = solid
    for c in cutters:
        r = rg.Brep.CreateBooleanDifference([acc], [c], TOL)
        if r and len(r) >= 1: acc = max(r, key=lambda b: b.GetVolume())
    return acc

def add(brep, layer, color):
    if not rs.IsLayer(layer):
        rs.AddLayer(layer, color)
    idx = sc.doc.Layers.FindByFullPath(layer, -1)
    attr = Rhino.DocObjects.ObjectAttributes(); attr.LayerIndex = idx
    return sc.doc.Objects.AddBrep(brep, attr)

def clear_layer(layer):
    if rs.IsLayer(layer):
        for o in rs.ObjectsByLayer(layer) or []:
            rs.DeleteObject(o)

def hole_xy(ref):
    h = GEO["holes"][ref]; return X(h["x"]), Y(h["y"])
def feat(ref):
    f = GEO["features"][ref]; return X(f["x"]), Y(f["y"]), f["rot"]

# ----------------------------------------------------------------------------- derived geometry
IX0, IX1 = -GAP, BW + GAP                       # inner wall faces (X ends)
IY0 = -GAP                                      # mains side inner wall
IY1 = BH + GAP_IF                               # interface wall inner face (LV edge)
OX0, OX1 = IX0 - WALL, IX1 + WALL
OY0, OY1 = IY0 - WALL, IY1 + WALL_IF
Z_BOARD = WALL + STANDOFF_H
Z_TOP = Z_BOARD + BT
Z_CASE_TOP = Z_TOP + HEADROOM                   # base walls end here, lid sits on top
HOLES = [hole_xy(r) for r in ("H1", "H2", "H3", "H4")]

for L in ("CASE::BASE", "CASE::LID", "CASE::CLAMP", "CASE::BOARD", "CASE::PCB"):
    clear_layer(L)

# ----------------------------------------------------------------------------- BASE
outer = rounded_box(OX0, OY0, 0, OX1, OY1, Z_CASE_TOP, 4.0)
inner = rounded_box(IX0, IY0, WALL, IX1, IY1, Z_CASE_TOP + 1, 4.0 - WALL)
base = cut(outer, [inner])
adds, cuts = [], []
# antenna blister: push the interface wall out where the WROOM antenna overhangs the board edge
ax0, ax1 = X(EP["antenna"]["x0"]) - ANT_MARGIN_L, X(EP["antenna"]["x1"]) + ANT_MARGIN_R
assert ax1 + ANT_WALL_R <= X(EP["usb_c"]["x"]) - USB_W / 2, "antenna blister wall runs into the USB-C opening"
adds.append(box(ax0 - WALL_IF, IY1 - 1, 0, ax1 + ANT_WALL_R, IY1 + ANT_OVERHANG + WALL_IF, Z_CASE_TOP))
cuts.append(box(ax0, IY1 - 1, WALL, ax1, IY1 + ANT_OVERHANG, Z_CASE_TOP + 1))
# standoffs (board + lid screws share them)
for (x, y) in HOLES:
    adds.append(cyl(x, y, WALL - 0.1, Z_BOARD, STANDOFF_R))
# barrier rib on the floor under the HV/LV slot line (the board itself and the parts bridging the slot sit above it)
yb = Y(GEO["hv_boundary_y"])
adds.append(box(IX0 - 0.1, yb - RIB_T / 2, WALL - 0.1, IX1 + 0.1, yb + RIB_T / 2, Z_BOARD - RIB_CLEAR))
# strain-relief bosses OUTSIDE the end walls (J3/J4 sit 0.3 mm from the board edge, so there is no room inside):
# a block from the print bed up to the cord axis, two insert posts, the clamp bar screws onto it
cord_entries = []
for ref, side in (("J3", -1), ("J4", +1)):
    jx, jy, _ = feat(ref)
    cz = Z_TOP + CORD_Z
    x0 = OX0 - CLAMP_LEN if side < 0 else OX1 - 0.1
    x1 = OX0 + 0.1 if side < 0 else OX1 + CLAMP_LEN
    adds.append(box(x0, jy - CLAMP_W / 2, 0, x1, jy + CLAMP_W / 2, cz))
    for s in (-1, +1):
        adds.append(cyl((x0 + x1) / 2, jy + s * CLAMP_SCREW_SPACING / 2, 0, cz + POST_H, POST_R))
    cord_entries.append((side, jx, jy, cz, x0, x1))
    assert CLAMP_SCREW_SPACING / 2 - POST_R >= CORD_OD / 2 + 0.2, "clamp posts cut into the cord channel"
# lid ears: pilasters outside the two end walls near the corners, each with a heat-set insert in its top. The lid screws
# never pass the board, so no touchable metal comes near the mains copper at H3/H4.
EARS = []
for side in (-1, +1):
    for ey in (OY0 + EAR_INSET, OY1 - EAR_INSET):
        ex = OX0 - EAR_OUT if side < 0 else OX1 + EAR_OUT
        EARS.append((side, ex, ey))
        for (_s, _jx, jy, _cz, _x0, _x1) in cord_entries:
            assert abs(ey - jy) >= CLAMP_W / 2 + EAR_R + 1.0, "lid ear runs into a cord boss"
def ear_solid(side, ex, ey, z0, z1, x_in):
    """cylinder at the screw axis + a block back to x_in (wall side)"""
    return union([cyl(ex, ey, z0, z1, EAR_R), box(ex, ey - EAR_R, z0, x_in, ey + EAR_R, z1)])
for (side, ex, ey) in EARS:
    adds.append(ear_solid(side, ex, ey, 0, Z_CASE_TOP - EAR_DROP, (OX0 + 2.0) if side < 0 else (OX1 - 2.0)))
base = union([base] + adds)

for (x, y) in HOLES:
    cuts.append(cyl(x, y, Z_BOARD - INSERT_DEPTH, Z_BOARD + 1, INSERT_D / 2))
for (side, ex, ey) in EARS:
    cuts.append(cyl(ex, ey, Z_CASE_TOP - EAR_DROP - INSERT_DEPTH, Z_CASE_TOP + 1, INSERT_D / 2))
for (side, jx, jy, cz, x0, x1) in cord_entries:
    # round bore through the boss and the wall; the half-channel open to the top exists only over the boss
    # (the wall keeps a closed hole, no slot into the mains compartment)
    xa = x0 - 1 if side < 0 else IX1 - 1
    xb = IX0 + 1 if side < 0 else x1 + 1
    cuts.append(cyl_x(jy, cz, xa, xb, CORD_OD / 2 + 0.2))
    cuts.append(box(x0 - 1, jy - CORD_OD / 2 - 0.2, cz, x1 + 1, jy + CORD_OD / 2 + 0.2, cz + 20))
    for s in (-1, +1):
        cuts.append(cyl((x0 + x1) / 2, jy + s * CLAMP_SCREW_SPACING / 2, cz + POST_H - INSERT_DEPTH, cz + POST_H + 1, INSERT_D / 2))
# interface wall openings (Y+): USB-C, microSD slot + finger notch, five button holes (A B C, RESET, BOOT)
ux = X(EP["usb_c"]["x"])
cuts.append(box(ux - USB_W / 2, IY1 - 1, Z_TOP + USB_Z - USB_H / 2, ux + USB_W / 2, OY1 + 1, Z_TOP + USB_Z + USB_H / 2))
sx = X(EP["microsd"]["x"])
cuts.append(box(sx - SD_W / 2, IY1 - 1, Z_TOP + SD_Z - SD_H / 2, sx + SD_W / 2, OY1 + 1, Z_TOP + SD_Z + SD_H / 2))
cuts.append(box(sx - SD_NOTCH_W / 2, IY1 - 1, Z_TOP + SD_Z + SD_H / 2 - 0.1, sx + SD_NOTCH_W / 2, OY1 + 1, Z_TOP + SD_Z + SD_H / 2 + SD_NOTCH_H))
for b in EP["buttons"]:
    cuts.append(cyl_y(X(b["x"]), Z_TOP + BTN_Z, IY1 - 1, OY1 + 1, BTN_HOLE_D / 2))
# Qwiic jacks J5/J6 open toward the wall, 7.5 mm apart: one shared rectangular opening so both SH plugs reach them
qxs = [feat(ref)[0] for ref in ("J5", "J6")]
cuts.append(box(min(qxs) - QW_W / 2, IY1 - 1, Z_TOP + QW_Z - QW_H / 2, max(qxs) + QW_W / 2, OY1 + 1, Z_TOP + QW_Z + QW_H / 2))
# vents in the mains wall (Y-) over the PSU and relay
for ref in ("PS1", "K1"):
    fx, fy, _ = feat(ref)
    for i in range(-2, 3):
        vx = fx + i * VENT_PITCH
        cuts.append(box(vx - VENT_W / 2, OY0 - 1, Z_TOP + 5, vx + VENT_W / 2, IY0 + 1, Z_TOP + 5 + VENT_L))
# lid lip recess around the top inner edge
cuts.append(cut(rounded_box(IX0 - 0.6, IY0 - 0.6, Z_CASE_TOP - LID_LIP, IX1 + 0.6, IY1 + 0.6, Z_CASE_TOP + 1, 3.4),
                [rounded_box(IX0, IY0, Z_CASE_TOP - LID_LIP - 1, IX1, IY1, Z_CASE_TOP + 2, 4.0 - WALL)]))
base = cut(base, cuts)
add(base, "CASE::BASE", (200, 200, 210))

# ----------------------------------------------------------------------------- LID
lid = rounded_box(OX0, OY0, Z_CASE_TOP, OX1, OY1, Z_CASE_TOP + WALL, 4.0)
lip = cut(rounded_box(IX0 + 0.4, IY0 + 0.4, Z_CASE_TOP - LID_LIP, IX1 - 0.4, IY1 - 0.4, Z_CASE_TOP + 0.1, 3.6),
          [rounded_box(IX0 + 0.4 + WALL, IY0 + 0.4 + WALL, Z_CASE_TOP - LID_LIP - 1, IX1 - 0.4 - WALL, IY1 - 0.4 - WALL, Z_CASE_TOP + 1, 2.0)])
ladds = [lid, lip]
for (side, ex, ey) in EARS:          # ears: in the lid plane they merge with the plate, below it they hang outside the wall
    ladds.append(ear_solid(side, ex, ey, Z_CASE_TOP, Z_CASE_TOP + WALL, (OX0 + 2.0) if side < 0 else (OX1 - 2.0)))
    ladds.append(ear_solid(side, ex, ey, Z_CASE_TOP - EAR_DROP, Z_CASE_TOP + 0.1, (OX0 - 0.3) if side < 0 else (OX1 + 0.3)))
# OLED posts (module hangs under the lid, glass looks through the window)
ox, oy = X(OLED_X), Y(OLED_Y)
for sx_ in (-1, 1):
    for sy_ in (-1, 1):
        ladds.append(cyl(ox + sx_ * OLED_HOLE_DX / 2, oy + sy_ * OLED_HOLE_DY / 2, Z_CASE_TOP - OLED_POST_H, Z_CASE_TOP + 0.1, 2.6))
lid = union(ladds)
lcuts = []
lcuts.append(box(ox - OLED_WIN_W / 2, oy + OLED_WIN_DY - OLED_WIN_H / 2, Z_CASE_TOP - 1, ox + OLED_WIN_W / 2, oy + OLED_WIN_DY + OLED_WIN_H / 2, Z_CASE_TOP + WALL + 1))
for sx_ in (-1, 1):
    for sy_ in (-1, 1):
        lcuts.append(cyl(ox + sx_ * OLED_HOLE_DX / 2, oy + sy_ * OLED_HOLE_DY / 2, Z_CASE_TOP - OLED_POST_H - 1, Z_CASE_TOP + WALL - 1.0, OLED_HOLE_D / 2 - 0.15))  # M2 self-tapping
for ref in ("SLED1", "NP1"):
    lx, ly, _ = feat(ref)
    lcuts.append(cyl(lx, ly, Z_CASE_TOP - 1, Z_CASE_TOP + WALL + 1, LED_HOLE_D / 2))
for (side, ex, ey) in EARS:          # clearance hole + flush counterbore for the cap head
    lcuts.append(cyl(ex, ey, Z_CASE_TOP - EAR_DROP - 1, Z_CASE_TOP + WALL + 1, SCREW_CLEAR_D / 2))
    lcuts.append(cyl(ex, ey, Z_CASE_TOP + WALL - HEAD_DEPTH, Z_CASE_TOP + WALL + 1, HEAD_D / 2))
for ref in ("PS1", "K1"):
    fx, fy, _ = feat(ref)
    for i in range(-3, 4):
        vx = fx + i * VENT_PITCH
        lcuts.append(box(vx - VENT_W / 2, fy - 9, Z_CASE_TOP - 1, vx + VENT_W / 2, fy + 9, Z_CASE_TOP + WALL + 1))
lid = cut(lid, lcuts)
add(lid, "CASE::LID", (170, 190, 230))

# ----------------------------------------------------------------------------- CLAMP bars (laid out beside the case for printing)
for i, (side, jx, jy, cz, x0, x1) in enumerate(cord_entries):
    px = OX0 - CLAMP_LEN + i * (CLAMP_LEN + 10); py = OY0 - 30
    # flat face (Z = 0) goes against the boss top: cord groove, two pockets that swallow the boss posts (so the bar
    # seats on the boss face and the groove actually squeezes the cord), screw clearance holes, grip ribs in the groove
    bar = box(px, py - CLAMP_BAR_W / 2, 0, px + CLAMP_LEN, py + CLAMP_BAR_W / 2, CLAMP_T)
    bcuts = [cyl_x(py, 0, px - 1, px + CLAMP_LEN + 1, CORD_OD / 2 - 0.6)]
    for s in (-1, +1):
        sy = py + s * CLAMP_SCREW_SPACING / 2
        bcuts.append(cyl(px + CLAMP_LEN / 2, sy, -1, CLAMP_T + 1, SCREW_CLEAR_D / 2))
        bcuts.append(cyl(px + CLAMP_LEN / 2, sy, -1, POST_H + POCKET_CLR, POST_R + POCKET_CLR))
        bcuts.append(cyl(px + CLAMP_LEN / 2, sy, CLAMP_T - HEAD_DEPTH, CLAMP_T + 1, HEAD_D / 2))
    bar = cut(bar, bcuts)
    for k in range(3):
        bar = union([bar, box(px + 2 + k * 5, py - CORD_OD / 2, 0, px + 3 + k * 5, py + CORD_OD / 2, 1.0)])
    add(bar, "CASE::CLAMP", (230, 180, 120))
    clamp_bar = bar                                      # both bars are identical; one STL, print two

# ----------------------------------------------------------------------------- board placeholder
board = rounded_box(0, 0, Z_BOARD, BW, BH, Z_TOP, GEO["board"]["corner_r"])
board = union([board, box(X(EP["antenna"]["x0"]), BH, Z_TOP, X(EP["antenna"]["x1"]), BH + EP["antenna"]["overhang"], Z_TOP + 0.8)])
bh = [cyl(x, y, Z_BOARD - 1, Z_TOP + 1, 1.6) for (x, y) in HOLES]
add(cut(board, bh), "CASE::BOARD", (40, 120, 60))

# ----------------------------------------------------------------------------- STL export
def brep_to_mesh(brep):
    mp = rg.MeshingParameters()
    mp.Tolerance = 0.01; mp.MinimumEdgeLength = 0.05; mp.MaximumEdgeLength = 0.0
    mp.GridAngle = math.radians(STL_ANGLE_DEG); mp.RefineAngle = math.radians(STL_ANGLE_DEG)
    mp.GridAspectRatio = 0.0; mp.GridMinCount = 0; mp.RefineGrid = True; mp.SimplePlanes = True
    mp.JaggedSeams = False; mp.ClosedObjectPostProcess = True
    pieces = rg.Mesh.CreateFromBrep(brep, mp) or []
    m = rg.Mesh()
    for piece in pieces:
        m.Append(piece)
    m.Vertices.CombineIdentical(True, True)
    m.Faces.ConvertQuadsToTriangles()
    m.UnifyNormals()
    m.Compact()
    return m

def write_stl(mesh, path, name):
    import struct
    mesh.FaceNormals.ComputeFaceNormals()
    with open(path, "wb") as f:
        f.write(name.encode("ascii", "ignore")[:80].ljust(80, b"\0"))
        f.write(struct.pack("<I", mesh.Faces.Count))
        for i in range(mesh.Faces.Count):
            fc = mesh.Faces[i]; n = mesh.FaceNormals[i]
            f.write(struct.pack("<3f", n.X, n.Y, n.Z))
            for vi in (fc.A, fc.B, fc.C):
                v = mesh.Vertices[vi]
                f.write(struct.pack("<3f", v.X, v.Y, v.Z))
            f.write(b"\0\0")

def export_stl(brep, name, flip=False):
    """Mesh one part, lay it flat on the bed (flip = turn it upside down about the X axis), move its bounding-box
    corner to the origin and write case/stl/<name>.stl.  Returns (faces, closed, size)."""
    m = brep_to_mesh(brep)
    if flip:
        m.Transform(rg.Transform.Rotation(math.pi, rg.Vector3d.XAxis, rg.Point3d.Origin))
    bb = m.GetBoundingBox(True)
    m.Transform(rg.Transform.Translation(-bb.Min.X, -bb.Min.Y, -bb.Min.Z))
    bb = m.GetBoundingBox(True)
    if not os.path.isdir(STL_DIR): os.makedirs(STL_DIR)
    write_stl(m, os.path.join(STL_DIR, name + ".stl"), "ESP32-Relay-B " + name)
    size = (bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y, bb.Max.Z - bb.Min.Z)
    print("  %-28s %6d tri  %s  %.1f x %.1f x %.1f mm" % (name + ".stl", m.Faces.Count, "closed" if m.IsClosed else "OPEN!", size[0], size[1], size[2]))
    return m.Faces.Count, m.IsClosed, size

if EXPORT_STL:
    print("STL export -> " + STL_DIR)
    export_stl(base, "esp32_relay_b_base")                   # floor already on Z = 0
    export_stl(lid, "esp32_relay_b_lid", flip=True)          # outer face down, lip + OLED posts up
    export_stl(clamp_bar, "esp32_relay_b_clamp_bar_x2", flip=True)  # flat back down, cord groove + ribs + post pockets up

# ----------------------------------------------------------------------------- real board model
# KiCad exports (--user-origin 0x0mm) have x = board x, y = -board y; the STEP has the board TOP face at z = 0, the VRML
# has the board MID-plane at z = 0, so the model maps into the case with a plain translation.
if IMPORT_BOARD:
    model = next((m for m in BOARD_MODELS if os.path.exists(m)), None)
    if model:
        if not rs.IsLayer("CASE::PCB"): rs.AddLayer("CASE::PCB", (60, 110, 60))
        before = set(rs.AllObjects() or [])
        rs.EnableRedraw(False)
        if not sc.doc.Import(model):                        # RhinoCommon import (works without an active view)
            rs.Command('_-Import "%s" _Enter' % model.replace("\\", "/"), False)
        new = [o for o in (rs.AllObjects() or []) if o not in before]
        if new:
            rs.MoveObjects(new, (0, BH, Z_BOARD + BT / 2 if model.lower().endswith(".wrl") else Z_TOP))
            rs.ObjectLayer(new, "CASE::PCB")
        rs.EnableRedraw(True)
        print("board model: %s (%d objects)" % (os.path.basename(model), len(new)))
    else:
        print("board model not found (run tools/make_outputs.sh): " + ", ".join(BOARD_MODELS))

sc.doc.Views.Redraw()
print("ESP32-Relay-B case: outer %.1f x %.1f x %.1f mm (+%.0f mm per strain-relief boss), board at Z=%.1f, lid underside Z=%.1f" %
      (OX1 - OX0, OY1 - OY0, Z_CASE_TOP + WALL, CLAMP_LEN, Z_BOARD, Z_CASE_TOP))
print("Print: case/stl/*.stl as written (base floor down, lid and clamp bar upside down), 2 clamp bars, PETG or ABS, no supports.")
for _name, _under in (("board", BT), ("lid", EAR_DROP + WALL - HEAD_DEPTH), ("clamp", CLAMP_T - HEAD_DEPTH - POST_H - POCKET_CLR)):
    _eng = SCREW_LEN - _under
    assert 3.0 <= _eng <= INSERT_DEPTH - 0.3, "%s screw: engagement %.1f mm" % (_name, _eng)
    print("  %-5s M3 x %d: %.1f mm under the head, %.1f mm in the insert (insert %.1f, hole %.1f deep)" % (_name, SCREW_LEN, _under, _eng, INSERT_LEN, INSERT_DEPTH))
print("Hardware: 12 x brass heat-set insert M3 x 5.7 (4.0 mm hole), 12 x M3 x 8 socket head cap screw, 4 x M2 self-tapping (OLED).")
