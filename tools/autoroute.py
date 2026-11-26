#!/usr/bin/env python3
"""Autoroute the low-voltage side and the metering island with Freerouting (Homebrew OpenJDK + freerouting jar, headless).

Run with KiCad's python:
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 tools/autoroute.py

Two passes, each on a stripped copy of the board so the router only sees the nets it is allowed to touch:
  LV pass     : footprints outside the mains strip + keepout over the strip -> routes all LV signals
  ISLAND pass : mains-strip footprints + keepout over the LV side and the dropper -> routes the island nets
The hand-routed copper (mains buses, dropper, bay) is locked and exported as fixed wiring.
New tracks/vias from each pass are transplanted into the real board, then zones are refilled and DRC runs.
"""
import os, sys, subprocess, json, shutil, re
import pcbnew
from pcbnew import VECTOR2I_MM as MM, FromMM

HERE = os.path.dirname(os.path.abspath(__file__)); PROJ = os.path.dirname(HERE); NAME = "ESP32-Relay-B"
KICAD_CLI = "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli"
JAVA = "/opt/homebrew/opt/openjdk/bin/java"
JAR = f"{HERE}/freerouting/freerouting-2.5.0.jar"
BOARD = f"{PROJ}/{NAME}.kicad_pcb"
SRC = f"{PROJ}/out/pre_autoroute.kicad_pcb"           # unrouted snapshot written by build_pcb.py (so re-runs start clean)
WORK = f"{PROJ}/out/autoroute"; os.makedirs(WORK, exist_ok=True)
PASSES = int(os.environ.get("FR_PASSES", "100"))

YB = 36.0
ISLAND_REFS_PREFIX = ("U7", "U8", "U9", "U10", "ZC1", "R11", "R12", "R18", "R19", "R21", "R24", "C9", "C10", "C11", "C12", "C13",
                      "RSH1", "U12", "CD3", "RZ1", "RZ2", "R13", "R14", "R15", "R16", "R17", "RD1", "RD2", "D3", "D4", "ZD1", "CD2", "CD1",
                      "J3", "J4", "F1", "RV1", "PS1", "K1", "RS1", "RS2", "CS1", "H3", "H4")
ISLAND_NETS = {"/HV_3V3", "/HV_5V", "/IP_F", "/IN_F", "/VP_F", "/CF_HV", "/CF1_HV", "/SEL_HV", "/CF_LED", "/CF1_LED"}   # N_OUT: pour only

def sig_tracks(b):
    out = set()
    for t in b.GetTracks():
        if isinstance(t, pcbnew.PCB_VIA):
            out.add(("V", t.GetPosition().x, t.GetPosition().y, t.GetNetname()))
        else:
            out.add(("T", t.GetLayer(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y, t.GetWidth(), t.GetNetname()))
    return out

def keepout(b, pts, name):
    z = pcbnew.ZONE(b); z.SetIsRuleArea(True); z.SetDoNotAllowTracks(True); z.SetDoNotAllowVias(True); z.SetDoNotAllowZoneFills(False)
    if name.startswith("B.Cu"):
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.B_Cu); z.SetLayerSet(ls)
    elif name.startswith("inner"):     # inner planes: no traces, vias allowed
        ls = pcbnew.LSET(); ls.AddLayer(pcbnew.In1_Cu); ls.AddLayer(pcbnew.In2_Cu); z.SetLayerSet(ls); z.SetDoNotAllowVias(False)
    else:
        z.SetLayerSet(pcbnew.LSET.AllCuMask(2))
    z.SetZoneName(name); ol = z.Outline(); ol.NewOutline()
    for x, y in pts: ol.Append(MM(x, y))
    b.Add(z); return z

