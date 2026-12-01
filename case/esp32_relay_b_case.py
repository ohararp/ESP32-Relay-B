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
  * LID    - plate with a window, 2 screw posts (2 mm, M3 x 5) and 2 locating pegs for a 1.3" SH1106 I2C OLED module, light-pipe holes over the status / RGB LEDs,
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
import Rhino, System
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
HEADROOM = 27.0            # board top -> lid underside (IRM-10 21.5, relay ~20, terminal blocks 15): 3 mm more than the parts
                           # need, so the OLED module can hang over the edge of the power supply instead of hugging the wall
LID_LIP = 1.6              # depth of the 0.6 mm rebate around the top of the base walls
LIP_DEPTH = 3.0            # the lid lip reaches 1.4 mm below that rebate, where it runs along the inner wall faces
LIP_CLR = 0.15             # lip -> inner wall face, per side (0.4 and a 1.6 mm lip never touched the walls: 1.3 mm of slop as printed)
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

# 1.3" SH1106 I2C module (Hosyond, Amazon B0C3L7N917): PCB 35.5 x 33.7 mm, 4 x 3 mm holes at 30.3 x 28.0, 4-pin header
# (GND VCC SCK SDA) between the two holes on one long edge, glass ~34.5 x 23 from 6.6 mm below that edge down to the
# rim of the other two holes, active area 29.4 x 14.7 with its centre ~1 mm toward the header from the PCB centre.
# It hangs under the lid over the Qwiic / OLED-port (J7) corner, header toward the interface wall. The 33.7 mm PCB does
# not fit between that wall (y -0.6) and the 21.5 mm tall PSU (body from y 32.8), so the case is tall enough for the
# module to hang ABOVE the PSU edge: its PCB starts 3.6 mm inside the wall and overlaps the PSU by 3.9 mm.
OLED_RELIEF = 0.0                               # no relief in the interface wall any more
OLED_X = 17.5                                   # module centre, KiCad board coords: header (x 12.4..22.6) just left of J7
OLED_PCB_W, OLED_PCB_H = 35.5, 33.7
OLED_EDGE_Y = 3.0                               # header-side PCB edge, board coords (3.6 mm from the inner wall face)
OLED_Y = OLED_EDGE_Y + OLED_PCB_H / 2
OLED_BACK = 1.5                                 # tallest part allowed on the back of the module where it is over the PSU
OLED_HOLE_DX, OLED_HOLE_DY, OLED_HOLE_D = 30.3, 28.0, 3.0
OLED_WIN_W, OLED_WIN_H, OLED_WIN_DY = 31.5, 17.0, 1.0    # window (active area + 1 mm all round), offset toward the header (model +Y)
OLED_GLASS = 1.85                               # glass face above the module PCB (measured on the part)
OLED_POST_H = 2.0                               # lid underside -> module PCB: the glass stops 0.15 mm short of the lid
OLED_SCREW_LEN = 5.0                            # M3 x 5: 3.4 mm past the PCB (longer screws come out of the lid face)
OLED_POST_R, OLED_PEG_POST_R = 3.4, 3.0        # header-side posts take the M3 x 5 straight into a 2.8 mm pilot (no room for an
OLED_PILOT_D, OLED_PILOT_DEPTH = 2.8, 3.7      # insert between wall and glass); the other two only carry a locating peg
OLED_LEAD_D, OLED_LEAD_DEPTH = 3.2, 0.6       # lead-in at the post tip so the screw starts square (a 2.5 mm pilot printed too tight)
OLED_PEG_D, OLED_PEG_H = 2.6, 1.0              # peg into the 3 mm PCB hole (shorter than a 1.2 mm PCB)
OLED_TIP = min(2.2, OLED_POST_H)                # posts are flattened on the glass side over this height from the tip (here: all of it)
OLED_FLAT_POST, OLED_FLAT_PEG = 2.6, 1.5       # hole centre -> flat: glass edge is ~2.9 mm from the header-side holes, ~1.5 from the others
LIP_INSET = 0.4                                 # lid lip outer face -> base wall inner face
# Nothing on the lid may reach past the lip's outer face, or it lands on the base wall (posts are clipped there if needed).
OLED_FLAT_WALL = (OLED_Y - OLED_HOLE_DY / 2) + GAP_IF - LIP_INSET

