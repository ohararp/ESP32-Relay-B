#!/usr/bin/env python3
"""Build the ESP32-Relay-B social video (1080 x 1920, 30 fps).

    python3 scripts/build.py            # overlays, narration, segments, final video
    python3 scripts/build.py --voice "Samantha"

Inputs: frames/spin and frames/orbit (scripts/render_spin.sh, render_orbit.sh), frames/asm2
(scripts/rhino_assembly.py), overlay/board_top.png and board_top_hi.png (scripts/render_top.sh),
overlay/board_copper.json (scripts/dump_copper.py) and ../docs/web-phone.png.
Optional: audio/music.mp3|.m4a|.wav (your licensed track). Without it a quiet
synthesised pad is used as a placeholder.
Optional: audio/narration/<segment>.wav|.m4a|.aiff replaces the generated voice line.
"""
import json, os, subprocess, sys, html

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.path.dirname(ROOT)   # the repository root: this folder is <repo>/videos
GEOM = os.path.join(ROOT, "overlay", "board_copper.json")   # written by scripts/dump_copper.py
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
FPS = 30
VOICE = sys.argv[sys.argv.index("--voice") + 1] if "--voice" in sys.argv else "Reed (English (US))"
os.chdir(ROOT)
for d in ("overlay/gen", "audio/gen", "out/seg"):
    os.makedirs(d, exist_ok=True)


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if r.returncode != 0:
        sys.exit("FAILED: %s\n%s" % (" ".join(map(str, cmd))[:400], r.stderr[-3000:]))
    return r


def duration(path):
    return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path]).stdout)


# --------------------------------------------------------------------------- pages
def page(name, body, bg=False):
    """Write overlay/gen/<name>.html and screenshot it to a 1080 x 1920 PNG (transparent unless bg)."""
    style = ('background:radial-gradient(ellipse 980px 700px at 50% 50%, #3a3216 0%, #1b1a17 52%, #0d0d0d 100%);'
             'border-top:10px solid #f5c518') if bg else ''
    src = ('<!DOCTYPE html><meta charset="utf-8"><link rel="stylesheet" href="../theme.css">'
           '<body style="%s">%s</body>' % (style, body))
    h = os.path.join(ROOT, "overlay/gen", name + ".html")
    p = os.path.join(ROOT, "overlay/gen", name + ".png")
    open(h, "w").write(src)
    run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
         "--window-size=1080,1920", "--default-background-color=00000000", "--screenshot=" + p, "file://" + h])
    return p


def header(kicker):
    return ('<div class="top"><div class="brand"><img src="../icon.svg">ESP32-Relay-B</div>'
            '<div class="kicker">%s</div></div>' % html.escape(kicker))


def cap(text, small=""):
    s = '<small>%s</small>' % small if small else ''
    return '<div class="cap">%s%s</div>' % (text, s)


# Board top view inside the page: the image is 1418 x 863 px with the board at
# x 4.67 %..95.33 %, y 8.58 %..96.3 % (146 x 86 mm); the slot is at y 35.2..36.8 mm.
BX, BW, BY, BH = 4.67, 90.67, 8.58, 87.72
def by(mm): return BY + BH * mm / 86.0
def bx(mm): return BX + BW * mm / 146.0

def board(extra=""):
    return ('<div class="board"><img src="../board_top.png">%s</div>' % extra)

LV = ('<div class="zone lv" style="left:%.2f%%;width:%.2f%%;top:%.2f%%;height:%.2f%%"><span>LOW VOLTAGE<b>3.3 V · 5 V · USB</b></span></div>'
      % (bx(0), BW, by(0), by(35.2) - by(0)))
HV = ('<div class="zone hv" style="left:%.2f%%;width:%.2f%%;top:%.2f%%;height:%.2f%%"><span>MAINS<b>120 VAC · 20 A</b></span></div>'
      % (bx(0), BW, by(36.8), by(86) - by(36.8)))
