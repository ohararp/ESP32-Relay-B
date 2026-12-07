"""Shared by the ESP32-Relay-B case builds (build_base.py, build_lid.py, build_clamp.py, build_oled.py, build_assembly.py):
the parameters, the command-script helpers and the solidcraft-cli runner.

Every dimension is a named SolidCraft parameter and every feature position an expression of them, so the .sc files stay
editable in the app. Parameters are grouped by the part that owns them; a design carries the groups it needs.

Coordinates as in the Rhino script: X along the board (AC in at X-), Y across (interface edge at Y+), Z up, the board's
KiCad origin corner at (0, BH): X = x, Y = BH - y.
"""
import json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
GEO = json.load(open(os.path.join(HERE, "..", "board_geometry.json")))
BOARD_STEP = os.path.join(HERE, "..", "..", "out", "ESP32-Relay-B.step")
CLI = "solidcraft-cli"
EP, FT = GEO["edge_parts"], GEO["features"]

# ----------------------------------------------------------------------------- parameters (mm), in dependency order
# name -> expression. Expressions are valid both in SolidCraft and in Python (bare numbers are mm).
BASE_PARAMS = [
    ("BW", GEO["board"]["w"]), ("BH", GEO["board"]["h"]), ("BT", GEO["board"]["thickness"]),
    ("WALL", 2.4), ("WALL_IF", 1.6), ("GAP", 1.5), ("GAP_IF", 0.6),
    ("STANDOFF_H", 6.0), ("STANDOFF_R", 4.0),
    ("INSERT_D", 4.0), ("INSERT_DEPTH", 7.0),
    ("EAR_R", 4.5), ("EAR_OUT", 3.5), ("EAR_INSET", 6.0), ("EAR_DROP", 3.0),
    ("HEADROOM", 27.0), ("LID_LIP", 1.6), ("LIP_REBATE", 0.6),
    ("RIB_CLEAR", 2.5), ("RIB_T", 1.6),
    ("CORD_OD", 8.6), ("CORD_Z", 9.0), ("CLAMP_LEN", 16.0), ("CLAMP_W", 26.0), ("CLAMP_SCREW_SPACING", 18.0),
    ("POST_H", 4.0), ("POST_R", 4.0),
    ("USB_W", 12.0), ("USB_H", 7.0), ("USB_Z", 1.7),
    ("SD_W", 16.0), ("SD_H", 3.4), ("SD_Z", 1.4), ("SD_NOTCH_W", 9.0), ("SD_NOTCH_H", 5.0),
    ("BTN_Z", 1.75),                 # plunger centre above the board
    # buttons: a "diving board" per switch, cut into the interface wall and leaning 45 deg so it prints without support
    # (root low, tip at the plunger). The outside stays flush; the tongue is thinned from the inside.
    ("BTN_TIP", 0.9),                # plunger tip beyond the board edge, released (measured on the board STEP)
    ("BTN_GAP", 0.3),                # pad -> plunger tip, at rest
    ("BTN_BEAM_T", 0.8), ("BTN_BEAM_W", 3.8), ("BTN_BEAM_L", 9.0),   # tongue: thickness, width, root -> plunger centre
    ("BTN_SLOT", 0.5), ("BTN_RELIEF_D", 0.9),                        # slot round the tongue, round ends at the root
    ("BTN_PAD_TIP", 2.0), ("BTN_PAD_L", 2.0),                        # pad (thicker): beyond / before the plunger centre
    ("BTN_ROOT", 1.0),               # the thinned zone runs this far past the slot ends
    ("QW_W", 9.0), ("QW_H", 5.5), ("QW_Z", 2.45),
    ("ANT_OVERHANG", EP["antenna"]["overhang"] + 0.5), ("ANT_MARGIN_L", 2.0), ("ANT_MARGIN_R", 0.7), ("ANT_WALL_R", 1.2),
    ("VENT_W", 1.8), ("VENT_PITCH", 4.0), ("VENT_L", 16.0), ("VENT_Z", 5.0),
    ("R_OUT", 4.0),
    # board-driven positions (model coordinates)
    ("ANT_X0", EP["antenna"]["x0"]), ("ANT_X1", EP["antenna"]["x1"]),
    ("USB_X", EP["usb_c"]["x"]), ("SD_X", EP["microsd"]["x"]),
    ("HVB_Y", "BH - %s" % GEO["hv_boundary_y"]),
    ("J3_Y", "BH - %s" % FT["J3"]["y"]), ("J4_Y", "BH - %s" % FT["J4"]["y"]),
    ("QW_X0", min(FT["J5"]["x"], FT["J6"]["x"])), ("QW_X1", max(FT["J5"]["x"], FT["J6"]["x"])),
    ("PS1_X", FT["PS1"]["x"]), ("K1_X", FT["K1"]["x"]),
]
for i, b in enumerate(EP["buttons"]):
    BASE_PARAMS.append(("BTN%d_X" % (i + 1), b["x"]))