# Two-colour lid (Bambu AMS): labels and accents are inlaid INLAY mm into the outer face, which lies on the bed, so the
# colour changes only happen in the first three 0.2 mm layers.  Body black, accents yellow; the clamp bars print in yellow.
ACCENTS = True
INLAY = 0.6
LABEL_FONT = "Arial"                             # used in bold: ~0.6 mm strokes at 3.4 mm text, printable with a 0.4 mm nozzle
COL_BODY, COL_ACCENT = (28, 28, 30), (255, 208, 0)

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

def material(color):
    name = "CASE_%d_%d_%d" % color
    for i in range(sc.doc.Materials.Count):
        if sc.doc.Materials[i].Name == name and not sc.doc.Materials[i].IsDeleted: return i
    m = Rhino.DocObjects.Material(); m.Name = name
    m.DiffuseColor = System.Drawing.Color.FromArgb(color[0], color[1], color[2])
    return sc.doc.Materials.Add(m)

def add(brep, layer, color):
    if not rs.IsLayer(layer):
        rs.AddLayer(layer, color)
    rs.LayerColor(layer, color)
    idx = sc.doc.Layers.FindByFullPath(layer, -1)
    attr = Rhino.DocObjects.ObjectAttributes(); attr.LayerIndex = idx
    attr.MaterialSource = Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject
    attr.MaterialIndex = material(color)                 # so the Rendered display mode shows the print colours
    return sc.doc.Objects.AddBrep(brep, attr)

def text_solids(s, cx, cy, h, z0, depth, maxw=None):
    """Solid letters (LABEL_FONT, cap height ~h, shrunk to fit maxw), centred on (cx, cy) in model coords, read from +Z."""
    ds = sc.doc.DimStyles.Current.Duplicate()
    ds.Font = Rhino.DocObjects.Font.FromQuartetProperties(LABEL_FONT, True, False) or Rhino.DocObjects.Font(LABEL_FONT); ds.TextHeight = h; ds.DimensionScale = 1.0
    te = rg.TextEntity.Create(s, rg.Plane.WorldXY, ds, False, 0, 0)
    solids = list(te.CreatePolySurfaces(ds, depth, 1.0, 0.0) or [])
    bb = rg.BoundingBox.Empty
    for b in solids: bb.Union(b.GetBoundingBox(True))
    k = min(1.0, maxw / (bb.Max.X - bb.Min.X)) if maxw else 1.0
    c = bb.Center
    xf = rg.Transform.Translation(cx, cy, z0) * rg.Transform.Scale(rg.Plane.WorldXY, k, k, 1.0) * rg.Transform.Translation(-c.X, -c.Y, -bb.Min.Z)
    for b in solids: b.Transform(xf)
    return solids

def poly_solid(pts, z0, depth):
    """Closed polygon [(x, y), ...] in model coords extruded from z0 up by depth."""
    pl = rg.Polyline([pt(x, y, z0) for (x, y) in pts] + [pt(pts[0][0], pts[0][1], z0)]).ToNurbsCurve()
    if pl.ClosedCurveOrientation(rg.Vector3d.ZAxis) == rg.CurveOrientation.Clockwise: pl.Reverse()
    return rg.Extrusion.Create(pl, depth, True).ToBrep()

def bar_solid(x0, y0, x1, y1, w, z0, depth):
    """Straight stroke of width w from (x0, y0) to (x1, y1)."""
    dx, dy = x1 - x0, y1 - y0; L = math.hypot(dx, dy); nx, ny = -dy / L * w / 2, dx / L * w / 2
    return poly_solid([(x0 + nx, y0 + ny), (x0 - nx, y0 - ny), (x1 - nx, y1 - ny), (x1 + nx, y1 + ny)], z0, depth)