def run_pass(tag, keep_fp, keepouts, nets_allowed, mains_nets, src_path=None):
    """Clear the nets of pads the router must not touch, add keepouts, export DSN, route, import SES, return new tracks."""
    src = pcbnew.LoadBoard(src_path or SRC)
    for fp in src.GetFootprints():
        for pad in fp.Pads():
            nn = pad.GetNetname()
            if tag == "lv":
                if nn in LV_EXCLUDE or (not keep_fp(fp.GetReference()) and nn):
                    pad.SetNetCode(0)
            else:                      # island pass: LV pads lose their net; mains pads keep it (their fixed wires must stay valid obstacles)
                if nn and nn not in nets_allowed and nn not in mains_nets:
                    pad.SetNetCode(0)
    for t in src.GetTracks():
        t.SetLocked(True)
    for name, pts in keepouts.items():
        keepout(src, pts, name)
    before = sig_tracks(src)
    # tracks/vias that lie entirely inside a keepout are pointless for the router (the keepout already blocks the area)
    # and each one counts as a "violation" that stalls its rip-up logic: drop them from the routing copy
    def inside_keepout(t):
        pts = [t.GetPosition()] if isinstance(t, pcbnew.PCB_VIA) else [t.GetStart(), t.GetEnd()]
        for name, poly in keepouts.items():
            if name.startswith(("B.Cu", "edge")):
                continue
            xs = [q[0] for q in poly]; ys = [q[1] for q in poly]
            if all(min(xs) - 0.01 <= pt.x / 1e6 <= max(xs) + 0.01 and min(ys) - 0.01 <= pt.y / 1e6 <= max(ys) + 0.01 for pt in pts):
                return True
        return False
    doomed = [t for t in src.GetTracks() if inside_keepout(t)]
    print(f"{tag}: dropping {len(doomed)} fixed tracks inside keepouts from the routing copy")
    for t in doomed:
        src.Remove(t)
    wdir = f"{WORK}/{tag}"; os.makedirs(wdir, exist_ok=True)
    work = f"{wdir}/{NAME}.kicad_pcb"; dsn = f"{WORK}/{tag}.dsn"; ses = f"{WORK}/{tag}.ses"
    for ext in (".kicad_pro", ".kicad_dru"):             # net classes live in the project file: the copy needs it to export class rules
        shutil.copy(f"{PROJ}/{NAME}{ext}", f"{wdir}/{NAME}{ext}")
    pcbnew.SaveBoard(work, src, True)
    b = pcbnew.LoadBoard(work)
    if not pcbnew.ExportSpecctraDSN(b, dsn):
        sys.exit(f"DSN export failed for {tag}")
    txt = open(dsn, encoding="utf-8", errors="replace").read()
    txt = re.sub(r"\(layer (In\d\.Cu)\n(\s+)\(type signal\)", r"(layer \1\n\2(type power)", txt)   # inner layers are planes: no traces there

    # the router lands exactly on its clearance value; KiCad then sees 0.16-0.2 mm after rounding -> ask for 0.06 mm more
    txt = re.sub(r"\(clearance (\d+)", lambda m: f"(clearance {int(m.group(1)) + 60}" if int(m.group(1)) <= 300 else m.group(0), txt)
    # cross-class clearances (KiCad exports only per-class rules): mains/island/divider vs LV 6.4 mm, mains+divider vs island 1.5 mm
    pairs = [(hv, lv, 6400) for hv in ("MAINS", "ISLAND", "DIV") for lv in ("kicad_default", "PWR", "USB")]
    if tag != "island":     # the island cannot be completed with a 1.5 mm halo around the fixed mains tracks; its few 1.5 mm hits are fixed by hand
        pairs += [("MAINS", "ISLAND", 1500), ("DIV", "ISLAND", 1500), ("MAINS", "DIV", 1500)]
    cc = "".join(f"\n    (class_class (classes {a} {b})(rule (clearance {v})))" for a, b, v in pairs if f'(class {a} ' in txt and f'(class {b} ' in txt)
    i = txt.rfind("\n  )", 0, txt.find("(wiring"))      # end of the (network ...) block
    txt = txt[:i] + cc + txt[i:]
    open(dsn, "w", encoding="utf-8").write(txt)
    print(f"{tag}: DSN wires {txt.count('(wire ')}, fixed {txt.count('(type fix)') + txt.count('(type protect)')}, keepouts {txt.count('(keepout')}")
    if os.path.exists(ses): os.remove(ses)
    cmd = [JAVA, "-Djava.awt.headless=true", "-jar", JAR, "-de", dsn, "-do", ses, "-mp", str(PASSES), "-mt", "8"]
    print(tag, "routing:", " ".join(os.path.basename(c) for c in cmd[1:]))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
    log = [ln for ln in (r.stdout + r.stderr).splitlines() if "net not found" not in ln]
    open(f"{WORK}/{tag}.log", "w").write("\n".join(log))
    print("\n".join("   " + ln[:160] for ln in log[-3:]))
    if not os.path.exists(ses):
        sys.exit(f"no session file produced for {tag}")
    b = pcbnew.LoadBoard(work)
    if not pcbnew.ImportSpecctraSES(b, ses):
        sys.exit(f"SES import failed for {tag}")
    after = sig_tracks(b)
    lost = [x for x in before if x not in after]
    if lost:
        print(f"   WARNING {tag}: {len(lost)} locked tracks were changed by the router (kept from the original board)")
    new = [t for t in b.GetTracks() if sig_tracks_one(t) not in before]
    bad = sorted(set(t.GetNetname() for t in new if nets_allowed and t.GetNetname() not in nets_allowed))
    if bad:
        print(f"   note {tag}: discarding new tracks on nets outside the pass's list: {bad[:12]}")
        new = [t for t in new if t.GetNetname() in nets_allowed]
    return b, new