for h in ("H1", "H2", "H3", "H4"):
    BASE_PARAMS += [(h + "_X", GEO["holes"][h]["x"]), (h + "_Y", "BH - %s" % GEO["holes"][h]["y"])]
BASE_PARAMS += [  # derived
    ("IX0", "-GAP"), ("IX1", "BW + GAP"), ("IY0", "-GAP"), ("IY1", "BH + GAP_IF"),
    ("OX0", "IX0 - WALL"), ("OX1", "IX1 + WALL"), ("OY0", "IY0 - WALL"), ("OY1", "IY1 + WALL_IF"),
    ("Z_BOARD", "WALL + STANDOFF_H"), ("Z_TOP", "Z_BOARD + BT"), ("Z_CASE_TOP", "Z_TOP + HEADROOM"),
    ("CORD_CZ", "Z_TOP + CORD_Z"), ("EAR_TOP", "Z_CASE_TOP - EAR_DROP"),
    ("AX0", "ANT_X0 - ANT_MARGIN_L"), ("AX1", "ANT_X1 + ANT_MARGIN_R"),
]

# Board and clamp bars: M3 x 8 socket head cap screw (5.5 x 3.0 mm head, sunk flush in the clamp bars) into a brass heat-set
# insert M3 x 5.7. Lid: M3 x 10 button head (ISO 7380-1, head 5.7 x 1.65 mm) sitting ON the ear, into the same insert.
FASTENER_PARAMS = [("HEAD_D", 6.0), ("HEAD_DEPTH", 3.2), ("SCREW_CLEAR_D", 3.4)]
SCREW_LEN, INSERT_LEN, OLED_SCREW_LEN = 8.0, 5.7, 5.0     # not geometry: used by the screw-engagement rules
LID_SCREW_LEN, LID_SCREW_HEAD_D, LID_SCREW_HEAD_H = 10.0, 5.7, 1.65
ISO7380_M3_LENGTHS = (6, 8, 10, 12, 16, 20)               # lengths M3 button head screws are stocked in
# TS365CA side tact switch (LCSC C2681480): 2.5 N operating force; the travel is not on the product pages, 0.25 mm assumed
BTN_TRAVEL, BTN_FORCE, PETG_E = 0.25, 2.5, 2000.0         # not geometry: used by the button flexure rules (mm, N, MPa)

# 1.3" SH1106 I2C module (Hosyond, Amazon B0C3L7N917): PCB 35.5 x 33.7 mm, 4 x 3 mm holes at 30.3 x 28.0, 4-pin header
# between the two holes on one long edge, glass ~34.5 x 23, active area 29.4 x 14.7 with its centre ~1 mm toward the
# header from the PCB centre. It hangs under the lid over the Qwiic / J7 corner, header toward the interface wall.
OLED_PARAMS = [
    ("OLED_PCB_W", 35.5), ("OLED_PCB_H", 33.7), ("OLED_PCB_T", 1.6),
    ("OLED_HOLE_DX", 30.3), ("OLED_HOLE_DY", 28.0), ("OLED_HOLE_D", 3.0),
    ("OLED_WIN_W", 31.5), ("OLED_WIN_H", 17.0), ("OLED_WIN_DY", 1.0),   # window = active area + 1 mm all round, toward the header
    ("OLED_GLASS", 1.85),                                              # glass face above the module PCB (measured)
    ("OLED_GLASS_W", 34.5), ("OLED_GLASS_H", 23.0),
    ("OLED_BACK", 1.5),                                                # tallest part allowed on the back, where it is over the PSU
    ("OLED_FLAT_POST", 2.6), ("OLED_FLAT_PEG", 1.5),                   # hole centre -> flat on the post (glass side)
]