SLOT = ('<div class="slot" style="left:%.2f%%;width:%.2f%%;top:%.2f%%"></div>' % (bx(0), BW, by(36.0)))


def planes_svg():
    g = json.load(open(GEOM))
    K = 6.2
    col = {"/L_IN": "#f5c518", "/L_SW": "#ff8a1f", "/N_IN": "#4aa3ff", "/N_OUT": "#2f6fd6"}
    e = g["edge"][0]
    def path(o, holes=()):
        return "".join("M" + " L".join("%.1f,%.1f" % (x * K, y * K) for x, y in r) + " Z " for r in [o, *holes])
    out = []
    for lay, title in (("In3.Cu", "Inner layer 3 · LINE plane"), ("In4.Cu", "Inner layer 4 · NEUTRAL plane")):
        s = ['<div class="plane"><h3>%s</h3><svg width="%d" height="%d" viewBox="0 0 %d %d">' % (title, 146 * K, 86 * K, 146 * K, 86 * K)]
        s.append('<path d="%s" fill="#232323" stroke="#6a6a6a" stroke-width="1.5" fill-rule="evenodd"/>' % path(e["outline"], e["holes"]))
        for z in g["zones"]:
            if z["layer"] == lay and z["net"] in col:
                s.append('<path d="%s" fill="%s" fill-opacity="0.85" fill-rule="evenodd"/>' % (path(z["outline"], z["holes"]), col[z["net"]]))
        s.append('</svg></div>')
        out.append("".join(s))
    return '<div class="planes">%s</div>' % "".join(out)


# Board tour: (segment, title, subtitle, region on the board in mm (x0, y0, x1, y1), three facts)
TOUR = [
    ("t1", "ESP32-S3-WROOM-1 module", "Wi-Fi + Bluetooth LE · 16 MB flash · 8 MB PSRAM", (37, -5.5, 73, 21),
     ["Dual-core, 240 MHz", "Native USB-C: power, flashing, console", "Antenna overhangs the board edge"]),
    ("t2", "microSD logging", "one CSV file per day · pull the card any time", (99, -1.5, 121, 17.5),
     ["Push-push socket at the case wall", "Power, volts, amps and energy", "Charts reload from the card after a restart"]),
    ("t3", "Real-time clock", "DS3231 + coin cell · optional, footprint on every board", (102, 5.5, 144, 27.5),
     ["Keeps time through a power cut", "Without it: time from the network or a browser", "Weekly schedules run on local time"]),
    ("t4", "30 A relay on a 20 A circuit", "resistive and inductive loads", (72, 18.5, 106, 56.5),
     ["Heaters and lamps; motors to 1 HP at 125 VAC", "Switched at the mains zero crossing", "Optional RC snubber for motor loads"]),
    ("t5", "Real-time power monitoring", "1 mΩ current-sense shunt + BL0937B metering IC", (101, 43.5, 135, 74.5),
     ["Volts, amps, watts, power factor, kWh", "Opto-isolated from the low-voltage side", "Overload cutoff in firmware"]),
]
IMG_W_MM, IMG_H_MM = 146 / (BW / 100), 86 / (BH / 100)     # the top-view image, edge to edge, in board millimetres
IMG_X0, IMG_Y0 = IMG_W_MM * BX / 100, IMG_H_MM * BY / 100  # board origin inside the image

def tour_page(region, facts):
    x0, y0, x1, y1 = region
    ZW, ZH = 952, 540
    sc = min(ZW / (x1 - x0), ZH / (y1 - y0))               # px per mm in the zoomed panel
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    zoom = ('<div class="zoom"><img src="../board_top_hi.png" style="width:%.1fpx;left:%.1fpx;top:%.1fpx"></div>'
            % (IMG_W_MM * sc, ZW / 2 - (cx + IMG_X0) * sc, ZH / 2 - (cy + IMG_Y0) * sc))
    spot = ('<div class="spot" style="left:%.2f%%;top:%.2f%%;width:%.2f%%;height:%.2f%%"></div>'
            % (bx(x0), by(y0), bx(x1) - bx(x0), by(y1) - by(y0)))
    loc = '<div class="loc"><img src="../board_top.png">%s</div>' % spot
    lst = '<ul class="facts">%s</ul>' % "".join("<li>%s</li>" % html.escape(f) for f in facts)
    return zoom + loc + lst


