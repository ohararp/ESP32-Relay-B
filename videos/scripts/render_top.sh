#!/bin/sh
# Top views of the board for the tour and isolation shots: overlay/board_top.png and board_top_hi.png.
# The crops cut the render down to the board plus its shadow margin; build.py's BX/BW/BY/BH
# percentages describe where the 146 x 86 mm board sits inside the cropped image.
K=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
cd "$(dirname "$0")/.."
mkdir -p frames
"$K" pcb render -o frames/top.png -w 2160 -h 1400 --side top --zoom 0.95 --quality high --background transparent ../ESP32-Relay-B.kicad_pcb
"$K" pcb render -o frames/top_hi.png -w 4320 -h 2800 --side top --zoom 0.95 --quality high --background transparent ../ESP32-Relay-B.kicad_pcb
ffmpeg -y -v error -i frames/top.png -vf "crop=1418:863:355:234" overlay/board_top.png
ffmpeg -y -v error -i frames/top_hi.png -vf "crop=2836:1726:710:468" overlay/board_top_hi.png