LID_PARAMS = [
    # lid <-> base interfaces. A printed lid came out ~0.3 % shorter than its base, so everything that locates the lid
    # lengthwise needs more room than that.
    ("EAR_CLR", 0.5),                # hanging part of a lid ear -> end wall outer face. 0.3 jammed on a print whose lid came out
                                     # 0.3 % short (0.23 mm per end); 0.5 gives the ears the same play as the lid screws have
                                     # in their holes (LID_SCREW_D), so the screws still bind before the ears do. Was 0.8.
    ("EAR_Z_CLR", 0.15),             # hanging part of a lid ear -> top of the base pilaster (the plate seats on the walls first)
    ("LID_SCREW_D", 4.0),            # 0.5 mm radial play for the M3 screw. No counterbore: a 6.6 mm one, 3.2 deep, came
                                     # within 0.2 mm of the end wall and broke out through the flat of the ear drop
    ("LIP_DEPTH", 3.0),              # the lip reaches 1.4 mm below the base's rebate, along the inner wall faces
    ("LIP_CLR", 0.15),               # lip -> inner wall face, per side
    ("LIP_T", 1.6), ("LIP_R_IN", 0.5),
    ("LED_HOLE_D", 3.2), ("LID_VENT_L", 18.0), ("LID_VENT_GAP", 0.8),
    ("OLED_X", 19.0),                # module centre, board coords
    ("OLED_EDGE_Y", 3.0),            # header-side PCB edge, board coords (3.6 mm from the inner wall face)
    ("OLED_POST_H", 2.0),            # lid underside -> module PCB: the glass stops 0.15 mm short of the lid
    ("OLED_POST_R", 3.4), ("OLED_PEG_POST_R", 3.0),
    ("OLED_PILOT_D", 2.8), ("OLED_PILOT_DEPTH", 3.7),   # M3 x 5 self-threads into the header-side posts
    ("OLED_LEAD_D", 3.2), ("OLED_LEAD_DEPTH", 0.6),
    ("OLED_PEG_D", 2.6), ("OLED_PEG_H", 1.0),           # peg into the 3 mm PCB hole on the other two posts
    ("INLAY", 0.6),                  # two-colour labels, inlaid into the outer face (the first three 0.2 mm layers)
    ("LABEL_H", 3.4),
    ("PS1_Y", "BH - %s" % FT["PS1"]["y"]), ("K1_Y", "BH - %s" % FT["K1"]["y"]),
    ("SLED1_X", FT["SLED1"]["x"]), ("SLED1_Y", "BH - %s" % FT["SLED1"]["y"]),
    ("NP1_X", FT["NP1"]["x"]), ("NP1_Y", "BH - %s" % FT["NP1"]["y"]),
    # derived
    ("Z_LID_TOP", "Z_CASE_TOP + WALL"),
    ("OLED_CX", "OLED_X"), ("OLED_CY", "BH - (OLED_EDGE_Y + OLED_PCB_H/2)"), ("OLED_ZP", "Z_CASE_TOP - OLED_POST_H"),
    ("LIPX0", "IX0 + LIP_CLR"), ("LIPX1", "IX1 - LIP_CLR"), ("LIPY0", "IY0 + LIP_CLR"), ("LIPY1", "IY1 - LIP_CLR"),
]

CLAMP_PARAMS = [
    ("CLAMP_T", 10.0), ("CLAMP_BAR_W", 30.0),   # bar thickness / width (overhangs the 26 mm boss 2 mm per side)
    ("POCKET_CLR", 0.3),                        # radial + depth clearance of the pockets around the boss posts
    ("CLAMP_WALL_CLR", 0.3),                    # wall-side end of the bar -> end wall outer face
    ("CLAMP_GRIP", 0.6),                        # the groove is this much shallower than the cord radius: the squeeze
    ("CLAMP_RIB_H", 1.0), ("CLAMP_RIB_W", 1.0), ("CLAMP_RIB_PITCH", 5.0), ("CLAMP_RIB_X0", 2.0),
    ("BOSS_EMBED", 0.1),                        # the base's boss runs this far into the end wall
    ("CLAMP_BAR_L", "CLAMP_LEN - CLAMP_WALL_CLR"),
    ("CLAMP_HOLE_X", "(CLAMP_LEN + BOSS_EMBED)/2"),   # post axis from the outer end of the boss
]

ALL_PARAMS = BASE_PARAMS + FASTENER_PARAMS + OLED_PARAMS + LID_PARAMS + CLAMP_PARAMS
assert len(set(n for n, _ in ALL_PARAMS)) == len(ALL_PARAMS), "duplicate parameter name"