def make_pages():
    P = {}
    for i, (k, title, sub, region, facts) in enumerate(TOUR):
        P[k] = page(k, header("Board tour · %d of %d" % (i + 1, len(TOUR))) + tour_page(region, facts) + cap(html.escape(title), html.escape(sub)))
    P["bg"] = page("bg", "", bg=True)
    P["hook"] = page("hook", '<div class="top"><div class="brand"><img src="../icon.svg">ESP32-Relay-B</div>'
                     '<div class="kicker">Design preview</div><div class="hook"><em>20 A</em> metered<br>smart outlet</div></div>'
                     + cap("146 × 86 mm, six layers, open hardware", "ESP32-S3 · isolated mains relay · power metering"))
    for k, kicker in (("h_board", "The board"), ("h_asm", "Assembly"), ("h_iso", "Low voltage / mains isolation"), ("h_web", "Built-in web page")):
        P[k] = page(k, header(kicker))
    P["c_b1"] = page("c_b1", cap("ESP32-S3 with Wi-Fi", "USB-C · microSD · three buttons on the case wall"))
    P["c_b2"] = page("c_b2", cap("30 A relay, switched at the zero crossing", "isolated 5 V supply on board"))
    P["c_b3"] = page("c_b3", cap("Power metering on every load", "volts · amps · watts · kWh"))
    P["c_a1"] = page("c_a1", cap("The board drops onto four standoffs", "printed base, brass heat-set inserts"))
    P["c_ac"] = page("c_ac", cap("Cords in, clamp bars on", "3-prong plug in · 3-prong socket out · printed strain relief"))
    P["c_a2"] = page("c_a2", cap("A 1.3-inch display mounts under the lid"))
    P["c_a3"] = page("c_a3", cap("Schematic, board and case are generated by script", "two-colour print · black and yellow"))
    P["i0"] = page("i0", board())
    P["i1"] = page("i1", board(LV))
    P["i2"] = page("i2", board(LV + HV))
    P["i3"] = page("i3", board(LV + HV + SLOT))
    P["i4"] = page("i4", planes_svg())
    P["c_i1"] = page("c_i1", cap("Low voltage above the slot", "MCU, USB, buttons, display"))
    P["c_i2"] = page("c_i2", cap("Mains stays below it", "relay, supply, metering"))
    P["c_i3"] = page("c_i3", cap("Routed slot, ≥ 6.4 mm clearance", "4.2 kVAC isolated supply · opto-coupled metering"))
    P["c_i4"] = page("c_i4", cap("Line and neutral each get a full copper plane", "in parallel with 2 oz pours on the bottom"))
    P["phone"] = page("phone", '<div class="phone"></div>')
    P["c_w1"] = page("c_w1", cap("Control, live readings, charts, schedules", "served by the outlet · no cloud"))
    P["end"] = page("end", '<div class="end"><img src="../icon.svg"><h1>ESP32-Relay-B</h1>'
                    '<p class="tag">Open hardware · <em>CERN-OHL-P</em><br>Firmware · <em>MIT</em></p>'
                    '<p class="soon">Coming soon</p><p class="url">github.com/ohararp/ESP32-Relay-B</p>'
                    '<p class="note">Mains voltage. Not lab evaluated.<br>Build at your own risk.</p>'
                    '<p class="copy">© 2026 OHARARP LLC</p></div>')
    return P


