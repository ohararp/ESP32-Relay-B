#!/usr/bin/env python3
"""ESP32-Relay-B enclosure ASSEMBLY as a SolidCraft design: every part linked in where it sits.

    python3 case/solidcraft/build_assembly.py            # assemble, check, export
    python3 case/solidcraft/build_assembly.py --no-board # without the board model

Needs base.sc, lid.sc, clamp.sc and oled.sc next to it (build_base.py, build_oled.py, build_lid.py, build_clamp.py; or
build_all.py for the lot) and ../../out/ESP32-Relay-B.step.

assembly.sc holds no geometry of its own: six linked components, so a part rebuilt by its script is picked up with
Update Links (or by running this again).
  Base      base.sc    as modelled
  Lid       lid.sc     as modelled (bodies Lid and Accent)
  Clamp_J3  clamp.sc   on the AC-in boss
  Clamp_J4  clamp.sc   on the AC-out boss, turned 180 degrees (the same linked part)
  OLED      oled.sc    on the lid posts, glass in the window
  PCB       the board STEP on the standoffs

ASSEMBLY CHECK, on the assembled design: exact interference between every pair of bodies of different components, and
every pair closer than NEAR mm. The contacts that are allowed are the ones the parts are built to make (CONTACTS); any
other contact, or any interference, fails the run and nothing is exported.
DESIGNED CLEARANCES, measured on the assembled design as well: each button pad to its switch plunger (BTN_GAP), and the
lid's ear drops and lip against the base (EAR_CLR, EAR_Z_CLR, LIP_CLR) from pieces of the lid cut out below the lid plane.
Writes assembly.sc, assembly.step, assembly.png and assembly_interface.png (the button side).
"""
import json, os, sys
from case_common import HERE, BOARD_STEP, OVER, V, GEO, BOSSES, run, run_script, need, cleanup, p
from build_clamp import placement as clamp_matrix
from build_lid import oled_matrix

NEAR = 0.5
# component pairs that touch by design
CONTACTS = {frozenset(("Base", "Lid")): "lid plate on the wall tops",
            frozenset(("Base", "Clamp_J3")): "clamp bar on its boss", frozenset(("Base", "Clamp_J4")): "clamp bar on its boss",
            frozenset(("Lid", "OLED")): "display PCB on the lid posts, glass edge on the peg-post flats",
            frozenset(("Base", "PCB")): "board on its standoffs"}

