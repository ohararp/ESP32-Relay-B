# ESP32-Relay-B rev B, fab release 1 (2026-11-27, git bb4613a)

## JLCPCB PCB order
Upload: ESP32-Relay-B-revB-gerbers-JLCPCB.zip (13 Gerbers + PTH/NPTH Excellon drills, KiCad 10, RS-274X, drill origin).

| Option | Value |
|---|---|
| Base material / layers | FR-4, 6 layers |
| Dimensions | 146.1 x 86.1 mm |
| PCB thickness | 1.6 mm |
| Stackup | JLC06161H-3313 (default 6-layer) |
| Outer copper weight | 2 oz (inner 0.5 oz) |
| Surface finish | HASL lead-free (or ENIG) |
| Via covering | Tented |
| Min via hole / diameter in design | 0.3 mm / 0.6 mm |
| Min track / space in design | 0.2 mm / 0.2 mm |
| Impedance control | No |
| Remove order number | Specify a location (JLCJLCJLCJLC marker on the bottom silk) |
| Confirm production file | Yes |
| Castellated holes / edge plating | No |

Slot between the LV and mains halves is 1.6 mm wide (routed internal cutout); board edges 2 mm radius.

## Assembly
Hand-assembled. BOM and CPL are JLCPCB-format if PCBA is ever wanted (CPL from the drill origin, DNP parts excluded).
Parts: LCSC-order-5boards.csv (upload to the LCSC BOM tool; columns 1-2 are LCSC part and quantity);
DigiKey-order-5boards.csv is empty, fallbacks listed inside. DNP: snubber (RS1 RS2 CS1 JP1), RTC (U4 B1), J8.

## Checks on this release
ERC 0 errors; DRC 0 errors 0 warnings, 0 unconnected, schematic parity clean (drc-report.json);
DRC also clean at 0.2 mm track/space; zones refilled with the project rules before export;
HV/LV creepage 6.4 mm, mains to H3/H4 mounting holes 3 mm (use nylon screws there).