def sig_tracks_one(t):
    if isinstance(t, pcbnew.PCB_VIA):
        return ("V", t.GetPosition().x, t.GetPosition().y, t.GetNetname())
    return ("T", t.GetLayer(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y, t.GetWidth(), t.GetNetname())

def transplant(dst, new_tracks):
    n = 0
    for t in new_tracks:
        if not isinstance(t, pcbnew.PCB_VIA) and t.GetWidth() < FromMM(0.15):
            t.SetWidth(FromMM(0.2))
        net = dst.FindNet(t.GetNetname())
        if net is None:
            continue
        if isinstance(t, pcbnew.PCB_VIA):
            v = pcbnew.PCB_VIA(dst); v.SetPosition(t.GetPosition()); v.SetWidth(t.GetWidth()); v.SetDrill(t.GetDrillValue())
            v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); v.SetNet(net); dst.Add(v)   # through vias
        else:
            s = pcbnew.PCB_TRACK(dst); s.SetStart(t.GetStart()); s.SetEnd(t.GetEnd()); s.SetWidth(t.GetWidth()); s.SetLayer(t.GetLayer()); s.SetNet(net); dst.Add(s)
        n += 1
    return n

MAINS_NETS = {"/L_IN", "/L_FUSED", "/L_SW", "/E", "/N_IN", "/N_OUT", "/SNUB", "/SNUB1", "/DRP1", "/DRP2", "/HV_5V", "/ZC_AC1", "/ZC_AC2",
              "/VDIV1", "/VDIV2", "/VDIV3", "/VDIV4", "/HV_3V3", "/IP_F", "/IN_F", "/VP_F", "/CF_HV", "/CF1_HV", "/SEL_HV", "/CF_LED", "/CF1_LED"}
LV_EXCLUDE = MAINS_NETS | {"GND", "+3V3"}      # power nets are pre-stitched to the inner planes
W = 146.0; H = 86.0
LV_KEEP = {"mains_strip": [(0, YB - 1.5), (W, YB - 1.5), (W, H), (0, H)]}
# the PSU DC-pin bay and the relay coil pads are LV islands inside the strip: carve them out of the keepout
LV_KEEP = {"strip_left": [(0, 33.0), (65.5, 33.0), (65.5, H), (0, H)],
           "strip_mid": [(73.5, 33.0), (W, 33.0), (W, H), (73.5, H)],
           "bay_bottom": [(65.5, 57.0), (73.5, 57.0), (73.5, H), (65.5, H)],
           "edge_top": [(0, -1), (W, -1), (W, 0.6), (0, 0.6)], "edge_left": [(-1, 0), (0.6, 0), (0.6, H), (-1, H)], "edge_right": [(W - 0.6, 0), (W + 1, 0), (W + 1, H), (W - 0.6, H)]}
ISL_KEEP = {"lv_side": [(0, 0), (W, 0), (W, YB + 1.5), (0, YB + 1.5)],
            "left_strip": [(0, YB + 1.5), (84.0, YB + 1.5), (84.0, H), (0, H)],
            "below_island": [(84.0, 80.5), (W, 80.5), (W, H), (84.0, H)],
            "B.Cu_top": [(0, 0), (W, 0), (W, 39.5), (0, 39.5)], "B.Cu_left": [(0, 39.5), (103.5, 39.5), (103.5, 48.0), (0, 48.0)],
            "B.Cu_right": [(128.0, 39.5), (W, 39.5), (W, 48.0), (128.0, 48.0)], "B.Cu_bottom": [(0, 48.0), (W, 48.0), (W, H), (0, H)],
            }

