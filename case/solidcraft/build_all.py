#!/usr/bin/env python3
"""Rebuild the whole ESP32-Relay-B case in dependency order: base, display module, lid, clamp bar, assembly.

    python3 case/solidcraft/build_all.py               # every part with its checks, then the assembly
    python3 case/solidcraft/build_all.py HEADROOM=30   # what-if on every part (nothing written, no assembly)
    python3 case/solidcraft/build_all.py --no-base     # leave base.sc alone (when it is open in the app)

A part whose check fails stops the run there. Close a design in the SolidCraft app before rebuilding it.
"""
import os, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
args = [a for a in sys.argv[1:] if a != "--no-base"]
steps = ["build_base.py", "build_oled.py", "build_lid.py", "build_clamp.py", "build_assembly.py"]
if "--no-base" in sys.argv: steps.remove("build_base.py")
if any("=" in a for a in args): steps.remove("build_assembly.py")
for s in steps:
    print("=" * 20, s)
    if subprocess.run([sys.executable, os.path.join(HERE, s)] + args).returncode != 0:
        sys.exit("%s failed: stopped" % s)