def main():
    assert not OVER, "the assembly is built from the saved parts: rebuild them with the override instead"
    with_board = "--no-board" not in sys.argv
    need("base.sc", "lid.sc", "clamp.sc", "oled.sc")
    cmds, names = [], []
    def link(name, path, **kw):
        cmds.append({"command": "component.insert_design", "params": dict({"path": path, "name": name}, **kw)}); names.append(name)
    link("Base", "base.sc")
    link("Lid", "lid.sc")
    for k, (ref, side, jy, _x0, _x1) in enumerate(BOSSES):
        link("Clamp_" + ref, "clamp.sc", matrix=clamp_matrix(side, jy), **({"reuse": True} if k else {}))
    link("OLED", "oled.sc", matrix=oled_matrix())
    if with_board:
        if not os.path.exists(BOARD_STEP):
            sys.exit("%s not found (run tools/make_outputs.sh), or pass --no-board" % BOARD_STEP)
        cmds.append({"command": "file.insert_step", "params": {"path": os.path.relpath(BOARD_STEP, HERE), "flatten": True, "name": "PCB", "link": True,
                                                              "matrix": [1, 0, 0, 0, 0, 1, 0, V["BH"], 0, 0, 1, V["Z_BOARD"]]}})
        names.append("PCB")
    # the links are written relative to this folder, so the project can move
    json.dump({"commands": cmds}, open(p("assembly.json"), "w"), indent=1)
    r = run(["run", "assembly.json", "--script-relative", "--save", "_assembly.sc", "--results", "--json-out", "_assembly_res.json", "--quiet"], cwd=HERE)
    if r.returncode != 0:
        cleanup("_assembly_res.json", "_assembly.sc"); sys.exit("ASSEMBLY FAILED\n" + r.stderr[-3000:])
    res = json.load(open(p("_assembly_res.json"))); cleanup("_assembly_res.json")
    comp = {}                                        # body -> component
    for name, rr in zip(names, res):
        bodies = rr.get("bodies")
        if bodies is None:                           # a second placement of a link already made: its bodies, by measurement below
            continue
        for b in bodies: comp[b] = name
    meas = run_script([{"command": "inspect.measure", "params": {}}], p("_assembly.sc"), "asmmeas")[0]
    for b in meas["bodies"]:                         # the reused clamp link's second placement
        if b["name"] not in comp:
            assert "Clamp" in b["name"], "body of no component: %s" % b["name"]
            comp[b["name"]] = "Clamp_J4"
    count = {n: sum(1 for c in comp.values() if c == n) for n in names}
    assert all(count[n] >= 1 for n in names), "a component came in empty: %s" % count
    print("ASSEMBLY: %d components, %d bodies (%s)" % (len(names), len(comp), ", ".join("%s %d" % (n, count[n]) for n in names)))

    out = run_script([{"command": "inspect.interference", "params": {"skip_within": "component", "budget_s": 900}},
                      {"command": "inspect.clearance", "params": {"skip_within": "component", "clearance": NEAR}}], p("_assembly.sc"), "asmchk")
    inter, clr = out
    bad = [(i["a"], i["b"], i.get("volume_mm3")) for i in inter.get("interferences", [])] + [(o["a"], o["b"], o["volume_mm3"]) for o in clr.get("overlaps", [])]
    # the board on its standoffs is the pair the base's own board check leaves to the kernel as well
    unchecked = [u for r_ in out for u in r_.get("unchecked", []) if {comp.get(u["a"]), comp.get(u["b"])} != {"Base", "PCB"}]
    print("Assembly check, every pair of bodies of different components (exact solids):")
    print("  checked: %s; interferences: %d, unchecked pairs: %d" % ("%d bodies, %d close pairs, %d intersected exactly" % (inter["checked"], inter["pairs_candidate"], inter["pairs_intersected"]), len(bad), len(unchecked)))
    for x in bad[:10]: print("  INTERFERES: %s x %s (%s mm3)" % x)
    for u in unchecked[:10]: print("  UNCHECKED: %s x %s: %s" % (u["a"], u["b"], u["reason"][:120]))
    tight = {}                                       # component pair -> (distance, a, b)
    for n in clr.get("near", []):
        k = frozenset((comp[n["a"]], comp[n["b"]]))
        if k not in tight or n["distance_mm"] < tight[k][0]: tight[k] = (n["distance_mm"], n["a"], n["b"])
    odd = []
    for k, (d, a, b) in sorted(tight.items(), key=lambda kv: kv[1][0]):
        pair = " x ".join(sorted(k))
        if d < 1e-3:
            why = CONTACTS.get(k)
            print("  %-20s contact   %s" % (pair, ("as designed: " + why) if why else "NOT EXPECTED (%s x %s)" % (a, b)))
            if not why: odd.append(pair)
        else:
            print("  %-20s %.2f mm   (%s x %s)" % (pair, d, a, b))
    for k, why in CONTACTS.items():
        if all(c in names for c in k):
            assert k in tight and tight[k][0] < 1e-3, "%s: not in contact (%s)" % (" x ".join(sorted(k)), why)
    print("  every other pair of components: more than %.1f mm apart" % NEAR)
    bad_clr = designed_clearances(comp, clr, with_board)
    if bad or unchecked or odd or bad_clr:
        cleanup("_assembly.sc", "_assembly.sc.bak")
        sys.exit("ASSEMBLY CHECK FAILED: %d interferences, %d unchecked pairs, %d contacts that are not designed, %d clearances off: %s" % (
            len(bad), len(unchecked), len(odd), len(bad_clr), "; ".join(bad_clr)))

    os.replace(p("_assembly.sc"), p("assembly.sc")); cleanup("_assembly.sc.bak", "assembly.sc.bak")
    r = run(["run", "--in", "assembly.sc", "--out", "assembly.step", "--quiet"], cwd=HERE)
    if r.returncode != 0:
        sys.exit("EXPORT FAILED\n" + r.stderr[-3000:])
    r = run(["snapshot", "--in", "assembly.sc", "--out", "assembly.png", "--view", "iso", "--width", "1600", "--height", "1000", "--no-grid", "--no-axes"], cwd=HERE)
    # the interface wall, square on from outside: the button tongues, USB-C, microSD and Qwiic openings
    cam = {"target": [V["BW"] / 2, V["OY1"], V["Z_LID_TOP"] / 2], "yaw": 3.14159265, "pitch": 0.0, "distance": 150}
    run(["snapshot", "--in", "assembly.sc", "--out", "assembly_interface.png", "--camera", json.dumps(cam), "--width", "1600", "--height", "560", "--no-grid", "--no-axes"], cwd=HERE)
    print("written: case/solidcraft/assembly.sc (linked: base.sc, lid.sc, clamp.sc x 2, oled.sc%s), assembly.step%s" % (
        ", the board STEP" if with_board else "", ", assembly.png" if r.returncode == 0 else ""))