def clear_layer(layer):
    """Delete everything on the layer and its sub-layers, hidden or locked objects included (re-runs must not pile up)."""
    idx = set(L.Index for L in sc.doc.Layers if not L.IsDeleted and (L.FullPath == layer or L.FullPath.startswith(layer + "::")))
    st = Rhino.DocObjects.ObjectEnumeratorSettings()
    st.HiddenObjects = True; st.LockedObjects = True; st.IncludeLights = False; st.IncludeGrips = False
    for o in list(sc.doc.Objects.GetObjectList(st)):
        if o.Attributes.LayerIndex in idx:
            sc.doc.Objects.Delete(o.Id, True)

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

for L in ("CASE::BASE", "CASE::LID", "CASE::LID_ACCENT", "CASE::CLAMP", "CASE::BOARD", "CASE::PCB"):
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
add(base, "CASE::BASE", COL_BODY)

# ----------------------------------------------------------------------------- LID
lid = rounded_box(OX0, OY0, Z_CASE_TOP, OX1, OY1, Z_CASE_TOP + WALL, 4.0)
lip = cut(rounded_box(IX0 + LIP_CLR, IY0 + LIP_CLR, Z_CASE_TOP - LIP_DEPTH, IX1 - LIP_CLR, IY1 - LIP_CLR, Z_CASE_TOP + 0.1, 4.0 - WALL + 0.4),
          [rounded_box(IX0 + 0.4 + WALL, IY0 + 0.4 + WALL, Z_CASE_TOP - LIP_DEPTH - 1, IX1 - 0.4 - WALL, IY1 - 0.4 - WALL, Z_CASE_TOP + 1, 2.0)])
ladds = [lid, lip]
for (side, ex, ey) in EARS:          # ears: in the lid plane they merge with the plate, below it they hang outside the wall
    ladds.append(ear_solid(side, ex, ey, Z_CASE_TOP, Z_CASE_TOP + WALL, (OX0 + 2.0) if side < 0 else (OX1 - 2.0)))
    ladds.append(ear_solid(side, ex, ey, Z_CASE_TOP - EAR_DROP, Z_CASE_TOP + 0.1, (OX0 - 0.3) if side < 0 else (OX1 + 0.3)))
# OLED mount (module hangs under the lid, glass looks through the window): two screw posts on the header side,
# two peg posts on the other side; every post tip is cut flat where the glass sits beside it
ox, oy = X(OLED_X), Y(OLED_Y)
zp = Z_CASE_TOP - OLED_POST_H                   # module PCB front face
oled_posts = []
for sx_ in (-1, 1):
    hx = ox + sx_ * OLED_HOLE_DX / 2
    hy = oy + OLED_HOLE_DY / 2                  # header side (toward the interface wall), glass on the -Y side
    tip = cut(cyl(hx, hy, zp, zp + OLED_TIP + 0.1, OLED_POST_R), [box(hx - 6, hy - 6, zp - 1, hx + 6, hy - OLED_FLAT_POST, zp + OLED_TIP + 1)])
    wallcut = [box(hx - 6, hy + OLED_FLAT_WALL, zp - 1, hx + 6, hy + 6, Z_CASE_TOP + 1),          # interface wall
               box(IX0 + LIP_INSET - 9, hy - 6, zp - 1, IX0 + LIP_INSET, hy + 6, Z_CASE_TOP + 1)]   # end wall
    oled_posts += [cut(cyl(hx, hy, zp + OLED_TIP, Z_CASE_TOP + 0.1, OLED_POST_R), wallcut), cut(tip, wallcut)]
    hy = oy - OLED_HOLE_DY / 2                  # far side, glass on the +Y side
    tip = cut(cyl(hx, hy, zp, zp + OLED_TIP + 0.1, OLED_PEG_POST_R), [box(hx - 6, hy + OLED_FLAT_PEG, zp - 1, hx + 6, hy + 6, zp + OLED_TIP + 1)])
    oled_posts += [cyl(hx, hy, zp + OLED_TIP, Z_CASE_TOP + 0.1, OLED_PEG_POST_R), tip, cyl(hx, hy, zp - OLED_PEG_H, zp + 0.1, OLED_PEG_D / 2)]
