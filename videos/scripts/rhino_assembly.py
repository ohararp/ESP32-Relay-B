"""Assembly animation for the video: 330 frames (11 s at 30 fps) into videos/frames/asm2.

Run in Rhino 8 or later (ScriptEditor, Python 3) in a NEW, EMPTY document after importing
case/esp32_relay_b_case.3dm. Do not save that document: the script regroups the case parts into
blocks and adds render-only parts (power cords, wire tails).

Sequence: board drops onto the standoffs, both cords slide in through the end-wall bores, the
clamp bars drop onto the bosses, the lid meets the display module and closes.

This file gathers the steps that were run interactively for the first video. It has not been
re-run end to end as one script; treat a first run as a check.
"""
import math, os
import Rhino, System
import Rhino.Geometry as rg

try:
    doc = __rhino_doc__                      # injected by the script editor / MCP
except NameError:
    doc = Rhino.RhinoDoc.ActiveDoc
try:
    HERE = os.path.dirname(os.path.abspath(__file__))
except NameError:
    HERE = os.path.expanduser("~/My Drive/OHARARP/KiCad/ESP32-Relay-B/videos/scripts")
OUT = os.path.join(os.path.dirname(HERE), "frames", "asm2")
FPS, SECONDS = 30, 11
W, H = 1080, 1200

tol = doc.ModelAbsoluteTolerance
doc.UndoRecordingEnabled = False
C = System.Drawing.Color.FromArgb

# ----------------------------------------------------------------------------- materials
_mats = {}
def material(col):
    """Rendered mode shows the material, not the object colour: one plain material per colour."""
    k = col.ToArgb()
    if k not in _mats:
        m = Rhino.DocObjects.Material(); m.DiffuseColor = col; m.Reflectivity = 0.0
        _mats[k] = doc.Materials.Add(m)
    return _mats[k]

VISIBLE_LAYER = doc.Layers.FindByFullPath("CASE::BASE", -1)
COL = {"cord": C(96, 96, 102), "plug": C(74, 74, 80), "brass": C(214, 178, 84), "accent": C(255, 208, 0), "dark": C(12, 12, 12),
       "L": C(30, 30, 30), "N": C(235, 235, 235), "E": C(40, 170, 80)}
def att(col):
    a = Rhino.DocObjects.ObjectAttributes(); a.LayerIndex = VISIBLE_LAYER
    a.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject; a.ObjectColor = COL[col]
    a.MaterialSource = Rhino.DocObjects.ObjectMaterialSource.MaterialFromObject; a.MaterialIndex = material(COL[col])
    return a

# ----------------------------------------------------------------------------- geometry helpers
def pipe(curve, r):
    return list(rg.Brep.CreatePipe(curve, r, False, rg.PipeCapMode.Round, True, tol, doc.ModelAngleToleranceRadians))
def revolve(profile, origin, direction):
    """profile: (radius, distance along the axis) pairs; the radius is measured along +Z."""
    d = rg.Vector3d(direction); d.Unitize()
    pts = [origin + d * a + rg.Vector3d.ZAxis * r for r, a in profile]
    srf = rg.RevSurface.Create(rg.Polyline(pts).ToNurbsCurve(), rg.Line(origin, origin + d * 100.0))
    return rg.Brep.CreateFromRevSurface(srf, True, True)
def box(x0, y0, z0, x1, y1, z1):
    return rg.Box(rg.BoundingBox(rg.Point3d(min(x0, x1), min(y0, y1), min(z0, z1)),
                                 rg.Point3d(max(x0, x1), max(y0, y1), max(z0, z1)))).ToBrep()
def cyl_y(x, z, y0, y1, r):
    c = rg.Cylinder(rg.Circle(rg.Plane(rg.Point3d(x, y0, z), rg.Vector3d(0, -1 if y1 < y0 else 1, 0)), r), abs(y1 - y0))
    return c.ToBrep(True, True)