lv_ok = lambda ref: not ref.startswith(ISLAND_REFS_PREFIX) or ref in ("K1", "PS1", "U8", "U9", "U10", "ZC1")   # bridging parts stay (their LV pads)
isl_ok = lambda ref: ref.startswith(ISLAND_REFS_PREFIX)

def drc_unconnected(path):
    r = subprocess.run([KICAD_CLI, "pcb", "drc", "--severity-all", "--refill-zones", "--format", "json", "-o", f"{WORK}/try.json", path],
                       capture_output=True, text=True)
    return len(json.load(open(f"{WORK}/try.json"))["unconnected_items"])

HAND_NETS = {"GND", "+3V3", "/N_OUT", "/N_IN", "/VP_F", "/IN_F"}       # hand-placed vias (planes / island): never pruned

def _drc_json(path):
    subprocess.run([KICAD_CLI, "pcb", "drc", "--severity-all", "--refill-zones", "--format", "json", "-o", f"{WORK}/try.json", path], capture_output=True, text=True)
    return json.load(open(f"{WORK}/try.json"))

def class_widths():
    """net name -> net-class track width (mm), from the project file's classes and patterns"""
    import fnmatch
    pro = json.load(open(f"{HERE}/../{os.path.basename(BOARD)[:-10]}.kicad_pro"))
    ns = pro["net_settings"]; cw = {c["name"]: c.get("track_width", 0.2) for c in ns["classes"]}
    pats = [(p_["pattern"], p_["netclass"]) for p_ in ns.get("netclass_patterns", [])]
    def width(net):
        for pat, cls in pats:
            if fnmatch.fnmatchcase(net, pat):
                return cw.get(cls, 0.2)
        return cw.get("Default", 0.2)
    return width

def _key(t): return (t.GetLayer(), t.GetStart().x, t.GetStart().y, t.GetEnd().x, t.GetEnd().y)

def tidy(b, path):
    """Router tracks: one width per net (the net class width, Freerouting necks traces down near pads) and 45-degree geometry only.
    Changes that KiCad's DRC rejects are reverted individually."""
    base = f"{WORK}/src_base.kicad_pcb" if os.path.exists(f"{WORK}/src_base.kicad_pcb") else SRC
    hand = {_key(t) for t in pcbnew.LoadBoard(base).Tracks() if t.GetClass() == "PCB_TRACK"}
    width = class_widths(); changed = {}
    for t in b.Tracks():
        if t.GetClass() != "PCB_TRACK" or _key(t) in hand:
            continue
        w = pcbnew.FromMM(width(t.GetNetname()))
        if t.GetWidth() != w:
            changed[t.m_Uuid.AsString()] = (t, t.GetWidth()); t.SetWidth(w)
    pcbnew.SaveBoard(path, b, True); d = _drc_json(path); n_rev = 0
    for v in d["violations"]:
        if v["severity"] == "error":
            for i in v["items"]:
                if i["uuid"] in changed:
                    t, w0 = changed.pop(i["uuid"]); t.SetWidth(w0); n_rev += 1
    # off-angle segments -> 45-degree dog-legs: try "diagonal first", then "straight first", else keep
    import math
    def offgrid(t):
        dx, dy = t.GetEnd().x - t.GetStart().x, t.GetEnd().y - t.GetStart().y
        if dx == 0 and dy == 0: return False
        a = math.degrees(math.atan2(dy, dx)) % 45
        return min(a, 45 - a) > 0.5
    todo = [t for t in b.Tracks() if t.GetClass() == "PCB_TRACK" and _key(t) not in hand and offgrid(t)]
    fixed = 0
    for variant in (0, 1):
        trial = {}
        for t in todo:
            s_, e_ = pcbnew.VECTOR2I(t.GetStart().x, t.GetStart().y), pcbnew.VECTOR2I(t.GetEnd().x, t.GetEnd().y)
            dx, dy = e_.x - s_.x, e_.y - s_.y; dd = min(abs(dx), abs(dy)); sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
            m = pcbnew.VECTOR2I(s_.x + sx * dd, s_.y + sy * dd) if variant == 0 else pcbnew.VECTOR2I(e_.x - sx * dd, e_.y - sy * dd)
            t2 = pcbnew.PCB_TRACK(b); t2.SetStart(m); t2.SetEnd(e_); t2.SetWidth(t.GetWidth()); t2.SetLayer(t.GetLayer()); t2.SetNet(t.GetNet()); b.Add(t2)
            trial[t.m_Uuid.AsString()] = (t, e_, t2); trial[t2.m_Uuid.AsString()] = (t, e_, t2); t.SetEnd(m)
        if not trial:
            break
        pcbnew.SaveBoard(path, b, True); d = _drc_json(path); bad = set()
        for v in d["violations"]:
            if v["severity"] == "error":
                for i in v["items"]:
                    if i["uuid"] in trial: bad.add(id(trial[i["uuid"]][0]))
        keep = []
        for t in todo:
            _, e_, t2 = trial[t.m_Uuid.AsString()]
            if id(t) in bad:
                t.SetEnd(e_); b.Remove(t2); keep.append(t)
            else:
                fixed += 1
        todo = keep
    pcbnew.SaveBoard(path, b, True)
    return f"widths set to class: {len(changed)} (reverted {n_rev}); off-angle segments re-bent: {fixed}, left: {len(todo)}"