for _p in oled_posts:                            # every post stays inside the lip outline (else it sits on the base wall)
    _b = _p.GetBoundingBox(True)
    assert _b.Min.X >= IX0 + LIP_INSET - 0.01 and _b.Max.Y <= IY1 - LIP_INSET + 0.01, "OLED post outside the lid lip"
ladds += oled_posts
lid = union(ladds)
lcuts = []
lcuts.append(box(ox - OLED_WIN_W / 2, oy + OLED_WIN_DY - OLED_WIN_H / 2, Z_CASE_TOP - 1, ox + OLED_WIN_W / 2, oy + OLED_WIN_DY + OLED_WIN_H / 2, Z_CASE_TOP + WALL + 1))
for sx_ in (-1, 1):                              # pilot holes for M3 x 5 in the header-side posts, from the post tip
    lcuts.append(cyl(ox + sx_ * OLED_HOLE_DX / 2, oy + OLED_HOLE_DY / 2, zp - 1, zp + OLED_PILOT_DEPTH, OLED_PILOT_D / 2))
    lcuts.append(cyl(ox + sx_ * OLED_HOLE_DX / 2, oy + OLED_HOLE_DY / 2, zp - 1, zp + OLED_LEAD_DEPTH, OLED_LEAD_D / 2))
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
        vy1 = fy + 9
        for sx_ in (-1, 1):                      # slots that would run into an OLED peg post stop short of it
            px, py = ox + sx_ * OLED_HOLE_DX / 2, oy - OLED_HOLE_DY / 2
            if abs(vx - px) < OLED_PEG_POST_R + VENT_W / 2 + 0.6 and fy - 9 < py < fy + 9 + OLED_PEG_POST_R + 0.8:
                vy1 = min(vy1, py - OLED_PEG_POST_R - 0.8)
        lcuts.append(box(vx - VENT_W / 2, fy - 9, Z_CASE_TOP - 1, vx + VENT_W / 2, vy1, Z_CASE_TOP + WALL + 1))
lid = cut(lid, lcuts)