def designed_clearances(comp, clr, with_board):
    """The gaps the parts are designed round, measured again where the parts sit in the assembly. Returns the ones that are off."""
    off = []
    def line(label, d, want, tol, note=""):
        ok = abs(d - want) <= tol if tol else d >= want - 0.02
        print("  %-52s %.2f mm  (designed %.2f)%s%s" % (label, d, want, note, "" if ok else "   OFF"))
        if not ok: off.append("%s %.2f mm, designed %.2f" % (label, d, want))
    print("Designed clearances, on the assembled design:")
    # ---- button pads -> switch plungers: the base against the switch bodies of the board, at the plunger tips
    if with_board:
        btn = [b["x"] for b in GEO["edge_parts"]["buttons"]]
        gap = {}
        for n in clr.get("near", []):
            if {comp[n["a"]], comp[n["b"]]} != {"Base", "PCB"}: continue
            at = n["from"] if comp[n["a"]] == "PCB" else n["to"]          # the point on the board part
            if at[1] > V["BH"] + V["GAP_IF"] - 0.05 and abs(at[2] - (V["Z_TOP"] + V["BTN_Z"])) < 1.5:
                i = min(range(len(btn)), key=lambda k: abs(btn[k] - at[0]))
                if abs(btn[i] - at[0]) < 2.5 and (i not in gap or n["distance_mm"] < gap[i]): gap[i] = n["distance_mm"]
        if sorted(gap) != list(range(len(btn))):
            print("  button pad -> plunger tip: plungers found at %d of %d pads   OFF" % (len(gap), len(btn)))
            off.append("button pads: %d of %d plungers found" % (len(gap), len(btn)))
        else:
            for i, name in enumerate(("A", "B", "C", "RESET", "BOOT")[:len(btn)]):
                line("button %s pad -> plunger tip" % name, gap[i], V["BTN_GAP"], 0.05)
    # ---- lid -> base: pieces of the lid below the lid plane (the plate itself sits on the wall tops), against the base
    zc, e, li = V["Z_CASE_TOP"], 0.02, V["LIP_T"] + 0.05
    ex0, ex1 = V["OX0"] - V["EAR_OUT"] - V["EAR_R"] - 1, V["OX1"] + V["EAR_OUT"] + V["EAR_R"] + 1
    probes = {"AsmLip": [(V["IX0"] - 1, V["IY0"] - 1, zc - V["LIP_DEPTH"] - 1, V["IX1"] + 1, V["IY1"] + 1, zc - e, "new"),
                         (V["LIPX0"] + li, V["LIPY0"] + li, zc - V["LIP_DEPTH"] - 2, V["LIPX1"] - li, V["LIPY1"] - li, zc, "cut")],
              "AsmEars": [(ex0, V["OY0"] - 1, V["EAR_TOP"] - 1, V["OX0"], V["OY1"] + 1, zc - e, "new"), (V["OX1"], V["OY0"] - 1, V["EAR_TOP"] - 1, ex1, V["OY1"] + 1, zc - e, "join")],
              "AsmEarsSide": [(ex0, V["OY0"] - 1, zc - 1.2, V["OX0"], V["OY1"] + 1, zc - e, "new"), (V["OX1"], V["OY0"] - 1, zc - 1.2, ex1, V["OY1"] + 1, zc - e, "join")]}
    lid = [b for b, c in comp.items() if c == "Lid" and "Accent" not in b]
    base = [b for b, c in comp.items() if c == "Base"]
    assert len(lid) == 1 and len(base) == 1, "expected one lid body and one base body: %s, %s" % (lid, base)
    cmds = []
    for name, boxes in probes.items():
        for k, (x0, y0, z0, x1, y1, z1, op) in enumerate(boxes):
            pr = {"length": x1 - x0, "width": y1 - y0, "height": z1 - z0, "corner": [x0, y0, z0], "operation": op, "name": "%s_%d" % (name, k)}
            if op == "new": pr["body_name"] = name
            else: pr["targets"] = [name]
            cmds.append({"command": "solid.box", "params": pr})
        cmds.append({"command": "solid.combine", "params": {"target": name, "tools": lid, "operation": "intersect", "keep_tools": True, "name": name + "_cut"}})
    i_last = len(cmds) - 1
    cmds.append({"command": "inspect.clearance", "params": {"against": base, "clearance": 5.0}})
    res = run_script(cmds, p("_assembly.sc"), "asmclr")
    pieces = {name: [b for b in res[i_last]["bodies"] if b == name or b.startswith(name + " (")] for name in probes}
    c2 = res[-1]
    for name, label, want in (("AsmEarsSide", "lid ear drop -> end wall, sideways", V["EAR_CLR"]), ("AsmEars", "lid ear drop -> pilaster top", V["EAR_Z_CLR"]),
                              ("AsmLip", "lid lip -> inner wall face", V["LIP_CLR"])):
        bs = pieces[name]
        ds = [n["distance_mm"] for n in c2.get("near", []) if n["a"] in bs or n["b"] in bs]
        ov = [o for o in c2.get("overlaps", []) if o["a"] in bs or o["b"] in bs]
        if not bs or not ds or ov:
            print("  %-52s not measured (%d pieces, %d overlaps)   OFF" % (label, len(bs), len(ov))); off.append(label + ": not measured")
        else:
            line(label, min(ds), want, 0.03, ", %d piece%s" % (len(bs), "" if len(bs) == 1 else "s"))
    return off

if __name__ == "__main__":
    main()