def fix_via_zone(b, path):
    """Nudge router vias that KiCad's DRC reports against a plane (clearance / hole clearance), keeping the attached track ends."""
    moved = 0
    for _ in range(4):
        d = _drc_json(path); n_err = sum(v["severity"] == "error" for v in d["violations"]); bad = []
        for v in d["violations"]:
            if v["severity"] == "error" and v["type"] in ("clearance", "hole_clearance"):
                ds = [i["description"] for i in v["items"]]
                if any(x.startswith("Via") for x in ds) and any(x.startswith("Zone") for x in ds):
                    vi = [i for i in v["items"] if i["description"].startswith("Via")][0]; bad.append((vi["pos"]["x"], vi["pos"]["y"]))
        if not bad:
            break
        x, y = bad[0]; pos = pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
        via = next((t for t in b.Tracks() if t.GetClass() == "PCB_VIA" and (t.GetPosition() - pos).EuclideanNorm() < pcbnew.FromMM(0.01)), None)
        if via is None:
            break
        pos = pcbnew.VECTOR2I(via.GetPosition().x, via.GetPosition().y)        # exact position (the DRC report rounds)
        ends = [(t, t.GetStart() == pos, t.GetEnd() == pos) for t in b.Tracks() if t.GetClass() == "PCB_TRACK" and (t.GetStart() == pos or t.GetEnd() == pos)]
        dirs = []
        for t, s_, e_ in ends:                  # unit directions of the attached segments, so the via slides along one of them
            o = t.GetEnd() if s_ else t.GetStart(); vx, vy = (o.x - pos.x) / 1e6, (o.y - pos.y) / 1e6; L = (vx * vx + vy * vy) ** 0.5 or 1.0
            dirs.append((round(vx / L, 3), round(vy / L, 3)))
        lens = []
        for t, s_, e_ in ends:
            o = t.GetEnd() if s_ else t.GetStart(); lens.append(((o.x - pos.x) ** 2 + (o.y - pos.y) ** 2) ** 0.5 / 1e6)
        offs = [(k * ux, k * uy) for (ux, uy), L in zip(dirs, lens) for k in (0.3, 0.6, 1.0, 1.5, 2.0) if k < L - 0.3]
        offs += [(-k * ux, -k * uy) for ux, uy in dirs for k in (0.3, 0.6, 1.0)]       # or slide the other way (segment gets longer)
        offs = offs or [(0.3, 0), (-0.3, 0), (0, 0.3), (0, -0.3)]
        done = False
        for dx, dy in offs:
            np_ = pcbnew.VECTOR2I(pcbnew.FromMM(x + dx), pcbnew.FromMM(y + dy)); via.SetPosition(np_)
            for t, s_, e_ in ends:
                if s_: t.SetStart(np_)
                if e_: t.SetEnd(np_)
            pcbnew.SaveBoard(path, b, True); d2 = _drc_json(path)
            if sum(v["severity"] == "error" for v in d2["violations"]) < n_err and len(d2["unconnected_items"]) <= len(d["unconnected_items"]):
                moved += 1; done = True; break
        if not done:
            via.SetPosition(pos)
            for t, s_, e_ in ends:
                if s_: t.SetStart(pos)
                if e_: t.SetEnd(pos)
            pcbnew.SaveBoard(path, b, True); break
    return moved
