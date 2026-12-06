#!/usr/bin/env python3
"""ESP32-Relay-B cord CLAMP BAR as a SolidCraft design (port of the CLAMP section of ../esp32_relay_b_case.py).

    python3 case/solidcraft/build_clamp.py              # build, check against the base, export
    python3 case/solidcraft/build_clamp.py CLAMP_T=12   # what-if: override any parameter for one run

Both strain-relief bosses take the same bar: print two (yellow). Needs base.sc (build_base.py) for the fit check.

The bar in its own frame: X along the cord, X = 0 at the outer (free) end of the boss, Y across, the flat face that
seats on the boss at Z = 0, the screw heads at Z = CLAMP_T. On the flat face: the cord groove (CLAMP_GRIP shallower than
the cord, that is the squeeze), grip ribs across it, and two pockets that swallow the boss posts, so the bar seats on
the boss face and the posts locate it. M3 x 8 cap screws, heads sunk flush.

Change from the Rhino bar: it was as long as the boss (CLAMP_LEN) and so stood 0.05 mm inside the end wall; it now stops
CLAMP_WALL_CLR short of the wall, and the fit check below measures that gap.
"""
import math
from case_common import (BASE_PARAMS, FASTENER_PARAMS, CLAMP_PARAMS, OVER, V, ev, BOSSES, SCREW_LEN, Script, build, check_bbox,
                         export, cleanup, only, run_script, need, part_file, p)

BODY = "ClampBar"
S = Script(BODY, only(["CORD_OD", "CLAMP_LEN", "CLAMP_SCREW_SPACING", "POST_H", "POST_R"]) + FASTENER_PARAMS + CLAMP_PARAMS)
N_RIBS = 3
# design rules
assert V["CLAMP_BAR_W"] / 2 - V["CLAMP_SCREW_SPACING"] / 2 - (V["POST_R"] + V["POCKET_CLR"]) >= 1.2, "pocket breaks out of the side of the bar"
assert V["CLAMP_SCREW_SPACING"] / 2 - (V["POST_R"] + V["POCKET_CLR"]) >= V["CORD_OD"] / 2, "pocket runs into the cord groove"
assert V["CLAMP_T"] - V["HEAD_DEPTH"] - (V["POST_H"] + V["POCKET_CLR"]) >= 1.5, "less than 1.5 mm of bar under the screw head"
assert V["CLAMP_HOLE_X"] + V["POST_R"] + V["POCKET_CLR"] <= V["CLAMP_BAR_L"] - 1.2, "pocket breaks out of the wall-side end"
assert V["CLAMP_RIB_X0"] + (N_RIBS - 1) * V["CLAMP_RIB_PITCH"] + V["CLAMP_RIB_W"] <= V["CLAMP_BAR_L"], "grip rib past the end of the bar"

S.box("Bar", 0, "-CLAMP_BAR_W/2", 0, "CLAMP_BAR_L", "CLAMP_BAR_W/2", "CLAMP_T", "new")
S.cyl("Groove", 0, 0, -1, "CLAMP_BAR_L + 1", "CORD_OD/2 - CLAMP_GRIP", "cut", axis="X")
for s, tag in ((-1, "a"), (1, "b")):
    sy = "%d*CLAMP_SCREW_SPACING/2" % s
    S.cyl("Screw_" + tag, "CLAMP_HOLE_X", sy, -1, "CLAMP_T + 1", "SCREW_CLEAR_D/2", "cut")
    S.cyl("Pocket_" + tag, "CLAMP_HOLE_X", sy, -1, "POST_H + POCKET_CLR", "POST_R + POCKET_CLR", "cut")
    S.cyl("Head_" + tag, "CLAMP_HOLE_X", sy, "CLAMP_T - HEAD_DEPTH", "CLAMP_T + 1", "HEAD_D/2", "cut")
for k in range(N_RIBS):
    x = "CLAMP_RIB_X0 + %d*CLAMP_RIB_PITCH" % k
    S.box("Rib%d" % (k + 1), x, "-CORD_OD/2", 0, x + " + CLAMP_RIB_W", "CORD_OD/2", "CLAMP_RIB_H", "join")
S.cmd("appearance.assign", bodies=[BODY], color="#ffd000")
S.cmd("body.print_face", body=BODY, point=[1.0, 0.0, V["CLAMP_T"]])      # screw-head face down, groove and pockets up

def placement(side, jy):
    """Row-major 3x4: the bar on its boss (outer end at the outer end of the boss, flat face on the boss top)."""
    if side < 0: return [1, 0, 0, V["OX0"] - V["CLAMP_LEN"], 0, 1, 0, ev(jy), 0, 0, 1, V["CORD_CZ"]]
    return [-1, 0, 0, V["OX1"] + V["CLAMP_LEN"], 0, -1, 0, ev(jy), 0, 0, 1, V["CORD_CZ"]]