# ----------------------------------------------------------------------------- power cords
# Case coordinates (mm): the cord axis is at Y = 26, Z = 19 (terminal blocks J3 / J4), cord OD 8.6.
CZ, JY, R = 19.0, 26.0, 4.3
def cord(side):
    """side -1: AC in at X- with a NEMA 5-15P plug; +1: AC out at X+ with a NEMA 5-15R connector."""
    xin = 0.5 if side < 0 else 145.5            # cord end just inside the end wall
    xb = -36.0 if side < 0 else 182.0           # end of the straight run past the boss
    rb = 22.0                                   # bend radius toward the camera (-Y)
    xc = xb - rb if side < 0 else xb + rb
    yend = -34.0
    pc = rg.PolyCurve()
    pc.Append(rg.Line(rg.Point3d(xin, JY, CZ), rg.Point3d(xb, JY, CZ)))
    k = 0.70710678
    mid = rg.Point3d(xb + (-rb if side < 0 else rb) * k, JY - rb + rb * k, CZ)
    pc.Append(rg.Arc(rg.Point3d(xb, JY, CZ), mid, rg.Point3d(xc, JY - rb, CZ)))
    pc.Append(rg.Line(rg.Point3d(xc, JY - rb, CZ), rg.Point3d(xc, yend, CZ)))
    out = [(b, att("cord")) for b in pipe(pc, R)]
    o = rg.Point3d(xc, yend, CZ); d = rg.Vector3d(0, -1, 0)
    if side < 0:   # plug: two flat blades and a round earth pin
        out.append((revolve([(R, 0), (9, 9), (14, 14), (15, 42), (13, 45), (0, 45)], o, d), att("plug")))
        f = yend - 45
        for sx in (-6.35, 6.35):
            out.append((box(xc + sx - 0.75, f + 1, CZ + 3 - 3.2, xc + sx + 0.75, f - 18, CZ + 3 + 3.2), att("brass")))
        out.append((cyl_y(xc, CZ - 8.9, f + 1, f - 21, 2.4), att("brass")))
    else:          # connector: two slots and an earth hole in the face
        out.append((revolve([(R, 0), (10, 9), (17, 15), (18, 52), (16, 55), (0, 55)], o, d), att("plug")))
        f = yend - 55
        for sx in (-6.35, 6.35):
            out.append((box(xc + sx - 1.0, f + 0.5, CZ + 3 - 3.8, xc + sx + 1.0, f - 0.25, CZ + 3 + 3.8), att("dark")))
        out.append((cyl_y(xc, CZ - 8.9, f + 0.5, f - 0.25, 2.9), att("dark")))
    tx = 7.0 if side < 0 else 139.0             # three conductors to the terminal block (board Y 52.38 / 60 / 67.62)
    for name, ty in (("L", 86 - 52.38), ("N", 86 - 60.0), ("E", 86 - 67.62)):
        c = rg.Curve.CreateInterpolatedCurve([rg.Point3d(xin, JY, CZ), rg.Point3d((xin + tx) / 2, (JY + ty) / 2, CZ - 0.5),
                                              rg.Point3d(tx, ty, CZ - 2.5)], 3)
        out += [(b, att(name)) for b in pipe(c, 1.3)]
    return [p for p in out if p[0] is not None]

# ----------------------------------------------------------------------------- groups as blocks
# One block per moving group, so a frame moves six objects instead of thousands of meshes.
def layer_objects(*paths):
    return [o for o in doc.Objects if doc.Layers[o.Attributes.LayerIndex].FullPath in paths]

def block_from_objects(name, objs):
    geos = [o.Geometry.Duplicate() for o in objs]
    atts = [o.Attributes.Duplicate() for o in objs]
    for a in atts:   # a layer colour does not survive inside a block: bake it onto the object
        if a.ColorSource == Rhino.DocObjects.ObjectColorSource.ColorFromLayer:
            a.ObjectColor = doc.Layers[a.LayerIndex].Color
            a.ColorSource = Rhino.DocObjects.ObjectColorSource.ColorFromObject
    idx = doc.InstanceDefinitions.Add(name, "", rg.Point3d.Origin, geos, atts)
    for o in objs:
        doc.Objects.Delete(o, True)
    return doc.Objects.AddInstanceObject(idx, rg.Transform.Identity)

def block_from_parts(name, parts):
    idx = doc.InstanceDefinitions.Add(name, "", rg.Point3d.Origin, [p[0] for p in parts], [p[1] for p in parts])
    return doc.Objects.AddInstanceObject(idx, rg.Transform.Identity)

