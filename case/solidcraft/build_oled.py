#!/usr/bin/env python3
"""1.3" SH1106 OLED module as a SolidCraft design: a reference part for the lid and the assembly, not printed.

    python3 case/solidcraft/build_oled.py

Its own frame: origin at the PCB centre on its FRONT face, +Z out of the glass, +Y toward the header edge.
Measured on the part: PCB outline, hole pattern, glass height. From the listing / typical for this module: glass outline,
active area, header position. The header is the right-angle one the lid needs (pins along the back of the PCB, away from
the header edge); OledBack is the allowance for the parts on the back, drawn as one slab.
Writes oled.sc and oled.step.
"""
from case_common import OLED_PARAMS, OVER, V, Script, build, check_bbox, export, cleanup

S = Script("OledPCB", OLED_PARAMS)
HW, HH, T = "OLED_PCB_W/2", "OLED_PCB_H/2", "OLED_PCB_T"
S.box("PCB", "-" + HW, "-" + HH, "-" + T, HW, HH, 0, "new")
S.fillet("PCBCorners", [(sx + HW, sy + HH, "-OLED_PCB_T/2") for sx in ("-", "") for sy in ("-", "")], 1.0)
for i, (sx, sy) in enumerate((sx, sy) for sx in (-1, 1) for sy in (-1, 1)):
    S.cyl("Hole%d" % (i + 1), "%d*OLED_HOLE_DX/2" % sx, "%d*OLED_HOLE_DY/2" % sy, "-OLED_PCB_T - 1", 1, "OLED_HOLE_D/2", "cut")
GY0 = "-OLED_HOLE_DY/2 + OLED_FLAT_PEG"                    # glass: its far edge at the flats of the peg posts
S.box("Glass", "-OLED_GLASS_W/2", GY0, 0, "OLED_GLASS_W/2", GY0 + " + OLED_GLASS_H", "OLED_GLASS", "new", body="OledGlass")
S.box("Active", -14.7, "OLED_WIN_DY - 7.35", "OLED_GLASS", 14.7, "OLED_WIN_DY + 7.35", "OLED_GLASS + 0.02", "new", body="OledActive")   # 29.4 x 14.7 lit area
S.box("Back", "-%s + 4" % HW, "-%s + 1" % HH, "-OLED_PCB_T - OLED_BACK", HW + " - 4", HH + " - 5", "-" + T, "new", body="OledBack")
HY = HH + " - 1.8"                                         # header row, between the two holes on the header edge
S.box("Header", -5.08, HY + " - 1.27", "-OLED_PCB_T - 2.54", 5.08, HY + " + 1.27", "-" + T, "new", body="OledHeader")
PINS = []
for i in range(4):
    px, name = (i - 1.5) * 2.54, "OledPin%d" % (i + 1)
    S.box("PinLeg%d" % (i + 1), px - 0.32, HY + " - 1.27 - 6.0", "-OLED_PCB_T - 1.59", px + 0.32, HY + " + 0.32", "-OLED_PCB_T - 0.95", "new", body=name)   # along the back
    S.box("PinStub%d" % (i + 1), px - 0.32, HY + " - 0.32", "-OLED_PCB_T - 1.59", px + 0.32, HY + " + 0.32", 1.0, "join", body=name)                  # through the PCB
    PINS.append(name)
COLORS = {"OledPCB": "#143c82", "OledGlass": "#0f0f12", "OledActive": "#3c82c8", "OledBack": "#464646", "OledHeader": "#191919"}
for b, c in COLORS.items():
    S.cmd("appearance.assign", bodies=[b], color=c)
S.cmd("appearance.assign", bodies=PINS, color="#d2b45a")
BODIES = list(COLORS) + PINS

def main():
    bodies = build(S, "oled", BODIES)
    check_bbox(bodies["OledPCB"], [-V["OLED_PCB_W"] / 2, -V["OLED_PCB_H"] / 2, -V["OLED_PCB_T"]], [V["OLED_PCB_W"] / 2, V["OLED_PCB_H"] / 2, 0])
    pcb = V["OLED_PCB_W"] * V["OLED_PCB_H"] * V["OLED_PCB_T"] - (4 - 3.14159265) * V["OLED_PCB_T"] - 4 * 3.14159265 * (V["OLED_HOLE_D"] / 2) ** 2 * V["OLED_PCB_T"]
    assert abs(bodies["OledPCB"]["volume_mm3"] - pcb) < 0.01 * pcb, "PCB volume %.1f, expected %.1f" % (bodies["OledPCB"]["volume_mm3"], pcb)
    assert -V["OLED_HOLE_DY"] / 2 + V["OLED_FLAT_PEG"] + V["OLED_GLASS_H"] <= V["OLED_HOLE_DY"] / 2 - V["OLED_FLAT_POST"], "glass runs into the flats of the header-side posts"
    print("OLED module built: %d bodies, PCB %.1f x %.1f x %.1f mm, glass %.2f mm proud" % (len(bodies), V["OLED_PCB_W"], V["OLED_PCB_H"], V["OLED_PCB_T"], V["OLED_GLASS"]))
    if OVER:
        cleanup("oled.json", "oled.sc"); print("what-if run: nothing written"); return
    export("oled", ["oled.step"])
    print("written: case/solidcraft/oled.sc, oled.step (reference part: origin PCB centre on the front face, +Z out of the glass)")

if __name__ == "__main__":
    main()
