"""Mains copper (zones, tracks, pads, board outline) of the board as JSON, for the copper-plane shot.

    /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \\
        scripts/dump_copper.py ../ESP32-Relay-B.kicad_pcb overlay/board_copper.json
"""
import pcbnew, json, sys
b = pcbnew.LoadBoard(sys.argv[1])
mm = pcbnew.ToMM
NETS = ("/L_IN", "/L_FUSED", "/L_SW", "/N_IN", "/N_OUT", "/E")
out = {"zones": [], "tracks": [], "pads": [], "edge": [], "info": {}}
def chain(c): return [(mm(c.CPoint(i).x), mm(c.CPoint(i).y)) for i in range(c.PointCount())]
for z in b.Zones():
    n = z.GetNetname()
    if n not in NETS: continue
    for lid in z.GetLayerSet().Seq():
        ps = z.GetFilledPolysList(lid)
        for i in range(ps.OutlineCount()):
            out["zones"].append({"net": n, "layer": b.GetLayerName(lid), "outline": chain(ps.Outline(i)),
                                 "holes": [chain(ps.Hole(i, k)) for k in range(ps.HoleCount(i))]})
for t in b.GetTracks():
    n = t.GetNetname()
    if n not in NETS or t.GetClass() != "PCB_TRACK": continue
    out["tracks"].append({"net": n, "layer": b.GetLayerName(t.GetLayer()), "w": mm(t.GetWidth()),
                          "a": (mm(t.GetStart().x), mm(t.GetStart().y)), "b": (mm(t.GetEnd().x), mm(t.GetEnd().y))})
for fp in b.GetFootprints():
    for p in fp.Pads():
        n = p.GetNetname()
        if n not in NETS: continue
        bb = p.GetBoundingBox()
        out["pads"].append({"net": n, "ref": fp.GetReference(), "num": p.GetNumber(), "x": mm(p.GetPosition().x), "y": mm(p.GetPosition().y),
                            "w": mm(bb.GetWidth()), "h": mm(bb.GetHeight()), "tht": p.HasHole()})
ps = pcbnew.SHAPE_POLY_SET()
b.GetBoardPolygonOutlines(ps, False)
for i in range(ps.OutlineCount()):
    out["edge"].append({"outline": chain(ps.Outline(i)), "holes": [chain(ps.Hole(i, k)) for k in range(ps.HoleCount(i))]})
json.dump(out, open(sys.argv[2], "w"))
from collections import Counter
print(Counter((z["net"], z["layer"]) for z in out["zones"]))
print(Counter((t["net"], t["layer"], t["w"]) for t in out["tracks"]))
print(len(out["pads"]), "pads;", len(out["edge"]), "outlines", [len(e["holes"]) for e in out["edge"]])
