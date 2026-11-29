#!/bin/zsh
# Refresh the README gallery in docs/: KiCad 3D renders of the board and the schematic PDF + preview.
# The case views (docs/case-*.png) come from Rhino: run case/esp32_relay_b_case.py, then capture the Perspective view in
# Rendered mode with CASE::BOARD and CASE::CLAMP hidden (lid on / lid off / top), crop and scale to 1600 px wide.
set -e
KC=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
cd "$(dirname "$0")/.."
P=ESP32-Relay-B
mkdir -p docs
$KC pcb render --side top --quality high --floor -w 1800 -h 1150 -o docs/pcb-top.png $P.kicad_pcb >/dev/null
$KC pcb render --side bottom --quality high --floor -w 1800 -h 1150 -o docs/pcb-bottom.png $P.kicad_pcb >/dev/null
$KC pcb render --side top --quality high --floor --perspective --rotate '-35,0,30' --zoom 0.95 -w 1800 -h 1250 -o docs/pcb-iso.png $P.kicad_pcb >/dev/null
for f in docs/pcb-*.png; do sips -Z 1600 "$f" >/dev/null; done
cp out/$P-sch.pdf docs/schematic.pdf
pdftoppm -r 72 -f 1 -l 1 -png out/$P-sch.pdf docs/schematic && mv docs/schematic-1.png docs/schematic.png
rm -f docs/Icon*
ls -la docs