# Inlaid labels and accents in the lid's outer face (see ACCENTS).  acc(z0, d) builds every shape once as the visible
# inlay and once, taller, as the pocket cutter.
def lid_accents(z0, d):
    a = []
    def T(s, bx, by, h, maxw=None): a.extend(text_solids(s, X(bx), Y(by), h, z0, d, maxw))
    # ports and buttons along the interface edge, each over its opening in the wall
    T("QWIIC", (feat("J5")[0] + feat("J6")[0]) / 2, 1.3, 3.4)
    T("USB", EP["usb_c"]["x"], 1.3, 3.4)
    T("SD", EP["microsd"]["x"], 1.3, 3.4)
    for name, b in zip(("A", "B", "C"), EP["buttons"][:3]): T(name, b["x"], 1.3, 3.4)
    T("RST", EP["buttons"][3]["x"] - 1.2, 1.3, 3.4, 8.0)
    T("BOOT", EP["buttons"][4]["x"] + 1.0, 1.3, 3.4, 10.6)
    # frame around the OLED window
    wx0, wx1 = ox - OLED_WIN_W / 2, ox + OLED_WIN_W / 2
    wy0, wy1 = oy + OLED_WIN_DY - OLED_WIN_H / 2, oy + OLED_WIN_DY + OLED_WIN_H / 2
    a.append(cut(rounded_box(wx0 - 2.4, wy0 - 2.4, z0, wx1 + 2.4, wy1 + 2.4, z0 + d, 2.4),
                 [rounded_box(wx0 - 1.0, wy0 - 1.0, z0 - 1, wx1 + 1.0, wy1 + 1.0, z0 + d + 1, 1.0)]))
    # mains strip: AC IN -> relay contact -> AC OUT, at the two cord ends
    fy, lw = Y(71.0), 1.6
    T("AC IN", 21.0, 71.0, 6.0); T("AC OUT", 124.0, 71.0, 6.0)
    T("20 A MAX", 124.0, 79.0, 3.4)
    a.append(bar_solid(37.0, fy, 62.0, fy, lw, z0, d)); a.append(cyl(62.0, fy, z0, z0 + d, 1.6))
    a.append(bar_solid(62.0, fy, 75.5, fy + 5.5, lw, z0, d))                      # open contact
    a.append(cyl(78.0, fy, z0, z0 + d, 1.6)); a.append(bar_solid(78.0, fy, 99.0, fy, lw, z0, d))
    a.append(poly_solid([(98.5, fy + 2.8), (98.5, fy - 2.8), (104.5, fy)], z0, d))  # arrow head toward AC OUT
    T("ESP32-RELAY-B", 73.0, 80.0, 4.5)
    bx, by, k = 42.0, Y(80.0), 1.0                                               # lightning bolt left of the name
    a.append(poly_solid([(bx + 1.2 * k, by + 3.6 * k), (bx - 2.2 * k, by - 0.5 * k), (bx - 0.2 * k, by - 0.5 * k),
                         (bx - 1.2 * k, by - 3.6 * k), (bx + 2.2 * k, by + 0.5 * k), (bx + 0.2 * k, by + 0.5 * k)], z0, d))
    a = [b for b in a if b]
    for b in a:                                  # text / extrusion solids can come out inside-out, which breaks the boolean
        if b.SolidOrientation == rg.BrepSolidOrientation.Inward: b.Flip()
    return a

lid_accent = []
if ACCENTS:
    zt = Z_CASE_TOP + WALL
    lid_accent = lid_accents(zt - INLAY, INLAY)
    _v0 = lid.GetVolume()
    lid = cut(lid, lid_accents(zt - INLAY, INLAY + 1.0))
    _va = sum(b.GetVolume() for b in lid_accent)
    assert abs((_v0 - lid.GetVolume()) - _va) < 0.02 * _va + 1.0, "lid inlay pockets do not match the accents (%.0f vs %.0f mm3)" % (_v0 - lid.GetVolume(), _va)
    for b in lid_accent: add(b, "CASE::LID_ACCENT", COL_ACCENT)
add(lid, "CASE::LID", COL_BODY)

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
    add(bar, "CASE::CLAMP", COL_ACCENT if ACCENTS else COL_BODY)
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

def export_stl(brep, name, flip=False, ref=None):
    """Mesh one part (or a list of solids), lay it flat on the bed (flip = turn it upside down about the X axis), move
    its bounding-box corner to the origin and write case/stl/<name>.stl.  ref = the mesh of the part this one belongs
    to: it is then placed with that part's transform, so both files line up as one multi-part object in the slicer.
    Returns the placed mesh."""
    if isinstance(brep, (list, tuple)):
        m = rg.Mesh()
        for b in brep: m.Append(brep_to_mesh(b))
    else:
        m = brep_to_mesh(brep)
    if flip:
        m.Transform(rg.Transform.Rotation(math.pi, rg.Vector3d.XAxis, rg.Point3d.Origin))
    if ref is None:
        bb = m.GetBoundingBox(True)
        export_stl.shift = rg.Transform.Translation(-bb.Min.X, -bb.Min.Y, -bb.Min.Z)
    m.Transform(export_stl.shift)
    bb = m.GetBoundingBox(True)
    if not os.path.isdir(STL_DIR): os.makedirs(STL_DIR)
    write_stl(m, os.path.join(STL_DIR, name + ".stl"), "ESP32-Relay-B " + name)
    size = (bb.Max.X - bb.Min.X, bb.Max.Y - bb.Min.Y, bb.Max.Z - bb.Min.Z)
    print("  %-28s %6d tri  %s  %.1f x %.1f x %.1f mm" % (name + ".stl", m.Faces.Count, "closed" if m.IsClosed else "OPEN!", size[0], size[1], size[2]))
    return m

