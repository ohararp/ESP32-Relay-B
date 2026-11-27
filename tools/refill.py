#!/usr/bin/env python3
"""Refill all zones with the PROJECT design rules (hole clearance, clearances from the .kicad_pro / .kicad_dru) and save.

build_pcb.py / autoroute.py fill zones from scripting without the project loaded, so their fills ignore the project's
0.35 mm hole clearance; kicad-cli's DRC refills before checking, which hid the difference while the Gerbers carried the
scripted fill. make_outputs.sh runs this first so DRC, Gerbers and the saved board all hold the same fill.
Usage: <KiCad python> tools/refill.py [board.kicad_pcb]"""
import os, sys
import pcbnew

board_path = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "..", "ESP32-Relay-B.kicad_pcb"))
pro = os.path.splitext(board_path)[0] + ".kicad_pro"
sm = pcbnew.GetSettingsManager()
assert sm.LoadProject(pro), "cannot load " + pro
b = pcbnew.LoadBoard(board_path)
ds = b.GetDesignSettings()
print("refill: rules hole clearance %.2f mm, clearance %.2f mm, zones %d" % (ds.m_HoleClearance / 1e6, ds.m_MinClearance / 1e6, len(b.Zones())))
pcbnew.ZONE_FILLER(b).Fill(b.Zones())
pcbnew.SaveBoard(board_path, b, True)
print("refill: saved", os.path.basename(board_path))
try:
    sm.UnloadProject(sm.GetProject(pro), False)     # do not re-save .kicad_pro/.kicad_prl (the manager reorders them on save)
except Exception as e:
    print("refill: project unload:", e)