def prune_dangling_vias(b):
    """Freerouting leaves a few vias that connect on one layer only: drop them (geometric test, outer layers only)."""
    pads = [(p.GetBoundingBox(), set(p.GetLayerSet().CuStack()), p.GetNetname()) for fp in b.GetFootprints() for p in fp.Pads()]
    removed = 0
    for _ in range(1):               # single pass: BOARD.Remove() breaks the Tracks() iterator in this binding
        tracks = [t for t in b.Tracks() if not isinstance(t, pcbnew.PCB_VIA)]
        vias = [t for t in b.Tracks() if isinstance(t, pcbnew.PCB_VIA) and t.GetNetname() not in HAND_NETS]
        doomed = []
        for v in vias:
            c = v.GetPosition(); r = v.GetWidth() / 2 + 1000
            layers = set()
            for t in tracks:
                if t.GetNetname() != v.GetNetname():
                    continue
                for e in (t.GetStart(), t.GetEnd()):
                    if (e.x - c.x) ** 2 + (e.y - c.y) ** 2 <= r * r:
                        layers.add(t.GetLayer()); break
            for bb, ls, nn in pads:
                if nn == v.GetNetname() and bb.Contains(c):
                    layers.update(ls)
            if len(layers) <= 1:
                doomed.append(v)
        if not doomed:
            break
        for v in doomed:
            b.Remove(v)
        removed += len(doomed)
    return removed


def close_gaps(b, drc_path):
    """A routed track that stops just short of its pad (SES import rounding): add the missing segment."""
    d = json.load(open(drc_path)); added = 0
    tracks = [t for t in b.Tracks() if not isinstance(t, pcbnew.PCB_VIA)]
    for u in d["unconnected_items"]:
        items = u["items"]
        tr = [i for i in items if i["description"].startswith("Track")]; pd = [i for i in items if "Pad" in i["description"]]
        if len(tr) != 1 or len(pd) != 1:
            continue
        px, py = pd[0]["pos"]["x"], pd[0]["pos"]["y"]
        net = tr[0]["description"].split("[")[1].split("]")[0]
        cand = []
        for t in tracks:
            if t.GetNetname() != net:
                continue
            for e in (t.GetStart(), t.GetEnd()):
                dd = ((e.x / 1e6 - px) ** 2 + (e.y / 1e6 - py) ** 2) ** 0.5
                if dd < 2.5:
                    cand.append((dd, e, t))
        if not cand:
            continue
        dd, e, t = min(cand, key=lambda c: c[0])
        seg = pcbnew.PCB_TRACK(b); seg.SetStart(e); seg.SetEnd(pcbnew.VECTOR2I(int(px * 1e6), int(py * 1e6)))
        seg.SetWidth(t.GetWidth()); seg.SetLayer(t.GetLayer()); seg.SetNet(t.GetNet()); b.Add(seg); added += 1
    return added

# ----------------------------------------------------------------------------- workers (one job per process: the python binding
# segfaults / breaks its iterators after Add/Remove + refill in one process)
if "--post" in sys.argv:
    step, src_p, dst_p = sys.argv[sys.argv.index("--post") + 1: sys.argv.index("--post") + 4]
    b = pcbnew.LoadBoard(src_p)
    if step == "gaps":
        drc_unconnected(src_p); print("POST closed gaps:", close_gaps(b, f"{WORK}/try.json"))
    elif step == "prune":
        print("POST pruned dangling vias:", prune_dangling_vias(b))
    elif step == "viafix":
        pcbnew.SaveBoard(dst_p, b, True); print("POST vias nudged off planes:", fix_via_zone(b, dst_p))
    elif step == "tidy":
        print("POST tidy:", tidy(b, dst_p))
    elif os.path.exists(f"{WORK}/src_base.kicad_pcb"):   # final: fresh build (SRC) + the router's own tracks/vias from the attempt
        hand = set()                                     # everything the attempt started from (snapshot of SRC at routing time)
        for t in pcbnew.LoadBoard(f"{WORK}/src_base.kicad_pcb").GetTracks():
            hand.add(("V", t.GetPosition().x, t.GetPosition().y) if isinstance(t, pcbnew.PCB_VIA) else _key(t))
        fresh = pcbnew.LoadBoard(SRC); n = 0
        for t in b.GetTracks():
            k = ("V", t.GetPosition().x, t.GetPosition().y) if isinstance(t, pcbnew.PCB_VIA) else _key(t)
            if k in hand:
                continue
            net = fresh.FindNet(t.GetNetname())
            if net is None:
                continue
            if isinstance(t, pcbnew.PCB_VIA):
                v = pcbnew.PCB_VIA(fresh); v.SetPosition(t.GetPosition()); v.SetWidth(t.GetWidth()); v.SetDrill(t.GetDrillValue())
                v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); v.SetNet(net); fresh.Add(v)
            else:
                s_ = pcbnew.PCB_TRACK(fresh); s_.SetStart(t.GetStart()); s_.SetEnd(t.GetEnd()); s_.SetWidth(t.GetWidth()); s_.SetLayer(t.GetLayer()); s_.SetNet(net); fresh.Add(s_)
            n += 1
        b = fresh
        pcbnew.ZONE_FILLER(b).Fill(b.Zones()); print("POST router items transplanted onto the fresh build:", n)
    else:                                      # final (no snapshot): reference labels come from the fresh build (reused attempts carry stale ones)
        src_b = pcbnew.LoadBoard(SRC); nlab = 0
        for fp in b.GetFootprints():
            sfp = src_b.FindFootprintByReference(fp.GetReference())
            if sfp is None:
                continue
            for r, sr in ((fp.Reference(), sfp.Reference()), (fp.Value(), sfp.Value())):
                r.SetPosition(sr.GetPosition()); r.SetTextSize(sr.GetTextSize()); r.SetTextThickness(sr.GetTextThickness())
                r.SetTextAngle(sr.GetTextAngle()); r.SetLayer(sr.GetLayer()); r.SetKeepUpright(sr.IsKeepUpright()); r.SetVisible(sr.IsVisible()); nlab += 1
        pcbnew.ZONE_FILLER(b).Fill(b.Zones()); print("POST zones refilled; labels synced:", nlab)
    pcbnew.SaveBoard(dst_p, b, True); sys.exit(0)