if EXPORT_STL:
    print("STL export -> " + STL_DIR)
    export_stl(base, "esp32_relay_b_base")                   # floor already on Z = 0
    _lid_mesh = export_stl(lid, "esp32_relay_b_lid", flip=True)   # outer face down, lip + OLED posts up
    if lid_accent:                                           # same placement as the lid: load both as ONE object, second filament
        export_stl(lid_accent, "esp32_relay_b_lid_accent", flip=True, ref=_lid_mesh)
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
# OLED fit: lid skin over the pilot holes, module inside the walls, clear of the PSU body, header clear of J7
_ox0, _ox1 = OLED_X - OLED_PCB_W / 2, OLED_X + OLED_PCB_W / 2
_oy0, _oy1 = OLED_Y - OLED_PCB_H / 2, OLED_Y + OLED_PCB_H / 2
_ps1_y = GEO["features"]["PS1"]["y"] - 11.2      # IRM-10 body edge (pin 1 row is 11.2 mm inside the 25.4 mm body)
assert OLED_POST_H >= OLED_GLASS + 0.1, "OLED post height"
assert OLED_POST_H + WALL - OLED_PILOT_DEPTH >= 0.69, "OLED pilot hole breaks through the lid"
assert OLED_PILOT_DEPTH >= OLED_SCREW_LEN - 1.6 + 0.3, "OLED screw bottoms out in its pilot"
assert OLED_FLAT_WALL - OLED_PILOT_D / 2 >= 0.35, "no plastic left between the OLED pilot and the wall"
_qw = (GEO["features"]["J5"]["x"] + GEO["features"]["J6"]["x"]) / 2
assert all(abs(OLED_X + s * OLED_HOLE_DX / 2 - _qw) > 11 for s in (-1, 1)), "inlaid label over an OLED pilot (thin skin)"
assert _ox0 >= -GAP + 0.2 and _oy0 >= -GAP_IF - OLED_RELIEF + 0.1, "OLED module hits a wall"
_ps1_gap = HEADROOM - 21.5 - (OLED_POST_H + 1.6)   # PSU top -> back of the module PCB
assert _oy1 <= _ps1_y - 0.3 or _ps1_gap >= OLED_BACK + 0.3, "OLED module hits the PSU (gap %.2f)" % _ps1_gap
assert _oy0 - (-GAP_IF + LIP_INSET + WALL) >= 0.5, "OLED PCB under the lid lip"
assert OLED_X + 5.1 <= GEO["features"]["J7"]["x"] - 2.95 - 0.2, "OLED header over J7"
print("  OLED 1.3in: PCB x %.2f..%.2f y %.2f..%.2f (board coords), PSU body from y %.1f (%.1f mm under the module PCB), glass %.1f mm below the lid face" %
      (_ox0, _ox1, _oy0, _oy1, _ps1_y, _ps1_gap, OLED_POST_H - OLED_GLASS + WALL))
print("  oled  M3 x %d: 1.6 mm PCB under the head, %.1f mm self-threaded into a %.1f mm pilot (%.1f deep, %.1f mm of lid left)" %
      (OLED_SCREW_LEN, OLED_SCREW_LEN - 1.6, OLED_PILOT_D, OLED_PILOT_DEPTH, OLED_POST_H + WALL - OLED_PILOT_DEPTH))
print("Hardware: 12 x brass heat-set insert M3 x 5.7 (4.0 mm hole), 12 x M3 x 8 socket head cap screw, 2 x M3 x 5 (self-thread into the OLED posts).")