def fit_check():
    """Both bars on their bosses against the base: no interference, the measured gap to the end wall."""
    cmds = [{"command": "component.insert_design", "params": {"path": part_file("base.sc"), "name": "Base"}}]
    for (ref, side, jy, _x0, _x1) in BOSSES:
        cmds.append({"command": "component.insert_design", "params": {"path": p("clamp.sc"), "name": "Clamp_" + ref, "matrix": placement(side, jy)}})
    res = run_script(cmds, None, "clampfit", save=p("_clampfit.sc"))
    base = res[0]["bodies"]; bars = [r["bodies"][0] for r in res[1:]]
    assert len(base) == 1 and len(bars) == 2, "unexpected bodies: %s %s" % (base, bars)
    chk = [{"command": "inspect.interference", "params": {"bodies": bars, "against": base}},
           {"command": "inspect.clearance", "params": {"bodies": bars, "against": base, "clearance": 3.0}},
           {"command": "inspect.measure", "params": {"bodies": bars}}]
    inter, clr, meas = run_script(chk, p("_clampfit.sc"), "clampchk")
    cleanup("_clampfit.sc", "_clampfit.sc.bak")
    bad = inter.get("interferences", []) + clr.get("overlaps", [])
    unchecked = inter.get("unchecked", []) + clr.get("unchecked", [])
    print("Fit check, 2 clamp bars on the base's bosses:")
    print("  interferences: %d, unchecked pairs: %d" % (len(bad), len(unchecked)))
    for x in bad: print("  INTERFERES: %s x %s (%s mm3)" % (x["a"], x["b"], x.get("volume_mm3")))
    assert not bad and not unchecked, "a clamp bar interferes with the base"
    seat = {n["a"] if n["a"] in bars else n["b"]: n["distance_mm"] for n in clr.get("near", [])}
    for b in bars:
        assert b in seat and seat[b] < 1e-3, "%s does not seat on its boss (%.3f mm)" % (b, seat.get(b, 9))
    walls = []
    for b in meas["bodies"]:
        bb = b["bbox"]
        walls.append(bb["min"][0] - V["OX1"] if bb["min"][0] > 0 else V["OX0"] - bb["max"][0])
        assert abs(bb["min"][2] - V["CORD_CZ"]) < 1e-3, "bar is not on the boss top"
    print("  %-52s contact (as designed)" % "bar flat face -> boss top")
    print("  %-52s min %.2f mm" % ("bar end -> end wall outer face", min(walls)))
    print("  %-52s %.2f mm radial, %.2f mm over the post (by construction)" % ("pocket -> boss post", V["POCKET_CLR"], V["POCKET_CLR"]))
    assert min(walls) >= V["CLAMP_WALL_CLR"] - 0.02, "bar closer to the end wall than CLAMP_WALL_CLR"

def main():
    need("base.sc")
    b = build(S, "clamp", [BODY])[BODY]
    check_bbox(b, [0, -V["CLAMP_BAR_W"] / 2, 0], [V["CLAMP_BAR_L"], V["CLAMP_BAR_W"] / 2, V["CLAMP_T"]])
    # analytic volume: block - groove (half cylinder) - 2 x (pocket + screw hole above it + head recess) + ribs in the groove
    L, W, T, r = V["CLAMP_BAR_L"], V["CLAMP_BAR_W"], V["CLAMP_T"], V["CORD_OD"] / 2 - V["CLAMP_GRIP"]
    pk, hd = V["POST_H"] + V["POCKET_CLR"], V["HEAD_DEPTH"]
    hole = math.pi * ((V["POST_R"] + V["POCKET_CLR"]) ** 2 * pk + (V["SCREW_CLEAR_D"] / 2) ** 2 * (T - pk - hd) + (V["HEAD_D"] / 2) ** 2 * hd)
    h = V["CLAMP_RIB_H"]; seg = r * r * math.acos(h / r) - h * math.sqrt(r * r - h * h)   # groove section above the rib top
    rib = (math.pi * r * r / 2 - seg) * V["CLAMP_RIB_W"]
    exp = L * W * T - math.pi * r * r / 2 * L - 2 * hole + N_RIBS * rib
    assert abs(b["volume_mm3"] - exp) < 0.002 * exp, "volume %.1f mm3, expected %.1f" % (b["volume_mm3"], exp)
    print("CLAMP BAR built: %d features, %d faces, volume %.1f mm3 (expected %.1f), %.1f x %.1f x %.1f mm" % (S.n_features(), b["faces"], b["volume_mm3"], exp, L, W, T))
    fit_check()
    under = V["CLAMP_T"] - V["HEAD_DEPTH"] - V["POST_H"] - V["POCKET_CLR"]
    eng = SCREW_LEN - under
    assert 3.0 <= eng <= V["INSERT_DEPTH"] - 0.3, "clamp screw: engagement %.1f mm" % eng
    print("  clamp M3 x %d: %.1f mm under the head, %.1f mm in the insert" % (SCREW_LEN, under, eng))
    if OVER:
        cleanup("clamp.json", "clamp.sc"); print("what-if run with %s: all checks passed, nothing written" % ", ".join("%s=%s" % kv for kv in OVER.items())); return
    export("clamp", ["clamp.step"])
    run_script([{"command": "file.export_stl", "params": {"path": p("clamp_x2.stl"), "quality": "standard", "lay_on_print_faces": True}}], p("clamp.sc"), "clampstl")
    print("written: case/solidcraft/clamp.sc, clamp.step, clamp_x2.stl (print two: screw-head face down, no supports)")

if __name__ == "__main__":
    main()
