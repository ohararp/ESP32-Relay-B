#!/bin/zsh
# Regenerate review and fabrication outputs for ESP32-Relay with kicad-cli (KiCad 10).
# JLCPCB-style Gerber/drill/CPL options mirror the Bouni kicad-jlcpcb-tools plugin.
set -e
KC=/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli
cd "$(dirname "$0")/.."
P=ESP32-Relay-B
mkdir -p out/gerber out/sch_svg
setopt null_glob; rm -f out/gerber/*
$KC sch erc --severity-all --format json -o out/erc.json $P.kicad_sch >/dev/null
$KC sch export pdf -o out/$P-sch.pdf $P.kicad_sch >/dev/null
$KC sch export netlist --format kicadsexpr -o out/$P.net $P.kicad_sch >/dev/null
KPY=/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3
$KPY tools/refill.py $P.kicad_pcb 2>/dev/null | grep '^refill' || true      # zone fill with the PROJECT rules: DRC below checks what ships
$KC pcb drc --schematic-parity --severity-all --format json -o out/drc.json $P.kicad_pcb >/dev/null || true
$KC pcb export pdf --layers F.Cu,In1.Cu,In2.Cu,In3.Cu,In4.Cu,B.Cu,Edge.Cuts,F.SilkS,B.SilkS --mode-multipage -o out/$P-pcb.pdf $P.kicad_pcb >/dev/null
$KC pcb export svg --layers F.Cu,B.Cu,Edge.Cuts,F.SilkS,F.CrtYd --page-size-mode 2 --mode-single -o out/pcb_all.svg $P.kicad_pcb >/dev/null
$KC pcb export svg --layers F.Cu,Edge.Cuts,F.SilkS,F.Fab --page-size-mode 2 --mode-single -o out/pcb_top.svg $P.kicad_pcb >/dev/null
$KC pcb export svg --layers B.Cu,Edge.Cuts,B.SilkS --page-size-mode 2 --mode-single -o out/pcb_bot.svg $P.kicad_pcb >/dev/null
$KC pcb render --side top --quality high -w 2400 -h 1700 -o out/pcb_3d_top.png $P.kicad_pcb >/dev/null
$KC pcb render --side bottom --quality high -w 2400 -h 1700 -o out/pcb_3d_bottom.png $P.kicad_pcb >/dev/null
# --subst-models: footprints link the LCSC .wrl models; the same-named .step beside each one is used for the STEP export
# (Fuse_TR5 and MeanWell_IRM-10 have no vendor model: tools/make_3d_models.py writes their .wrl and .step from the datasheets)
$KC pcb export step --subst-models -f -o out/$P.step $P.kicad_pcb >/dev/null 2>&1 || true
# VRML carries every 3D model; the case script imports it
$KC pcb export vrml --units mm --user-origin 0x0mm -f -o out/$P.wrl $P.kicad_pcb >/dev/null 2>&1 || true
# JLCPCB fabrication files
$KC pcb export gerbers -o out/gerber/ --layers F.Cu,In1.Cu,In2.Cu,In3.Cu,In4.Cu,B.Cu,F.Paste,B.Paste,F.SilkS,B.SilkS,F.Mask,B.Mask,Edge.Cuts \
    --subtract-soldermask --use-drill-file-origin --no-protel-ext $P.kicad_pcb >/dev/null
$KC pcb export drill -o out/gerber/ --format excellon --drill-origin plot --excellon-separate-th \
    --excellon-units in --excellon-zeros-format decimal --generate-map --map-format pdf $P.kicad_pcb >/dev/null
(cd out/gerber && rm -f ../GERBER-$P.zip && zip -q ../GERBER-$P.zip *.gbr *.drl)
$KC pcb export pos -o out/pos.csv --format csv --units mm --side both --use-drill-file-origin --exclude-dnp $P.kicad_pcb >/dev/null
python3 - <<'PY'
import csv
rows=list(csv.DictReader(open("out/pos.csv")))
with open("out/CPL-ESP32-Relay.csv","w",newline="") as f:
    w=csv.writer(f); w.writerow(["Designator","Mid X","Mid Y","Layer","Rotation"])
    for r in rows: w.writerow([r["Ref"], r["PosX"], r["PosY"], "Top" if r["Side"]=="top" else "Bottom", r["Rot"]])
PY
$KC sch export bom -o out/BOM-$P.csv --fields 'Value,Reference,Footprint,LCSC,${QUANTITY},${DNP}' \
    --labels "Comment,Designator,Footprint,LCSC Part #,Qty,DNP" --group-by "Value,Footprint,LCSC" --exclude-dnp $P.kicad_sch >/dev/null
for f in pcb_all pcb_top pcb_bot; do sips -s format png -Z 2400 out/$f.svg --out out/$f.png >/dev/null 2>&1 || true; done
rm -f ~*.lck
echo "outputs written to out/"; ls out | tr '\n' ' '; echo