ids = {}
# clamp bars are stored beside the case in print layout: move them onto the bosses (flat face down at Z = 19)
clamp_parts = []
for o, bx in zip(sorted(layer_objects("CASE::CLAMP"), key=lambda o: o.Geometry.GetBoundingBox(True).Center.X), (-11.9, 157.9)):
    bb = o.Geometry.GetBoundingBox(True)
    g = o.Geometry.Duplicate()
    g.Transform(rg.Transform.Translation(bx - bb.Center.X, JY - bb.Center.Y, CZ - bb.Min.Z))
    clamp_parts.append((g, att("accent")))
ids["pcb"] = block_from_objects("vid_pcb", layer_objects("CASE::PCB", "CASE::BOARD"))
ids["oled"] = block_from_objects("vid_oled", layer_objects("CASE::OLED"))
ids["lid"] = block_from_objects("vid_lid", layer_objects("CASE::LID", "CASE::LID_ACCENT"))
ids["cordin"] = block_from_parts("vid_cordin", cord(-1))
ids["cordout"] = block_from_parts("vid_cordout", cord(+1))
ids["clamps"] = block_from_parts("vid_clamps", clamp_parts)
doc.Layers[doc.Layers.FindByFullPath("CASE::CLAMP", -1)].IsVisible = False   # hide the print-layout originals

# ----------------------------------------------------------------------------- animation
def ease(x):
    x = max(0.0, min(1.0, x))
    return 4 * x * x * x if x < 0.5 else 1 - pow(-2 * x + 2, 3) / 2
def seg(t, t0, t1, a, b):
    return a + (b - a) * ease((t - t0) / (t1 - t0))

def offsets(t):
    """Offset of every group from its assembled position at time t: (dx, dy, dz) in mm."""
    pcb = seg(t, 0.4, 2.2, 85.0, 0.0)
    slide = seg(t, 2.4, 4.2, 150.0, 0.0)            # cords slide in along their axis through the wall bores
    clamp = seg(t, 4.3, 5.5, 55.0, 0.0)
    lid = seg(t, 5.8, 7.2, 150.0, 60.0) if t < 7.3 else seg(t, 7.4, 9.0, 60.0, 0.0)
    oled = seg(t, 5.8, 7.2, 105.0, 60.0) if t < 7.3 else seg(t, 7.4, 9.0, 60.0, 0.0)
    return {"pcb": (0, 0, pcb), "oled": (0, 0, oled), "lid": (0, 0, lid),
            "cordin": (-slide, 0, 0), "cordout": (slide, 0, 0), "clamps": (0, 0, clamp)}

def render():
    os.makedirs(OUT, exist_ok=True)
    view = doc.Views.ActiveView; vp = view.ActiveViewport
    modes = {m.EnglishName: m for m in Rhino.Display.DisplayModeDescription.GetDisplayModes()}
    vp.DisplayMode = modes["Rendered"]
    vp.ChangeToPerspectiveProjection(True, 70.0)
    vc = Rhino.Display.ViewCapture()
    vc.Width = W; vc.Height = H; vc.ScaleScreenItems = False
    vc.DrawAxes = False; vc.DrawGrid = False; vc.DrawGridAxes = False; vc.TransparentBackground = True
    cur = {g: (0.0, 0.0, 0.0) for g in ids}
    for f in range(FPS * SECONDS):
        t = f / float(FPS)
        for g, want in offsets(t).items():
            d = [want[i] - cur[g][i] for i in range(3)]
            if max(abs(v) for v in d) > 1e-9:
                doc.Objects.Transform(ids[g], rg.Transform.Translation(d[0], d[1], d[2]), True)
                cur[g] = tuple(want)
        u = ease(t / float(SECONDS))                 # slow orbit, dropping and closing in as the lid goes on
        ang = math.radians(212 + 46 * u); elev = math.radians(31 - 5 * u)
        tz = 60 - 40 * ease((t - 5.5) / 3.5)
        dist = 880 - 110 * ease((t - 6.5) / 3.0)
        c = rg.Point3d(73, 22, tz)
        cam = rg.Point3d(c.X + dist * math.cos(elev) * math.cos(ang), c.Y + dist * math.cos(elev) * math.sin(ang), c.Z + dist * math.sin(elev))
        vp.SetCameraLocations(c, cam); vp.CameraUp = rg.Vector3d.ZAxis
        view.Redraw()
        bmp = vc.CaptureToBitmap(view)
        bmp.Save(os.path.join(OUT, "%04d.png" % f), System.Drawing.Imaging.ImageFormat.Png)
        bmp.Dispose()
    print("%d frames in %s" % (FPS * SECONDS, OUT))

render()
