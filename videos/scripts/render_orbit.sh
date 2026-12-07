#!/bin/sh
# Slow iso orbit of the board, 210 frames: render_orbit.sh <first> <last>
K=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
cd "$(dirname "$0")/.."
mkdir -p frames/orbit
i=$1
while [ "$i" -le "$2" ]; do
  a=$(echo "scale=3; 200 + $i * 80 / 209" | bc)
  f=$(printf "frames/orbit/%04d.png" "$i")
  [ -f "$f" ] || "$K" pcb render -o "$f" -w 1080 -h 1080 --rotate "-48,0,$a" --perspective --zoom 0.86 \
      --quality high --background transparent ../ESP32-Relay-B.kicad_pcb >/dev/null 2>&1
  i=$((i + 1))
done