# NAME=VALUE arguments override a parameter for this run (what-if builds: python3 build_base.py HEADROOM=30)
OVER = dict(a.split("=", 1) for a in sys.argv[1:] if "=" in a and not a.startswith("-"))
assert all(k in dict(ALL_PARAMS) for k in OVER), "unknown parameter in %s" % list(OVER)
def _apply(params): return [(n, float(OVER[n]) if n in OVER else e) for n, e in params]
BASE_PARAMS, FASTENER_PARAMS, OLED_PARAMS, LID_PARAMS, CLAMP_PARAMS = (_apply(g) for g in (BASE_PARAMS, FASTENER_PARAMS, OLED_PARAMS, LID_PARAMS, CLAMP_PARAMS))
ALL_PARAMS = BASE_PARAMS + FASTENER_PARAMS + OLED_PARAMS + LID_PARAMS + CLAMP_PARAMS
V = {}
for _name, _expr in ALL_PARAMS:
    V[_name] = float(eval(str(_expr), {}, V))
def ev(expr):
    return float(eval(str(expr), {"__builtins__": {}}, V))

def only(names):
    """The parameters named, in dependency order (for a part that needs a few of another part's)."""
    assert all(n in V for n in names), "unknown parameter"
    return [(n, e) for n, e in ALL_PARAMS if n in names]

# lid ears: (side, x expression, y expression) of the four screw axes, outside the end walls near the corners
EARS = [(side, "OX0 - EAR_OUT" if side < 0 else "OX1 + EAR_OUT", ey) for side in (-1, 1) for ey in ("OY0 + EAR_INSET", "OY1 - EAR_INSET")]
# cord entries: (ref, side, y expression, boss x0, boss x1)
BOSSES = [(ref, side, ref + "_Y") + (("OX0 - CLAMP_LEN", "OX0 + 0.1") if side < 0 else ("OX1 - 0.1", "OX1 + CLAMP_LEN")) for ref, side in (("J3", -1), ("J4", 1))]

# ----------------------------------------------------------------------------- command script
class Script:
    """A SolidCraft command script under construction: the parameters first, then the features."""
    def __init__(self, body, params):
        self.body = body
        self.C = [{"command": "parameters.add", "params": {"name": n, "expression": ("%s mm" % e) if isinstance(e, (int, float)) else e}} for n, e in params]

    def cmd(self, command, **params):
        self.C.append({"command": command, "params": params})

    def box(self, name, x0, y0, z0, x1, y1, z1, op, body=None):
        body = body or self.body
        for a, b in ((x0, x1), (y0, y1), (z0, z1)):
            assert ev(b) > ev(a), "%s: empty box" % name
        p = {"length": "(%s) - (%s)" % (x1, x0), "width": "(%s) - (%s)" % (y1, y0), "height": "(%s) - (%s)" % (z1, z0),
             "corner": [str(x0), str(y0), str(z0)], "operation": op, "name": name}
        if op == "new": p["body_name"] = body
        else: p["targets"] = [body]
        self.C.append({"command": "solid.box", "params": p})

    def cyl(self, name, cx, cy, z0, z1, r, op, axis="Z", body=None):
        """Cylinder from z0 to z1 along `axis`; (cx, cy) are the two other coordinates in X, Y, Z order."""
        body = body or self.body
        assert ev(z1) > ev(z0) and ev(r) > 0, "%s: empty cylinder" % name
        base = {"Z": [cx, cy, z0], "X": [z0, cx, cy], "Y": [cx, z0, cy]}[axis]
        p = {"radius": str(r), "height": "(%s) - (%s)" % (z1, z0), "base": [str(b) for b in base], "axis": axis, "operation": op}
        if op == "new": p["body_name"] = body
        else: p["targets"] = [body]
        p["name"] = name
        self.C.append({"command": "solid.cylinder", "params": p})

    def fillet(self, name, picks, r, body=None):
        self.C.append({"command": "solid.fillet", "params": {"edges": [[ev(x), ev(y), ev(z)] for (x, y, z) in picks], "radius": str(r),
                                                              "body": body or self.body, "name": name}})

    def combine(self, name, tools, op="join", target=None, **kw):
        self.cmd("solid.combine", target=target or self.body, tools=list(tools), operation=op, name=name, **kw)

    def n_features(self):
        return sum(1 for c in self.C if c["command"].startswith("solid."))

    def write(self, path):
        json.dump({"commands": self.C}, open(path, "w"), indent=1)