if "--one" in sys.argv:                       # one routing attempt -> <out path>, prints the unconnected count
    out_path = sys.argv[sys.argv.index("--one") + 1]
    import shutil; shutil.copy(SRC, f"{WORK}/src_base.kicad_pcb")      # what this attempt starts from (the final step rebuilds on a fresh SRC)
    base = os.environ.get("FR_BASE") or SRC          # FR_RIPUP: a previous attempt minus the ripped-up nets, everything else fixed
    final = pcbnew.LoadBoard(base)
    b_lv, new_lv = run_pass("lv", lv_ok, LV_KEEP, set(), set(), src_path=base)
    print("LV pass: new tracks/vias", len(new_lv), "->", transplant(final, new_lv), flush=True)
    pcbnew.ZONE_FILLER(final).Fill(final.Zones()); pcbnew.SaveBoard(out_path, final, True)
    print("UNCONNECTED", drc_unconnected(out_path), flush=True); sys.exit(0)     # flush: the binding may crash at interpreter exit

# ----------------------------------------------------------------------------- orchestrator
best = None
ripup = [n for n in os.environ.get("FR_RIPUP", "").split(",") if n]
if ripup and os.environ.get("FR_REUSE"):
    # partial re-route: take the routed board, drop the router's tracks/vias of the listed nets (only those inside FR_RIPUP_BOX
    # when given; hand-routed copper from the fresh SRC stays), lock everything else and let Freerouting redo just those nets
    box = [float(v) for v in os.environ["FR_RIPUP_BOX"].split(",")] if os.environ.get("FR_RIPUP_BOX") else None   # x0,y0,x1,y1 (mm)
    routed = f"{WORK}/best_tidy.kicad_pcb"                   # the post-processed routing the committed board was built from
    if not os.path.exists(routed): routed = BOARD            # (build_pcb.py has just overwritten BOARD with the unrouted build, so
    src_t = pcbnew.LoadBoard(routed)                         #  BOARD only works when autoroute runs before a rebuild)
    _hk = lambda t: ("V", t.GetPosition().x, t.GetPosition().y) if isinstance(t, pcbnew.PCB_VIA) else _key(t)
    hand = set(_hk(t) for t in pcbnew.LoadBoard(SRC).GetTracks())
    old_src = f"{WORK}/src_base.kicad_pcb"                   # the SRC of the previous run: hand copper it had that the fresh build no longer
    old_hand = set(_hk(t) for t in pcbnew.LoadBoard(old_src).GetTracks()) if os.path.exists(old_src) else set()   # has (moved parts) is stale
    # start from a fresh build (new hand copper), then copy over every router item of the other nets from the best attempt
    base_b = pcbnew.LoadBoard(SRC); kept = dropped = stale = 0
    for t in src_t.GetTracks():
        k = _hk(t)
        if k in hand:
            continue
        if t.GetNetname() in LV_EXCLUDE or k in old_hand:    # never routed by Freerouting (plane stitching, mains): SRC is authoritative
            stale += 1; continue
        if t.GetNetname() in ripup and (box is None or all(box[0] <= q.x / 1e6 <= box[2] and box[1] <= q.y / 1e6 <= box[3]
                                                            for q in ([t.GetPosition()] if isinstance(t, pcbnew.PCB_VIA) else [t.GetStart(), t.GetEnd()]))):
            dropped += 1; continue
        net = base_b.FindNet(t.GetNetname())
        if net is None:
            continue
        if isinstance(t, pcbnew.PCB_VIA):
            v = pcbnew.PCB_VIA(base_b); v.SetPosition(t.GetPosition()); v.SetWidth(t.GetWidth()); v.SetDrill(t.GetDrillValue())
            v.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu); v.SetNet(net); base_b.Add(v)
        else:
            s_ = pcbnew.PCB_TRACK(base_b); s_.SetStart(t.GetStart()); s_.SetEnd(t.GetEnd()); s_.SetWidth(t.GetWidth()); s_.SetLayer(t.GetLayer()); s_.SetNet(net); base_b.Add(s_)
        kept += 1
    ripup_base = f"{WORK}/ripup_base.kicad_pcb"; pcbnew.SaveBoard(ripup_base, base_b, True)
    print(f"ripup {ripup}: dropped {dropped} router items, {stale} stale hand items, kept {kept} from the routed board -> {os.path.basename(ripup_base)}", flush=True)
    for a in range(1, 4):                                    # the old attempts are stale now
        if os.path.exists(f"{WORK}/attempt{a}.kicad_pcb"): os.remove(f"{WORK}/attempt{a}.kicad_pcb")
    if box:        # box mode: the dropped segments are replaced by hand-routed copper in SRC, nothing to route -> straight to post-processing
        shutil.copy(ripup_base, f"{WORK}/attempt1.kicad_pcb"); shutil.copy(SRC, f"{WORK}/src_base.kicad_pcb")
    else:
        os.environ["FR_BASE"] = ripup_base; os.environ.pop("FR_REUSE", None)
