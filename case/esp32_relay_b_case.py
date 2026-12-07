#! python 3
"""ESP32-Relay-B enclosure - Rhino 8 / 9 Python (RhinoCommon) script.

Run inside Rhino 8 or 9 (ScriptEditor > open this file > Run) with the document units set to millimetres, or from a shell
with Rhino running:  "/Applications/Rhino 8.app/Contents/Resources/bin/rhinocode" script <path to this file>
(the path must not contain spaces: symlink the project folder somewhere like /tmp/relayb first).
It reads board_geometry.json (written by tools/build_pcb.py next to this script) and builds, on CASE::* layers:

  * BASE   - tray: floor, walls, 4 board standoffs (M3 heat-set inserts, the board is screwed down with 4 x M3 x 8 inside
             the case), 4 lid ears outside the end walls (inserts; the lid screws never pass the board), cord entries through both end walls with clamp-bar strain-relief bosses on the
             OUTSIDE of the walls (AC in at X-, AC out at X+; inside, the terminal blocks sit right at the board edge),
             a thin "interface" wall on the LV side (Y+) with the USB-C opening, the
             microSD slot + finger notch, five flush "diving board" tongues over the side-actuated switches (A/B/C,
             RESET, BOOT: cut into the wall, leaning 45 deg so they print without support, see BTN_* below), two
             openings for the Qwiic jacks J5/J6 (external I2C sensors; the lid OLED uses the internal J7 port), an antenna blister
             (the WROOM antenna overhangs the board edge), vent slots over the PSU / relay, a barrier rib on the floor
             under the HV/LV slot line (stops 2.5 mm below the board so clipped THT leads clear it).
  * LID    - plate with a window, 2 screw posts (2 mm, M3 x 5) and 2 locating pegs for a 1.3" SH1106 I2C OLED module, light-pipe holes over the status / RGB LEDs,
             vents, 4 ears with plain through holes for M3 x 10 button head screws (the heads sit on the ears), a tab over
             the antenna blister.
             Everything below the lid plate is trimmed against the base grown by the interface clearances, and the
             script runs an assembly check (boolean intersection + measured gaps lid <-> base).
  * CLAMP  - two strain-relief clamp bars (M3 x 10 screws) for 14/3 SJT cord (OD ~8.6 mm); pockets on the flat face
             drop over the two insert posts of the boss, which locate the bar.
  * BOARD  - 1.6 mm board placeholder.
  * PCB    - the real board with all 3D models, imported from out/ESP32-Relay-B.wrl (set IMPORT_BOARD below; the VRML
             export is a mesh, which is what the board check needs). Falls back to out/ESP32-Relay-B.step for
             display; the board check itself needs the VRML.
             The imported model is then checked against the base, the lid and the display module (board_check).

ASSEMBLY CHECKS: fit_report (lid on base) and board_check (board model in the case) assert on every run, and the STL
export is the last step, so nothing is written when a check fails.  When you add a feature that mates with another
part, give it a clearance parameter and an assert in one of these two checks.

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
# Fasteners: ONE insert everywhere (4 board standoffs, 4 lid ears, 4 cord-clamp posts); board and clamp bars take
# M3 x 8 socket head cap screws, the lid M3 x 10 button heads (ISO 7380-1) that sit on the ears:
# brass heat-set insert M3 x 5.7 mm, ~4.6 mm knurl OD (ruthex RX-M3x5.7 style) in a 4.0 mm hole, and
# M3 x 8 socket head cap screws (DIN 912, black oxide, 2.5 mm hex key) with the heads sunk flush.
INSERT_D, INSERT_DEPTH, INSERT_LEN = 4.0, 7.0, 5.7
SCREW_LEN = 8.0
LID_SCREW_LEN, LID_SCREW_HEAD_D, LID_SCREW_HEAD_H = 10.0, 5.7, 1.65   # M3 x 10 button head, ISO 7380-1
ISO7380_M3_LENGTHS = (6, 8, 10, 12, 16, 20)                           # lengths M3 button head screws are stocked in
HEAD_D, HEAD_DEPTH = 6.0, 3.2         # counterbore for the 5.5 x 3.0 mm cap head (clamp bars)
EAR_R, EAR_OUT, EAR_INSET, EAR_DROP = 4.5, 3.5, 6.0, 3.0   # lid ears on the end walls: radius, centre outside the wall face,
                                      # centre from the long-wall outer face, how far the lid ear hangs below the lid plane
SCREW_CLEAR_D = 3.4
# Lid <-> base interfaces. A printed lid came out ~0.3 % shorter than its base (0.25 mm per end over the 154 mm length), so
# everything that locates the lid lengthwise needs more room than that:
EAR_CLR = 0.5              # hanging part of a lid ear -> end wall outer face. 0.3 jammed on a print whose lid came out 0.3 %
                           # short; 0.5 gives the ears the same play as the lid screws have in their holes (was 0.8)
EAR_Z_CLR = 0.15           # hanging part of a lid ear -> top of the base pilaster (the lid plate seats on the walls first)
LID_SCREW_D = 4.0                     # lid ear holes: 0.5 mm radial play for the M3 screw. No counterbore: a 6.6 mm one, 3.2
                                      # deep, came within 0.2 mm of the end wall and broke out through the flat of the ear drop
HEADROOM = 27.0            # board top -> lid underside (IRM-10 21.5, relay ~20, terminal blocks 15): 3 mm more than the parts
                           # need, so the OLED module can hang over the edge of the power supply instead of hugging the wall
LID_LIP = 1.6              # depth of the 0.6 mm rebate around the top of the base walls
LIP_DEPTH = 3.0            # the lid lip reaches 1.4 mm below that rebate, where it runs along the inner wall faces
LIP_CLR = 0.15             # lip -> inner wall face, per side (0.4 and a 1.6 mm lip never touched the walls: 1.3 mm of slop as printed)
LIP_T = 1.6                # lip thickness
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
BTN_Z = 1.75                                   # side-actuated TS365CA: plunger 3 x 1.5 mm, its centre above the board top
# Buttons: one "diving board" per switch, cut into the interface wall. The tongue leans 45 deg (root low and toward X+, tip
# at the plunger), so every slot edge is a 45 deg overhang at worst and the base still prints floor down without support;
# bending then loads the layers half in tension, half in shear. The outside stays flush, the tongue is thinned from inside.
BTN_TIP, BTN_GAP = 0.9, 0.3                    # plunger tip beyond the board edge (released, from the board model); pad -> tip at rest
BTN_BEAM_T, BTN_BEAM_W, BTN_BEAM_L = 0.8, 3.8, 9.0   # tongue: thickness, width, root -> plunger centre
BTN_SLOT, BTN_RELIEF_D = 0.5, 0.9              # slot round the tongue, round relief holes at the slot ends
BTN_PAD_TIP, BTN_PAD_L, BTN_ROOT = 2.0, 2.0, 1.0   # pad (thicker) beyond / before the plunger centre; thinned zone past the slot ends
BTN_TRAVEL, BTN_FORCE, PETG_E = 0.25, 2.5, 2000.0  # switch travel (not on the product pages: assumed), operating force N, MPa
BTN_LAND, BTN_PAD_MARGIN, BTN_STRAIN_MAX = 0.7, 0.2, 0.010   # least wall left round a flexure, pad beyond the plunger face, root strain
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
OLED_X = 19.0                                   # module centre, KiCad board coords: PCB 1.0 mm inside the end-wall lip, header x 13.9..24.1
OLED_LIP_GAP = 0.5                              # module PCB -> inner face of the lid lip, at least (X and Y)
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

def wall_solid(pts, y0, y1):
    """Closed polygon [(x, z), ...] in the plane of the interface wall, extruded from y0 to y1."""
    b = poly_solid(pts, 0.0, abs(y1 - y0))                      # (x, z) drawn as (x, y), extruded along +Z ...
    b.Transform(rg.Transform.Translation(0, max(y0, y1), 0) * rg.Transform.Rotation(math.pi / 2, rg.Vector3d.XAxis, rg.Point3d.Origin))
    if b.SolidOrientation == rg.BrepSolidOrientation.Inward: b.Flip()
    return b                                                    # ... then turned so that +Z -> -Y and y -> Z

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

for L in ("CASE::BASE", "CASE::LID", "CASE::LID_ACCENT", "CASE::CLAMP", "CASE::BOARD", "CASE::PCB", "CASE::OLED"):
    clear_layer(L)

# ----------------------------------------------------------------------------- BASE
outer = rounded_box(OX0, OY0, 0, OX1, OY1, Z_CASE_TOP, 4.0)
inner = rounded_box(IX0, IY0, WALL, IX1, IY1, Z_CASE_TOP + 1, 4.0 - WALL)
base = cut(outer, [inner])
adds, cuts = [], []
# antenna blister: push the interface wall out where the WROOM antenna overhangs the board edge
ax0, ax1 = X(EP["antenna"]["x0"]) - ANT_MARGIN_L, X(EP["antenna"]["x1"]) + ANT_MARGIN_R
assert ax1 + ANT_WALL_R <= X(EP["usb_c"]["x"]) - USB_W / 2, "antenna blister wall runs into the USB-C opening"
# (the blister walls start AT the inner wall face: they once ran 1 mm into the cavity, 0.4 mm over the board edge - found
# by the board check below)
adds.append(box(ax0 - WALL_IF, IY1, 0, ax1 + ANT_WALL_R, IY1 + ANT_OVERHANG + WALL_IF, Z_CASE_TOP))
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
# buttons: the tongues are cut after everything else, see BUTTON FLEXURES below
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

# ----------------------------------------------------------------------------- BUTTON FLEXURES ("diving boards")
# Tongue coordinates: s along the tongue from the plunger centre toward the tip, n across it.
N_BTN = len(EP["buttons"])
_C45 = math.sqrt(0.5)
BTN_ZC = Z_TOP + BTN_Z
def flex_xz(i, s, n):
    """model (x, z) of tongue point (s, n) of button i"""
    return (X(EP["buttons"][i]["x"]) + (n - s) * _C45, BTN_ZC + (s + n) * _C45)
_S1 = BTN_PAD_TIP                                    # tongue tip
_S0 = -BTN_BEAM_L - BTN_ROOT                         # end of the thinned zone, past the root
_NO = BTN_BEAM_W / 2 + BTN_SLOT                      # outer edge of the slots
_NM = BTN_BEAM_W / 2 + BTN_SLOT / 2                  # slot centre line
_RC = [(-BTN_BEAM_L, sg * _NM) for sg in (-1, 1)]    # relief hole centres at the slot ends
def flex_rect(i, s0, s1, n0, n1):
    return [flex_xz(i, s, n) for (s, n) in ((s0, n0), (s1, n0), (s1, n1), (s0, n1))]
def flex_u(i):
    return [flex_xz(i, s, n) for (s, n) in ((-BTN_BEAM_L, -_NO), (_S1 + BTN_SLOT, -_NO), (_S1 + BTN_SLOT, _NO), (-BTN_BEAM_L, _NO),
                                             (-BTN_BEAM_L, BTN_BEAM_W / 2), (_S1, BTN_BEAM_W / 2), (_S1, -BTN_BEAM_W / 2), (-BTN_BEAM_L, -BTN_BEAM_W / 2))]
def flex_cut(i):
    """everything cut for button i, as convex pieces in the wall plane: the thinned zone with its slots, the relief holes"""
    r = BTN_RELIEF_D / 2
    return [flex_rect(i, _S0, _S1 + BTN_SLOT, -_NO, _NO)] + [flex_rect(i, cs - r, cs + r, cn - r, cn + r) for (cs, cn) in _RC]
def _seg_d(p, a, b):
    ax, ay = b[0] - a[0], b[1] - a[1]; t = max(0.0, min(1.0, ((p[0] - a[0]) * ax + (p[1] - a[1]) * ay) / (ax * ax + ay * ay)))
    return math.hypot(p[0] - a[0] - t * ax, p[1] - a[1] - t * ay)
def _inside(p, poly):
    sg = [(poly[(k + 1) % len(poly)][0] - q[0]) * (p[1] - q[1]) - (poly[(k + 1) % len(poly)][1] - q[1]) * (p[0] - q[0]) for k, q in enumerate(poly)]
    return all(v >= 0 for v in sg) or all(v <= 0 for v in sg)
def poly_gap(A, B):
    """distance between two convex polygons (0 when a corner of one lies in the other)"""
    if any(_inside(q, B) for q in A) or any(_inside(q, A) for q in B): return 0.0
    return min(min(_seg_d(q, B[k], B[(k + 1) % len(B)]) for q in A for k in range(len(B))),
               min(_seg_d(q, A[k], A[(k + 1) % len(A)]) for q in B for k in range(len(A))))
def _wr(x0, x1, z0, z1): return [(x0, z0), (x1, z0), (x1, z1), (x0, z1)]
WALL_OPENINGS = {"USB-C": _wr(ux - USB_W / 2, ux + USB_W / 2, Z_TOP + USB_Z - USB_H / 2, Z_TOP + USB_Z + USB_H / 2),
                 "microSD": _wr(sx - SD_W / 2, sx + SD_W / 2, Z_TOP + SD_Z - SD_H / 2, Z_TOP + SD_Z + SD_H / 2),
                 "microSD notch": _wr(sx - SD_NOTCH_W / 2, sx + SD_NOTCH_W / 2, Z_TOP + SD_Z + SD_H / 2, Z_TOP + SD_Z + SD_H / 2 + SD_NOTCH_H),
                 "Qwiic": _wr(min(qxs) - QW_W / 2, max(qxs) + QW_W / 2, Z_TOP + QW_Z - QW_H / 2, Z_TOP + QW_Z + QW_H / 2),
                 "antenna blister": _wr(ax0 - WALL_IF, ax1 + ANT_WALL_R, 0, Z_CASE_TOP)}
BTN_PAD_T = WALL_IF - (BTN_TIP - GAP_IF + BTN_GAP)   # what is left of the wall at the pad
BTN_DEFL = BTN_GAP + BTN_TRAVEL                      # pad travel at the plunger to close the switch
BTN_STRAIN = 1.5 * BTN_BEAM_T * BTN_DEFL / BTN_BEAM_L ** 2
BTN_K = PETG_E * BTN_BEAM_W * BTN_BEAM_T ** 3 / (4 * BTN_BEAM_L ** 3)   # N/mm at the plunger
BTN_LANDS = {}
for _i in range(N_BTN):
    _cutp = flex_cut(_i)
    assert min(z for _q in _cutp for (_x, z) in _q) >= WALL + 0.5, "button %d: the flexure runs into the floor" % (_i + 1)
    assert max(z for _q in _cutp for (_x, z) in _q) <= Z_CASE_TOP - LID_LIP - 2.0, "button %d: the flexure runs into the lid lip" % (_i + 1)
    assert max(x for _q in _cutp for (x, _z) in _q) <= IX1 - (4.0 - WALL) - 1.0, "button %d: the flexure runs into the case corner" % (_i + 1)
    _others = [("tongue -> " + k, [v]) for k, v in WALL_OPENINGS.items()] + [("between tongues", flex_cut(j)) for j in range(N_BTN) if j != _i]
    for _k, _polys in _others:
        _d = min(poly_gap(a, b) for a in _cutp for b in _polys)
        if _k not in BTN_LANDS or _d < BTN_LANDS[_k][0]: BTN_LANDS[_k] = (_d, _i + 1)
    _reach = (EP["buttons"][_i]["width"] + EP["buttons"][_i]["height"]) / 2 * _C45      # plunger face, seen along / across the tongue
    assert BTN_BEAM_W / 2 - _reach >= BTN_PAD_MARGIN - 1e-9 and min(BTN_PAD_TIP, BTN_PAD_L) - _reach >= BTN_PAD_MARGIN - 1e-9, \
        "button %d: the pad does not cover the plunger face by %.1f mm" % (_i + 1, BTN_PAD_MARGIN)
assert BTN_TIP - GAP_IF + BTN_GAP > 0, "the plunger stops short of the wall: the pad would have to stand proud of the inner face"
assert BTN_PAD_T >= BTN_BEAM_T, "the pad is thinner than the tongue"
assert BTN_TRAVEL <= BTN_TIP - 0.05 - 0.2, "the pad meets the switch housing before the switch closes"   # plunger stands 0.85 mm proud of it
assert BTN_RELIEF_D > BTN_SLOT and BTN_ROOT >= BTN_RELIEF_D / 2, "relief holes: smaller than the slot, or outside the thinned zone"
assert BTN_SLOT >= 0.45, "a slot under 0.45 mm welds shut on a 0.4 mm nozzle"
assert BTN_STRAIN <= BTN_STRAIN_MAX, "button tongue: %.2f %% bending strain at the root, over %.1f %%" % (BTN_STRAIN * 100, BTN_STRAIN_MAX * 100)
for _k, (_d, _i) in BTN_LANDS.items():
    assert _d >= BTN_LAND - 1e-9, "%s: %.2f mm of wall left at button %d, under %.1f" % (_k, _d, _i, BTN_LAND)
# Cut in four passes so that no cutter face lies in a face that is already there: the slots, the relief holes, then the
# thinned zone (root zone full width, the rest ending in the middle of the slots) and last the shallower pad pocket.
_yi = IY1 - 0.2                                      # start just inside the cavity (the H2 standoff is 0.8 mm behind the wall)
def _plan(i, s_end):
    """thinned zone in the wall plane: full width past the slot ends, then narrowed to the slot centre lines"""
    sw = -BTN_BEAM_L + 0.2
    return [flex_xz(i, s, n) for (s, n) in ((_S0, -_NO), (sw, -_NO), (sw, -_NM), (s_end, -_NM), (s_end, _NM), (sw, _NM), (sw, _NO), (_S0, _NO))]
base = cut(base, [wall_solid(flex_u(i), _yi, OY1 + 1) for i in range(N_BTN)])
base = cut(base, [cyl_y(flex_xz(i, cs, cn)[0], flex_xz(i, cs, cn)[1], _yi, OY1 + 1, BTN_RELIEF_D / 2) for i in range(N_BTN) for (cs, cn) in _RC])
base = cut(base, [wall_solid(_plan(i, -BTN_PAD_L), _yi, OY1 - BTN_BEAM_T) for i in range(N_BTN)])
base = cut(base, [wall_solid(flex_rect(i, -BTN_PAD_L - 0.5, _S1 + BTN_SLOT / 2, -_NM, _NM), _yi, IY1 + BTN_TIP - GAP_IF + BTN_GAP) for i in range(N_BTN)])
assert base.IsSolid and base.IsValid, "the base is not a closed solid after the button flexures"

def flex_report(base):
    """The tongues as built: every slot open and as wide as drawn (5 places per tongue), the wall left at the tongue,
    its root and the pad.  Slot width = twice the distance from a point on the slot centre line to the base; thickness =
    the length of a line through the wall that lies inside the base."""
    ym = OY1 - BTN_BEAM_T / 2
    w, t = [], {"beam": [], "root": [], "pad": []}
    for i in range(N_BTN):
        for (s, n) in (((_S1 - BTN_BEAM_L) / 2, -_NM), ((_S1 - BTN_BEAM_L) / 2, _NM), (_S1 + BTN_SLOT / 2, 0.0), (-BTN_BEAM_L + 1.0, -_NM), (-BTN_BEAM_L + 1.0, _NM)):
            x, z = flex_xz(i, s, n); p = pt(x, ym, z)
            assert not base.IsPointInside(p, 0.001, True), "button %d: a slot is not open" % (i + 1)
            w.append(2 * p.DistanceTo(base.ClosestPoint(p)))
        for tag, s in (("beam", -(BTN_BEAM_L + BTN_PAD_L) / 2), ("root", -BTN_BEAM_L - BTN_ROOT / 2), ("pad", 0.0)):
            x, z = flex_xz(i, s, 0.0)
            ok, _crv, hits = rg.Intersect.Intersection.CurveBrep(rg.LineCurve(pt(x, IY1 - 0.15, z), pt(x, OY1 + 1.5, z)), base, TOL)
            ys = sorted(h.Y for h in (hits or []))
            assert len(ys) >= 2, "button %d: no wall at the tongue %s" % (i + 1, tag)
            t[tag].append(ys[-1] - ys[0])
    print("Button flexures, %d tongues measured on the built base:" % N_BTN)
    print("  %-72s %.2f .. %.2f mm  (drawn %.2f)" % ("slot width, 5 places per tongue", min(w), max(w), BTN_SLOT))
    for tag, label, want in (("beam", "(mid length)", BTN_BEAM_T), ("root", "root, past the slot ends", BTN_BEAM_T), ("pad", "pad, over the plunger", BTN_PAD_T)):
        print("  %-72s %.2f .. %.2f mm  (drawn %.2f)" % ("wall left at the tongue " + label, min(t[tag]), max(t[tag]), want))
        assert all(abs(v - want) < 0.02 for v in t[tag]), "tongue %s thickness is off: %s" % (tag, t[tag])
    assert all(abs(v - BTN_SLOT) < 0.02 for v in w), "a button slot is not %.2f mm wide: %s" % (BTN_SLOT, w)
    for k in sorted(BTN_LANDS):
        print("  %-72s min %.2f mm  (button %d, need %.1f)" % ("wall left, " + k, BTN_LANDS[k][0], BTN_LANDS[k][1], BTN_LAND))
    print("  %-72s %.2f mm at the plunger (%.2f gap + %.2f travel, the travel assumed)" % ("pad travel to close the switch", BTN_DEFL, BTN_GAP, BTN_TRAVEL))
    print("  %-72s %.2f %% at the root (limit %.1f %%), %.1f N/mm: %.1f N for the tongue + %.1f N for the switch" % (
        "bending strain / stiffness (PETG, E %.0f MPa)" % PETG_E, BTN_STRAIN * 100, BTN_STRAIN_MAX * 100, BTN_K, BTN_K * BTN_DEFL, BTN_FORCE))
flex_report(base)
add(base, "CASE::BASE", COL_BODY)

# ----------------------------------------------------------------------------- LID
# plate, plus a tab over the antenna blister of the base (same footprint as the blister walls)
plate = union([rounded_box(OX0, OY0, Z_CASE_TOP, OX1, OY1, Z_CASE_TOP + WALL, 4.0),
               box(ax0 - WALL_IF, IY1 - 1, Z_CASE_TOP, ax1 + ANT_WALL_R, IY1 + ANT_OVERHANG + WALL_IF, Z_CASE_TOP + WALL)])
# KEEP-OUT = the base grown by the interface clearances. Everything that hangs below the lid plate (lip, ear drops,
# display posts) is drawn oversize where it meets the base and then cut with this solid, so no lid feature can end up
# closer to the base than its clearance: walls grown EAR_CLR outward and LIP_CLR inward, pilasters grown EAR_Z_CLR upward.
_k0, _k1 = Z_CASE_TOP - LIP_DEPTH - 3, Z_CASE_TOP + 0.5
keepout = [cut(rounded_box(OX0 - EAR_CLR, OY0 - EAR_CLR, _k0, OX1 + EAR_CLR, OY1 + EAR_CLR, _k1, 4.0 + EAR_CLR),
               [rounded_box(IX0 + LIP_CLR, IY0 + LIP_CLR, _k0 - 1, IX1 - LIP_CLR, IY1 - LIP_CLR, _k1 + 1, 4.0 - WALL - LIP_CLR)])]
# the two side walls of the antenna blister stand 1 mm proud of the inner wall face (found by the assembly check below)
keepout.append(box(ax0 - WALL_IF - LIP_CLR, IY1 - 1 - LIP_CLR, _k0, ax0 + LIP_CLR, IY1 + 1, _k1))
keepout.append(box(ax1 - LIP_CLR, IY1 - 1 - LIP_CLR, _k0, ax1 + ANT_WALL_R + LIP_CLR, IY1 + 1, _k1))
for (side, ex, ey) in EARS:
    _r = EAR_R + 1.5
    keepout.append(union([cyl(ex, ey, _k0, Z_CASE_TOP - EAR_DROP + EAR_Z_CLR, _r),
                          box(ex, ey - _r, _k0, OX0 if side < 0 else OX1, ey + _r, Z_CASE_TOP - EAR_DROP + EAR_Z_CLR)]))
def hang(solid):
    """a solid below the lid plate, trimmed to the keep-out"""
    return cut(solid, keepout)
_ov = 0.4                                        # oversize into the base before trimming (no coincident faces in the booleans)
lip = hang(cut(rounded_box(IX0 - _ov, IY0 - _ov, Z_CASE_TOP - LIP_DEPTH, IX1 + _ov, IY1 + _ov, Z_CASE_TOP + 0.1, 4.0 - WALL + _ov),
               [rounded_box(IX0 + LIP_CLR + LIP_T, IY0 + LIP_CLR + LIP_T, Z_CASE_TOP - LIP_DEPTH - 1, IX1 - LIP_CLR - LIP_T, IY1 - LIP_CLR - LIP_T, Z_CASE_TOP + 1, 0.5)]))
ladds = [plate, lip]
for (side, ex, ey) in EARS:          # ears: in the lid plane they merge with the plate, below it they hang outside the wall
    ladds.append(ear_solid(side, ex, ey, Z_CASE_TOP, Z_CASE_TOP + WALL, (OX0 + 2.0) if side < 0 else (OX1 - 2.0)))
    ladds.append(hang(ear_solid(side, ex, ey, Z_CASE_TOP - EAR_DROP - 0.5, Z_CASE_TOP + 0.1, OX0 if side < 0 else OX1)))
# OLED mount (module hangs under the lid, glass looks through the window): two screw posts on the header side,
# two peg posts on the other side; every post tip is cut flat where the glass sits beside it
ox, oy = X(OLED_X), Y(OLED_Y)
zp = Z_CASE_TOP - OLED_POST_H                   # module PCB front face
oled_posts = []
for sx_ in (-1, 1):
    hx = ox + sx_ * OLED_HOLE_DX / 2
    hy = oy + OLED_HOLE_DY / 2                  # header side (toward the interface wall), glass on the -Y side
    tip = cut(cyl(hx, hy, zp, zp + OLED_TIP + 0.1, OLED_POST_R), [box(hx - 6, hy - 6, zp - 1, hx + 6, hy - OLED_FLAT_POST, zp + OLED_TIP + 1)])
    oled_posts += [cyl(hx, hy, zp + OLED_TIP, Z_CASE_TOP + 0.1, OLED_POST_R), tip]
    hy = oy - OLED_HOLE_DY / 2                  # far side, glass on the +Y side
    tip = cut(cyl(hx, hy, zp, zp + OLED_TIP + 0.1, OLED_PEG_POST_R), [box(hx - 6, hy + OLED_FLAT_PEG, zp - 1, hx + 6, hy + 6, zp + OLED_TIP + 1)])
    oled_posts += [cyl(hx, hy, zp + OLED_TIP, Z_CASE_TOP + 0.1, OLED_PEG_POST_R), tip, cyl(hx, hy, zp - OLED_PEG_H, zp + 0.1, OLED_PEG_D / 2)]
for _p in oled_posts:                            # every post stands free inside the lip (inner faces), never on or under it
    _b = _p.GetBoundingBox(True)
    assert _b.Min.X >= IX0 + LIP_CLR + LIP_T + 0.15 and _b.Max.Y <= IY1 - LIP_CLR - LIP_T - 0.15, "OLED post touches the lid lip"
ladds += [hang(_p) for _p in oled_posts]
lid = union(ladds)
lcuts = []
lcuts.append(box(ox - OLED_WIN_W / 2, oy + OLED_WIN_DY - OLED_WIN_H / 2, Z_CASE_TOP - 1, ox + OLED_WIN_W / 2, oy + OLED_WIN_DY + OLED_WIN_H / 2, Z_CASE_TOP + WALL + 1))
for sx_ in (-1, 1):                              # pilot holes for M3 x 5 in the header-side posts, from the post tip
    lcuts.append(cyl(ox + sx_ * OLED_HOLE_DX / 2, oy + OLED_HOLE_DY / 2, zp - 1, zp + OLED_PILOT_DEPTH, OLED_PILOT_D / 2))
    lcuts.append(cyl(ox + sx_ * OLED_HOLE_DX / 2, oy + OLED_HOLE_DY / 2, zp - 1, zp + OLED_LEAD_DEPTH, OLED_LEAD_D / 2))
for ref in ("SLED1", "NP1"):
    lx, ly, _ = feat(ref)
    lcuts.append(cyl(lx, ly, Z_CASE_TOP - 1, Z_CASE_TOP + WALL + 1, LED_HOLE_D / 2))
for (side, ex, ey) in EARS:          # plain clearance hole: the button head sits on the ear's top face
    lcuts.append(cyl(ex, ey, Z_CASE_TOP - EAR_DROP - 1, Z_CASE_TOP + WALL + 1, LID_SCREW_D / 2))
LID_HEAD_SEAT = (LID_SCREW_HEAD_D - LID_SCREW_D) / 2 - (LID_SCREW_D - 3.0) / 2      # narrowest seat round the hole, screw hard over
assert LID_SCREW_LEN in ISO7380_M3_LENGTHS, "M3 x %g is not a standard button head length" % LID_SCREW_LEN
assert LID_HEAD_SEAT >= 0.3, "lid screw head: %.2f mm of seat left round the hole" % LID_HEAD_SEAT
assert EAR_R - LID_SCREW_HEAD_D / 2 - (LID_SCREW_D - 3.0) / 2 >= 0.5, "lid screw head reaches the rim of the ear"
assert EAR_OUT - LID_SCREW_D / 2 >= EAR_CLR + 0.8, "lid screw hole breaks out through the flat of the ear drop"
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

# ----------------------------------------------------------------------------- ASSEMBLY CHECK: lid against base
def fit_report(lid, base):
    """Boolean intersection lid x base (must be empty) and the measured clearance of every lid feature below the lid
    plane: closest distance from the lid surface to the base, per interface.  Returns {interface: (min distance, n)}."""
    vol = 0.0
    try:
        for b in (rg.Brep.CreateBooleanIntersection([lid], [base], TOL) or []):
            vol += abs(b.GetVolume())
    except Exception as e:
        print("  boolean intersection failed: %s" % e)
    m = rg.Mesh()
    mp = rg.MeshingParameters(); mp.MaximumEdgeLength = 1.5; mp.MinimumEdgeLength = 0.05; mp.Tolerance = 0.01; mp.RefineGrid = True
    for piece in rg.Mesh.CreateFromBrep(lid, mp) or []: m.Append(piece)
    seen, res, inside, bad = set(), {}, 0, []
    def note(name, p):
        d = p.DistanceTo(base.ClosestPoint(p))
        mn, n, at = res.get(name, (1e9, 0, None)); res[name] = (d, n + 1, p) if d < mn else (mn, n + 1, at)
    lx0, lx1 = ox - OLED_HOLE_DX / 2 - 4, ox + OLED_HOLE_DX / 2 + 4      # the four display posts
    ly0, ly1 = oy - OLED_HOLE_DY / 2 - 4, oy + OLED_HOLE_DY / 2 + 4
    for v in m.Vertices:
        if v.Z > Z_CASE_TOP - 0.02: continue
        k = (round(v.X, 2), round(v.Y, 2), round(v.Z, 2))
        if k in seen: continue
        seen.add(k); p = rg.Point3d(v.X, v.Y, v.Z)
        if base.IsPointInside(p, 0.001, True):
            inside += 1; bad.append(p)
        if p.X < OX0 or p.X > OX1:
            note("ear drop -> pilaster top / wall (true gap)", p)
            note("ear drop -> end wall, sideways", rg.Point3d(p.X, p.Y, Z_CASE_TOP - 0.4))
        elif lx0 < p.X < lx1 and ly0 < p.Y < ly1 and p.X > IX0 + LIP_CLR + LIP_T + 0.1 and p.Y < IY1 - LIP_CLR - LIP_T - 0.1:
            note("display posts -> base", p)
        elif p.Z < Z_CASE_TOP - LID_LIP - 0.1:
            note("lip -> inner wall face", p)
        else:
            note("lip -> rebate at the wall top", p)
    return vol, inside, len(seen), res, bad
_vol, _inside, _n, _fit, _bad = fit_report(lid, base)
print("Assembly check, lid on base (%d surface points below the lid plane):" % _n)
print("  boolean intersection lid x base: %.3f mm3, points inside the base: %d" % (_vol, _inside))
for _k in sorted(_fit):
    print("  %-44s min %.2f mm  (%d points, tightest at board x %.1f y %.1f, %.1f mm under the lid)" %
          (_k, _fit[_k][0], _fit[_k][1], _fit[_k][2].X, BH - _fit[_k][2].Y, Z_CASE_TOP - _fit[_k][2].Z))
for _p in _bad[:8]:
    print("  INSIDE THE BASE: board x %.2f y %.2f, %.2f mm under the lid" % (_p.X, BH - _p.Y, Z_CASE_TOP - _p.Z))
assert _vol < 0.05 and _inside == 0, "lid and base interfere"
assert _fit["lip -> inner wall face"][0] >= LIP_CLR - 0.02, "lip closer to the wall than LIP_CLR"
assert _fit["ear drop -> end wall, sideways"][0] >= EAR_CLR - 0.02, "ear closer to the end wall than EAR_CLR"
assert _fit["ear drop -> pilaster top / wall (true gap)"][0] >= EAR_Z_CLR - 0.02, "ear closer to the pilaster than EAR_Z_CLR"
assert _fit["display posts -> base"][0] >= 1.0, "display post near the base"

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

# ----------------------------------------------------------------------------- display module (reference part, not printed)
# Built in the module's own frame: origin at the PCB centre on its FRONT face, +Z out of the glass, +Y toward the header
# edge.  Measured on the part: PCB outline, hole pattern, glass height.  From the listing / typical for this module: glass
# outline, active area, header position.  The header is drawn as the right-angle one the lid needs (pins along the back
# of the PCB, away from the header edge); OLED_BACK is the allowance for the parts on the back, drawn as one slab.
def oled_module():
    hw, hh, t = OLED_PCB_W / 2, OLED_PCB_H / 2, 1.6
    pcb = cut(rounded_box(-hw, -hh, -t, hw, hh, 0, 1.0),
              [cyl(sx_ * OLED_HOLE_DX / 2, sy_ * OLED_HOLE_DY / 2, -t - 1, 1, OLED_HOLE_D / 2) for sx_ in (-1, 1) for sy_ in (-1, 1)])
    gy0 = -OLED_HOLE_DY / 2 + OLED_FLAT_PEG                  # glass: 34.5 x 23, its far edge at the flats of the peg posts
    glass = box(-17.25, gy0, 0, 17.25, gy0 + 23.0, OLED_GLASS)
    active = box(-14.7, OLED_WIN_DY - 7.35, OLED_GLASS, 14.7, OLED_WIN_DY + 7.35, OLED_GLASS + 0.02)   # 29.4 x 14.7 lit area
    back = box(-hw + 4, -hh + 1, -t - OLED_BACK, hw - 4, hh - 5, -t)
    hy = hh - 1.8                                            # header row, between the two holes on the header edge
    parts = [(pcb, (20, 60, 130), "pcb"), (glass, (15, 15, 18), "glass"), (active, (60, 130, 200), "active area"),
             (back, (70, 70, 70), "back parts allowance"),
             (box(-5.08, hy - 1.27, -t - 2.54, 5.08, hy + 1.27, -t), (25, 25, 25), "header body")]
    for i in range(4):
        px = (i - 1.5) * 2.54
        pin = union([box(px - 0.32, hy - 0.32, -t - 1.59, px + 0.32, hy + 0.32, 1.0),             # through the PCB, solder side stub
                     box(px - 0.32, hy - 1.27 - 6.0, -t - 1.59, px + 0.32, hy + 0.32, -t - 0.95)])  # leg along the back
        parts.append((pin, (210, 180, 90), "pin"))
    return parts
OLED_PARTS = oled_module()
_place = rg.Transform.Translation(ox, oy, zp)
for (_b, _c, _n) in OLED_PARTS:
    _d = _b.DuplicateBrep(); _d.Transform(_place); add(_d, "CASE::OLED", _c)
    if _n != "active area":                                  # the module must go onto its posts without touching the lid
        _v = sum(abs(_i.GetVolume()) for _i in (rg.Brep.CreateBooleanIntersection([_d], [lid], TOL) or []))
        assert _v < 0.01, "display module (%s) interferes with the lid: %.2f mm3" % (_n, _v)
print("Display module on the lid posts: no interference with the lid (%d solids checked)" % (len(OLED_PARTS) - 1))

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

# ----------------------------------------------------------------------------- ASSEMBLY CHECK: real board in the case
def board_check(meshes):
    """The imported board model (every part's 3D model) against the base, the lid and the display module's envelope:
    no board point inside a case part, no surface crossing (mesh x mesh), and the measured clearances per region.
    The board resting on its standoffs is the one contact that is allowed."""
    bm = rg.Mesh()
    for m in meshes:
        if m: bm.Append(m)
    seen, pts = set(), []
    for v in bm.Vertices:
        k = (round(v.X * 5), round(v.Y * 5), round(v.Z * 5))
        if k not in seen:
            seen.add(k); pts.append(rg.Point3d(v.X, v.Y, v.Z))
    def seat(p):                                     # underside of the board (copper, mask, silk) on a standoff top
        return Z_BOARD - 0.12 < p.Z < Z_BOARD + 0.02 and any((p.X - hx) ** 2 + (p.Y - hy) ** 2 < (STANDOFF_R + 0.5) ** 2 for (hx, hy) in HOLES)
    def near(p):                                     # nearest reference designator, for the report
        return min(GEO["features"], key=lambda r: (X(GEO["features"][r]["x"]) - p.X) ** 2 + (Y(GEO["features"][r]["y"]) - p.Y) ** 2)
    mp = rg.MeshingParameters(); mp.MaximumEdgeLength = 1.5; mp.MinimumEdgeLength = 0.05; mp.Tolerance = 0.01; mp.RefineGrid = True
    res, inside, cross = {}, [], []
    def note(name, d, p):
        mn, n, at = res.get(name, (1e9, 0, None)); res[name] = (d, n + 1, p) if d < mn else (mn, n + 1, at)
    for part, brep in (("base", base), ("lid", lid)):
        cm = rg.Mesh()
        for piece in rg.Mesh.CreateFromBrep(brep, mp) or []: cm.Append(piece)
        for p in pts:
            if seat(p): continue
            d = p.DistanceTo(cm.ClosestPoint(p))
            if d < STANDOFF_R + 1 and brep.IsPointInside(p, 0.01, True): inside.append((part, p))
            if part == "lid": note("parts -> lid", d, p)
            elif p.Z < Z_BOARD - 0.12: note("leads under the board -> floor / rib / standoffs", d, p)
            elif p.Z < Z_TOP + 0.12: note("board edge -> walls", d, p)
            elif IX0 + 0.05 < p.X < IX1 - 0.05 and IY0 + 0.05 < p.Y < IY1 - 0.05: note("parts -> walls, inside the case", d, p)
            else: note("parts in their wall openings (buttons, USB-C, microSD, Qwiic, antenna)", d, p)
        for l in Rhino.Geometry.Intersect.Intersection.MeshMeshFast(bm, cm) or []:
            if not (seat(l.From) and seat(l.To)): cross.append((part, l))
    # display module on its posts: PCB plus OLED_BACK of parts on its back, as a box
    dz0, dz1 = Z_CASE_TOP - OLED_POST_H - 1.6 - OLED_BACK, Z_CASE_TOP - OLED_POST_H
    dx0, dx1, dy0, dy1 = ox - OLED_PCB_W / 2, ox + OLED_PCB_W / 2, oy - OLED_PCB_H / 2, oy + OLED_PCB_H / 2
    for p in pts:
        ex, ey, ez = max(dx0 - p.X, 0, p.X - dx1), max(dy0 - p.Y, 0, p.Y - dy1), max(dz0 - p.Z, 0, p.Z - dz1)
        note("parts -> display module (PCB + %.1f mm behind it)" % OLED_BACK, math.sqrt(ex * ex + ey * ey + ez * ez), p)
    # the button pads against the switch plungers: the gap the tongues are designed round, measured on the board model
    btn_gap = []
    for i in range(N_BTN):
        bx = X(EP["buttons"][i]["x"])
        tip = [p for p in pts if abs(p.X - bx) < 2.0 and p.Y > IY1 + 0.1 and abs(p.Z - BTN_ZC) < 1.5]
        assert tip, "button %d: no plunger found past the inner wall face" % (i + 1)
        btn_gap.append((min(p.DistanceTo(base.ClosestPoint(p)) for p in tip), max(p.Y for p in tip) - BH))
    clen = sum(l.Length for (_, l) in cross)
    print("Assembly check, board model in the case (%d surface points of %d parts):" % (len(pts), len(meshes)))
    print("  board points inside the base or lid: %d, surface crossings: %d (%.2f mm)" % (len(inside), len(cross), clen))
    for k in sorted(res):
        d, n, p = res[k]
        print("  %-72s min %.2f mm  (near %s, board x %.1f y %.1f, %.1f mm above the board)" % (k, d, near(p), p.X, BH - p.Y, p.Z - Z_TOP))
    for part, p in inside[:8]:
        print("  INSIDE THE %s: near %s, board x %.2f y %.2f, %.2f mm above the board" % (part.upper(), near(p), p.X, BH - p.Y, p.Z - Z_TOP))
    for part, l in sorted(cross, key=lambda c: -c[1].Length)[:8]:
        print("  CROSSES THE %s: near %s, board x %.2f y %.2f, %.2f mm above the board" % (part.upper(), near(l.From), l.From.X, BH - l.From.Y, l.From.Z - Z_TOP))
    print("  %-72s %.2f .. %.2f mm  (drawn %.2f; plunger tips %.2f .. %.2f mm past the board edge)" % (
        "button pad -> plunger tip, %d switches" % N_BTN, min(g for g, _ in btn_gap), max(g for g, _ in btn_gap), BTN_GAP,
        min(y for _, y in btn_gap), max(y for _, y in btn_gap)))
    assert not inside and clen < 0.5, "the board model interferes with the case"
    assert all(abs(g - BTN_GAP) < 0.08 for g, _ in btn_gap), "a button pad is not %.2f mm from its plunger: %s" % (BTN_GAP, btn_gap)
    assert res["parts -> lid"][0] >= 1.0, "a part is closer than 1 mm to the lid"
    assert res["parts -> display module (PCB + %.1f mm behind it)" % OLED_BACK][0] >= 0.3, "a part touches the display module"
    assert res["board edge -> walls"][0] >= GAP_IF - 0.15, "board edge closer to a wall than GAP_IF"
    assert res["parts -> walls, inside the case"][0] >= 0.3, "a part touches a wall"
    assert res["leads under the board -> floor / rib / standoffs"][0] >= 1.0, "a lead under the board is closer than 1 mm to the base"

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
        if model.lower().endswith(".wrl"):
            board_check([rs.coercemesh(o) for o in new])
        else:
            print("BOARD CHECK SKIPPED: it needs the VRML export out/ESP32-Relay-B.wrl (run tools/make_outputs.sh)")
    else:
        print("BOARD CHECK SKIPPED, board model not found (run tools/make_outputs.sh): " + ", ".join(BOARD_MODELS))

print("ESP32-Relay-B case: outer %.1f x %.1f x %.1f mm (+%.0f mm per strain-relief boss), board at Z=%.1f, lid underside Z=%.1f" %
      (OX1 - OX0, OY1 - OY0, Z_CASE_TOP + WALL, CLAMP_LEN, Z_BOARD, Z_CASE_TOP))
print("Print: case/stl/*.stl as written (base floor down, lid and clamp bar upside down), 2 clamp bars, PETG or ABS, no supports.")
for _name, _under, _len in (("board", BT, SCREW_LEN), ("lid", EAR_DROP + WALL, LID_SCREW_LEN), ("clamp", CLAMP_T - HEAD_DEPTH - POST_H - POCKET_CLR, SCREW_LEN)):
    _eng = _len - _under
    assert 3.0 <= _eng <= INSERT_DEPTH - 0.3, "%s screw: engagement %.1f mm" % (_name, _eng)
    print("  %-5s M3 x %d: %.1f mm under the head, %.1f mm in the insert (insert %.1f, hole %.1f deep)" % (_name, _len, _under, _eng, INSERT_LEN, INSERT_DEPTH))
print("  lid screws are button heads (ISO 7380-1) on the ears: head %.2f mm proud of the lid, %.2f mm of seat at worst; standard lengths that fit: %s" % (
    LID_SCREW_HEAD_H, LID_HEAD_SEAT, ", ".join("M3 x %d" % L for L in ISO7380_M3_LENGTHS if 3.0 <= L - (EAR_DROP + WALL) <= INSERT_DEPTH - 0.3)))
# OLED fit: lid skin over the pilot holes, module inside the walls, clear of the PSU body, header clear of J7
_ox0, _ox1 = OLED_X - OLED_PCB_W / 2, OLED_X + OLED_PCB_W / 2
_oy0, _oy1 = OLED_Y - OLED_PCB_H / 2, OLED_Y + OLED_PCB_H / 2
_ps1_y = GEO["features"]["PS1"]["y"] - 11.2      # IRM-10 body edge (pin 1 row is 11.2 mm inside the 25.4 mm body)
assert OLED_POST_H >= OLED_GLASS + 0.1, "OLED post height"
assert OLED_POST_H + WALL - OLED_PILOT_DEPTH >= 0.69, "OLED pilot hole breaks through the lid"
assert OLED_PILOT_DEPTH >= OLED_SCREW_LEN - 1.6 + 0.3, "OLED screw bottoms out in its pilot"
_qw = (GEO["features"]["J5"]["x"] + GEO["features"]["J6"]["x"]) / 2
assert all(abs(OLED_X + s * OLED_HOLE_DX / 2 - _qw) > 11 for s in (-1, 1)), "inlaid label over an OLED pilot (thin skin)"
assert _ox0 >= -GAP + 0.2 and _oy0 >= -GAP_IF - OLED_RELIEF + 0.1, "OLED module hits a wall"
_ps1_gap = HEADROOM - 21.5 - (OLED_POST_H + 1.6)   # PSU top -> back of the module PCB
assert _oy1 <= _ps1_y - 0.3 or _ps1_gap >= OLED_BACK + 0.3, "OLED module hits the PSU (gap %.2f)" % _ps1_gap
_lipx, _lipy = -GAP + LIP_CLR + LIP_T, -GAP_IF + LIP_CLR + LIP_T      # lip inner faces, board coords
assert _ox0 - _lipx >= OLED_LIP_GAP and _oy0 - _lipy >= OLED_LIP_GAP, "OLED PCB under the lid lip (x %.2f, y %.2f)" % (_ox0 - _lipx, _oy0 - _lipy)
assert OLED_X + 3.81 + 0.4 <= GEO["features"]["J7"]["x"] - 1.5, "OLED header pins over the J7 pins"   # J7 x = its pin 1
print("  OLED 1.3in: PCB x %.2f..%.2f y %.2f..%.2f (board coords), PSU body from y %.1f (%.1f mm under the module PCB), glass %.1f mm below the lid face" %
      (_ox0, _ox1, _oy0, _oy1, _ps1_y, _ps1_gap, OLED_POST_H - OLED_GLASS + WALL))
print("  oled  M3 x %d: 1.6 mm PCB under the head, %.1f mm self-threaded into a %.1f mm pilot (%.1f deep, %.1f mm of lid left)" %
      (OLED_SCREW_LEN, OLED_SCREW_LEN - 1.6, OLED_PILOT_D, OLED_PILOT_DEPTH, OLED_POST_H + WALL - OLED_PILOT_DEPTH))
print("  display PCB inside the lid lip: %.2f mm (end wall side), %.2f mm (interface wall side)" % (_ox0 - _lipx, _oy0 - _lipy))
# tolerance budget: how much longer / shorter than the base the lid may print before an interface binds
_half = (OX1 - OX0) / 2
print("Tolerance budget along the length (half span %.0f mm; the first printed lid was 0.3 %% short):" % _half)
for _name, _clr, _dir in (("lip -> inner wall", LIP_CLR, "long"), ("ear drop -> end wall", EAR_CLR, "short"),
                          ("lid screw in its hole", (LID_SCREW_D - 3.0) / 2, "short or long")):
    print("  %-28s %.2f mm per end -> lid may be %.2f %% %s" % (_name, _clr, 100 * _clr / _half, _dir))
assert EAR_CLR / _half >= 0.005 and (LID_SCREW_D - 3.0) / 2 / _half >= 0.005, "less than 0.5 % shrink allowance"
print("Hardware: 12 x brass heat-set insert M3 x 5.7 (4.0 mm hole), 8 x M3 x 8 socket head cap screw (board, clamp bars), 4 x M3 x 10 button head ISO 7380-1 (lid), 2 x M3 x 5 (self-thread into the OLED posts).")

# STL export comes last: no file is written unless every assembly check and assert above has passed
if EXPORT_STL:
    print("STL export -> " + STL_DIR)
    export_stl(base, "esp32_relay_b_base")                   # floor already on Z = 0
    _lid_mesh = export_stl(lid, "esp32_relay_b_lid", flip=True)   # outer face down, lip + OLED posts up
    if lid_accent:                                           # same placement as the lid: load both as ONE object, second filament
        export_stl(lid_accent, "esp32_relay_b_lid_accent", flip=True, ref=_lid_mesh)
    export_stl(clamp_bar, "esp32_relay_b_clamp_bar_x2", flip=True)  # flat back down, cord groove + ribs + post pockets up
    # the display module as a STEP file, in its own frame (see oled_module), for other CAD work
    _dir = os.path.join(HERE, "step")
    if not os.path.isdir(_dir): os.makedirs(_dir)
    _doc = Rhino.RhinoDoc.CreateHeadless(None); _doc.ModelUnitSystem = Rhino.UnitSystem.Millimeters
    for (_b, _c, _n) in OLED_PARTS:
        _at = Rhino.DocObjects.ObjectAttributes(); _at.Name = _n
        _at.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject
        _at.ObjectColor = System.Drawing.Color.FromArgb(_c[0], _c[1], _c[2])
        _doc.Objects.AddBrep(_b, _at)
    _ok = Rhino.FileIO.FileStp.Write(os.path.join(_dir, "oled_1p3in_sh1106_module.step"), _doc, Rhino.FileIO.FileStpWriteOptions())
    _doc.Dispose()
    print("  step/oled_1p3in_sh1106_module.step  %s (%d solids, origin PCB centre on the front face, +Z out of the glass)" % ("written" if _ok else "FAILED", len(OLED_PARTS)))
sc.doc.Views.Redraw()