# ----------------------------------------------------------------------------- run
def run(args, **kw):
    return subprocess.run([CLI] + args, capture_output=True, text=True, **kw)

def p(name):
    """A file next to the scripts; a what-if run (NAME=VALUE arguments) writes _whatif_ files instead."""
    return os.path.join(HERE, ("_whatif_" + name) if OVER and not name.startswith("_") else name)

def _tidy():
    """Scratch files never outlive a run, also one that a failed check stopped."""
    for f in os.listdir(HERE):
        if f.startswith("_whatif_") or (f.startswith("_") and f.split(".")[-1] in ("sc", "bak", "json")):
            os.remove(os.path.join(HERE, f))
import atexit; atexit.register(_tidy)

def part_file(name):
    """Another part's saved design, as built by its own script (never a what-if file)."""
    return os.path.join(HERE, name)

def need(*names):
    for f in names:
        if not os.path.exists(part_file(f)):
            sys.exit("%s not found: run build_%s.py first" % (f, f.split(".")[0]))

def cleanup(*names):
    for f in names:
        if os.path.exists(p(f)): os.remove(p(f))

def run_script(commands, design, tag, save=None):
    """Run a list of commands on a saved design (None: on a new, empty one); returns the per-step results. Exits on a failed step."""
    json.dump({"commands": commands}, open(p("_%s.json" % tag), "w"))
    args = ["run", p("_%s.json" % tag)] + (["--in", design] if design else []) + ["--results", "--json-out", p("_%s_res.json" % tag), "--quiet", "--allow-errors"]
    if save: args += ["--save", save]
    r = run(args)
    res = json.load(open(p("_%s_res.json" % tag))) if os.path.exists(p("_%s_res.json" % tag)) else None
    cleanup("_%s.json" % tag, "_%s_res.json" % tag)
    if r.returncode != 0 or not isinstance(res, list):
        sys.exit("CHECK FAILED: %s run\n%s" % (tag, r.stderr[-3000:]))
    return res

def build(script, stem, expect_bodies):
    """Write <stem>.json, build <stem>.sc from it and return {body name: measurement}. Exits on a failed feature."""
    script.write(p(stem + ".json"))
    r = run(["run", p(stem + ".json"), "--save", p(stem + ".sc"), "--json-out", p(stem + "_measure.json"), "--quiet"])
    if r.returncode != 0:
        sys.exit("BUILD FAILED\n" + r.stderr[-3000:])
    m = json.load(open(p(stem + "_measure.json")))
    cleanup(stem + "_measure.json", stem + ".sc.bak")
    bodies = {b["name"]: b for b in m["bodies"]}
    assert sorted(bodies) == sorted(expect_bodies), "expected bodies %s, got %s" % (expect_bodies, list(bodies))
    for n, b in bodies.items():
        assert b["closed"], "%s is not a closed solid" % n
    return bodies

def check_bbox(b, exp_min, exp_max, tol=1e-3):
    for k in range(3):
        assert abs(b["bbox"]["min"][k] - exp_min[k]) < tol and abs(b["bbox"]["max"][k] - exp_max[k]) < tol, \
            "bounding box is off: %s, expected %s .. %s" % (b["bbox"], exp_min, exp_max)

def export(stem, outs, extra=()):
    r = run(["run", "--in", p(stem + ".sc")] + [a for o in outs for a in ("--out", p(o))] + ["--quality", "fine", "--quiet"] + list(extra))
    if r.returncode != 0:
        sys.exit("EXPORT FAILED\n" + r.stderr[-3000:])

def board_insert_cmd():
    """The board STEP (every part a solid) on the standoffs. KiCad STEP (--user-origin 0x0mm): x = board x, y = -board y,
    parts sit on z = BT, so the board underside is z = 0."""
    if not os.path.exists(BOARD_STEP):
        sys.exit("BOARD CHECK FAILED: %s not found (run tools/make_outputs.sh), or pass --no-board" % BOARD_STEP)
    return {"command": "file.insert_step", "params": {"path": os.path.abspath(BOARD_STEP), "flatten": True, "name": "PCB", "link": False,
                                                      "matrix": [1, 0, 0, 0, 0, 1, 0, V["BH"], 0, 0, 1, V["Z_BOARD"]]}}