for attempt in range(1, 4):
    tmp = f"{WORK}/attempt{attempt}.kicad_pcb"
    if os.environ.get("FR_REUSE") and os.path.exists(tmp):          # re-use earlier attempts (post-processing only)
        n = drc_unconnected(tmp); print(f"attempt {attempt} (reused): {n} unconnected", flush=True)
    else:
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--one", tmp], capture_output=True, text=True)
        lines = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith(("LV pass", "UNCONNECTED", "Traceback", "   WARNING lv", "   note"))]
        print(f"attempt {attempt}:", " | ".join(lines)[:300], flush=True)
        m = [ln for ln in lines if ln.startswith("UNCONNECTED")]
        n = int(m[0].split()[1]) if m else (drc_unconnected(tmp) if os.path.exists(tmp) else 999)   # child may die at exit
    if best is None or n < best[0]:
        best = (n, tmp)
    if n == 0:
        break
print("best attempt:", best, flush=True)
steps = [("gaps", best[1], f"{WORK}/best_gaps.kicad_pcb"), ("prune", f"{WORK}/best_gaps.kicad_pcb", f"{WORK}/best_pruned.kicad_pcb"),
         ("viafix", f"{WORK}/best_pruned.kicad_pcb", f"{WORK}/best_viafix.kicad_pcb"), ("tidy", f"{WORK}/best_viafix.kicad_pcb", f"{WORK}/best_tidy.kicad_pcb"),
         ("final", f"{WORK}/best_tidy.kicad_pcb", BOARD)]
for step, src_p, dst_p in steps:
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--post", step, src_p, dst_p], capture_output=True, text=True)
    print(step + ":", " | ".join(ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith(("POST", "Traceback", "Error"))), flush=True)
r = subprocess.run([KICAD_CLI, "pcb", "drc", "--schematic-parity", "--severity-all", "--refill-zones", "--format", "json",
                    "-o", f"{PROJ}/out/drc.json", BOARD], capture_output=True, text=True)
print("drc:", (r.stdout + r.stderr).strip()[-120:])
for f in os.listdir(PROJ):
    if f.endswith(".lck"): os.remove(f"{PROJ}/{f}")