# --------------------------------------------------------------------------- narration
# (segment, shot length in seconds, pause before the voice starts, text for the generated voice)
LINES = [
    ("s1", 3.0, 0.10, "A twenty amp smart outlet, with power metering."),
    ("s2", 7.0, 0.50, "An E S P thirty two switches a thirty amp relay, and meters every load."),
    ("t1", 4.5, 0.30, "At its heart: an E S P thirty two S three, with Wi-Fi and native U S B C."),
    ("t2", 3.2, 0.30, "A micro S D card logs every reading."),
    ("t3", 4.0, 0.30, "An optional real time clock keeps time through a power cut."),
    ("t4", 7.0, 0.30, "A thirty amp relay, on a twenty amp circuit, switches resistive loads like heaters, and inductive loads like motors."),
    ("t5", 6.5, 0.30, "Power is monitored in real time. A shunt senses the current, and a metering chip reports volts, amps and watts."),
    ("s3", 11.0, 0.30, "The board drops into a printed case. Cords clamp in at both ends, and a display sits under the lid. All of it is generated by script."),
    ("s4", 9.5, 0.30, "Low voltage sits above a routed slot. Mains stays below, six point four millimetres away. Line and neutral each get a full copper plane."),
    ("s5", 4.5, 0.30, "A built in web page gives control, charts and schedules."),
    ("s6", 4.5, 0.20, "Open hardware. Coming soon!"),
]
TAIL = 0.30   # silence kept after a line before the next shot

