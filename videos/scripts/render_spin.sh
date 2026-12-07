#!/bin/sh
# Render a full iso spin of the board: render_spin.sh <first> <last>
K=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
cd "$(dirname "$0")/.."
i=$1
while [ "$i" -le "$2" ]; do
  a=$((i * 4 + 35))
  f=$(printf "frames/spin/%04d.png" "$i")
  [ -f "$f" ] || "$K" pcb render -o "$f" -w 1080 -h 1080 --rotate "-55,0,$a" --perspective --zoom 0.72 \
      --quality high --background transparent ../ESP32-Relay-B.kicad_pcb >/dev/null 2>&1
  i=$((i + 1))
done