def make_narration():
    """Voice files, and the timeline they imply: a shot is stretched when its line runs long.
    Returns ([(file, start, duration)], {segment: (shot length, stretch factor)})."""
    files, plan, t = [], {}, 0.0
    for seg, base, lead, text in LINES:
        own = [os.path.join("audio/narration", seg + e) for e in (".wav", ".m4a", ".aiff", ".mp3")]
        own = [p for p in own if os.path.exists(p)]
        if own:
            f = own[0]
        else:
            f = os.path.join("audio/gen", seg + ".aiff")
            run(["say", "-v", VOICE, "-r", "190", "-o", f, text])
        d = duration(f)
        # s1 is the 3-second hook: its line may run a few tenths into the next shot's pause
        need = lead + d + (TAIL if seg != "s1" else -0.45)
        dur = max(base, -(-need * FPS // 1) / FPS)   # round up to a whole frame
        plan[seg] = (dur, dur / base)
        files.append((f, t + lead, d))
        print("  narration %s: %.2f s at %.2f, shot %.2f s%s (%s)" % (seg, d, t + lead, dur,
              " (stretched from %.1f)" % base if dur > base + 1e-6 else "", "your take" if own else "placeholder " + VOICE))
        t += dur
    return files, plan


# --------------------------------------------------------------------------- segments
K = 1.0   # stretch factor of the shot being built: caption times and motion scale with it

def seg(name, dur, inputs, graph):
    """inputs: list of ffmpeg input arg lists; graph must end in [v]."""
    out = os.path.join("out/seg", name + ".mp4")
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for i in inputs:
        cmd += i
    cmd += ["-filter_complex", graph, "-map", "[v]", "-t", "%.3f" % dur, "-r", str(FPS), "-c:v", "libx264", "-crf", "17",
            "-preset", "medium", "-pix_fmt", "yuv420p", out]
    run(cmd)
    print("  segment %s: %.2f s" % (name, duration(out)))
    return out

def still(p): return ["-loop", "1", "-framerate", str(FPS), "-i", p]
def frames(d): return ["-framerate", str(FPS), "-i", os.path.join(d, "%04d.png")]

def motion(idx, label, extra=""):
    """A rendered frame sequence, slowed down by K and holding its last frame."""
    return "[%d]%ssetpts=%.5f*PTS,fps=%d,tpad=stop_mode=clone:stop_duration=5[%s]" % (idx, extra, K, FPS, label)

def timed(idx, label, t0, t1, fade=0.35):
    """Fade a looped still (input idx) in at t0 and out at t1 (times of the unstretched shot)."""
    t0, t1 = t0 * K, t1 * K
    return ("[%d]format=rgba,fade=t=in:st=%.2f:d=%.2f:alpha=1,fade=t=out:st=%.2f:d=%.2f:alpha=1[%s]"
            % (idx, t0, fade, t1 - fade, fade, label))

def chain(base, layers):
    """Overlay labels in order on [base]; returns graph text ending in [v]."""
    g, cur = [], base
    for i, (lab, pos) in enumerate(layers):
        nxt = "v" if i == len(layers) - 1 else "o%d" % i
        g.append("[%s][%s]overlay=%s:shortest=0:eof_action=pass[%s]" % (cur, lab, pos, nxt))
        cur = nxt
    return ";".join(g)


def make_segments(P, plan):
    global K
    S = []
    # S1 hook: fast full spin
    dur, K = plan["s1"]
    S.append(seg("s1", dur, [still(P["bg"]), frames("frames/spin"), still(P["hook"])],
                 motion(1, "m") + ";[0][m]overlay=0:430[a];[a][2]overlay=0:0,format=yuv420p[v]"))
    # S2 slow orbit with three captions
    dur, K = plan["s2"]
    g = [timed(3, "c1", 0.2, 2.5), timed(4, "c2", 2.5, 4.8), timed(5, "c3", 4.8, 7.2)]
    g.append(motion(1, "orb", "scale=880:880,") + ";[0][orb]overlay=100:440[b]")
    g.append(chain("b", [("2", "0:0"), ("c1", "0:0"), ("c2", "0:0"), ("c3", "0:0")]))
    S.append(seg("s2", dur, [still(P["bg"]), frames("frames/orbit"), still(P["h_board"]), still(P["c_b1"]), still(P["c_b2"]), still(P["c_b3"])],
                 ";".join(g)))
    # Board tour: one still page per subcircuit, with a slow push-in on the whole frame
    for k, *_ in TOUR:
        dur, K = plan[k]
        n = int(round(dur * FPS))
        g = ("[1]format=rgba,fade=t=in:st=0:d=0.35:alpha=1[p];[0][p]overlay=0:0[v]")
        S.append(seg(k, dur, [still(P["bg"]), still(P[k])], g))
    # S3 assembly with cords and clamp bars, 11 s (frames are 1080 x 1200; lifted so the dark case reads)
    dur, K = plan["s3"]
    g = [timed(3, "c1", 0.2, 2.4), timed(6, "cc", 2.4, 5.7), timed(4, "c2", 5.7, 7.4), timed(5, "c3", 7.4, 11.2)]
    g.append(motion(1, "asm", "format=rgba,lutrgb=r='gammaval(0.62)':g='gammaval(0.62)':b='gammaval(0.62)',scale=954:1060,"))
    g.append("[0][asm]overlay=63:345[b]")
    g.append(chain("b", [("2", "0:0"), ("c1", "0:0"), ("cc", "0:0"), ("c2", "0:0"), ("c3", "0:0")]))
    S.append(seg("s3", dur, [still(P["bg"]), frames("frames/asm2"), still(P["h_asm"]), still(P["c_a1"]), still(P["c_a2"]), still(P["c_a3"]), still(P["c_ac"])],
                 ";".join(g)))
    # S4 isolation: board, LV tint, mains tint, slot, then the copper planes
    dur, K = plan["s4"]
    ins = [still(P["bg"]), still(P["h_iso"]), still(P["i0"]), still(P["i1"]), still(P["i2"]), still(P["i3"]), still(P["i4"]),
           still(P["c_i1"]), still(P["c_i2"]), still(P["c_i3"]), still(P["c_i4"])]
    g = [timed(2, "i0", 0.0, 6.4), timed(3, "i1", 0.5, 6.4), timed(4, "i2", 2.3, 6.4), timed(5, "i3", 4.1, 6.4), timed(6, "i4", 6.3, 9.8),
         timed(7, "c1", 0.5, 2.3), timed(8, "c2", 2.3, 4.1), timed(9, "c3", 4.1, 6.3), timed(10, "c4", 6.3, 9.8)]
    g.append(chain("0", [("1", "0:0"), ("i0", "0:0"), ("i1", "0:0"), ("i2", "0:0"), ("i3", "0:0"), ("i4", "0:0"),
                         ("c1", "0:0"), ("c2", "0:0"), ("c3", "0:0"), ("c4", "0:0")]))
    S.append(seg("s4", dur, ins, ";".join(g)))
    # S5 web page scrolling inside a phone outline
    dur, K = plan["s5"]
    web = os.path.join(PROJECT, "docs", "web-phone.png")
    g = ["[1]scale=640:-1,crop=640:1010:0:'min(ih-1010,1500*(1-cos(PI*min(t/%.3f,1)))/2)'[w]" % (4.2 * K),
         "[0][w]overlay=220:455[b]", timed(4, "c1", 0.2, 4.7),
         chain("b", [("2", "0:0"), ("3", "0:0"), ("c1", "0:0")])]
    S.append(seg("s5", dur, [still(P["bg"]), still(web), still(P["h_web"]), still(P["phone"]), still(P["c_w1"])], ";".join(g)))
    # S6 end card
    dur, K = plan["s6"]
    S.append(seg("s6", dur, [still(P["bg"]), still(P["end"])],
                 "[1]format=rgba,fade=t=in:st=0:d=0.4:alpha=1[e];[0][e]overlay=0:0,format=yuv420p[v]"))
    return S


# --------------------------------------------------------------------------- final
def final(segs, narr):
    lst = os.path.join("out/seg", "list.txt")
    open(lst, "w").write("".join("file '%s'\n" % os.path.abspath(s) for s in segs))
    silent = "out/seg/video.mp4"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent])
    total = duration(silent)
    music = [p for p in ("audio/music.mp3", "audio/music.m4a", "audio/music.wav") if os.path.exists(p)]
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", silent]
    for f, _, _ in narr:
        cmd += ["-i", f]
    n = len(narr)
    if music:
        cmd += ["-stream_loop", "-1", "-i", music[0]]
        mus = "[%d:a]aresample=48000,atrim=0:%.2f,volume=0.36[m0]" % (n + 1, total)
    else:
        # Placeholder: a quiet A-major pad. Replace with a licensed track at audio/music.mp3.
        tones = [110.0, 164.81, 220.0, 277.18, 329.63]
        src = "+".join("%.3f*sin(2*PI*%.2f*t)" % (0.2 / (i + 1) ** 0.5, f) for i, f in enumerate(tones))
        cmd += ["-f", "lavfi", "-i", "aevalsrc='(%s)*(0.75+0.25*sin(2*PI*0.18*t))':s=48000:d=%.2f" % (src, total)]
        mus = "[%d:a]lowpass=f=900,aecho=0.8:0.7:90:0.35,volume=0.5[m0]" % (n + 1)
    g = ["[%d:a]aresample=48000,aformat=channel_layouts=mono,adelay=%d:all=1[n%d]" % (i + 1, int(st * 1000), i) for i, (_, st, _) in enumerate(narr)]
    g.append("".join("[n%d]" % i for i in range(n)) + "amix=inputs=%d:normalize=0,apad=whole_dur=%.2f,volume=1.6,asplit[voice][key]" % (n, total))
    g.append(mus)
    g.append("[m0]afade=t=in:d=0.6,afade=t=out:st=%.2f:d=1.2[m1]" % (total - 1.2))
    g.append("[m1][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]")
    g.append("[voice][duck]amix=inputs=2:normalize=0,alimiter=limit=0.95[a]")
    out = "out/esp32-relay-b_vertical.mp4"
    cmd += ["-filter_complex", ";".join(g), "-map", "0:v", "-map", "[a]", "-t", "%.2f" % total, "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", out]
    run(cmd)
    print("final: %s  %.2f s  music: %s" % (out, duration(out), music[0] if music else "placeholder pad"))
    return out


if __name__ == "__main__":
    print("pages");      P = make_pages()
    print("narration");  N, PLAN = make_narration()
    print("segments");   S = make_segments(P, PLAN)
    final(S, N)
