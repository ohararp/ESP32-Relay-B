#!/usr/bin/env python3
"""Stand-in for the outlet's HTTP API, to work on the web page without hardware.

    python3 tools/mock_device.py [port]        then open http://localhost:8080/

Serves components/web_server/www and answers the /api/* calls with simulated
data (a load that cycles on and off). State changes are kept in memory only.
Add ?setup=1 behaviour with:  MOCK_SETUP=1 python3 tools/mock_device.py
"""
import json, math, os, sys, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

WWW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "components", "web_server", "www")
START = time.time()
SETUP = os.environ.get("MOCK_SETUP") == "1"

state = {
    "on": True, "tripped": False, "source": "button", "since": int(START) - 1200, "timer_end": 0,
    "settings": {"hostname": "relay-b-1a2b", "tz": "EST5EDT,M3.2.0/2,M11.1.0", "ntp": "pool.ntp.org",
                 "mqtt_uri": "", "mqtt_user": "", "mqtt_pass_set": False, "power_on": 2, "zc_enable": True,
                 "zc_lead_on_us": 8000, "zc_lead_off_us": 5000, "overload_a": 16.0, "overload_s": 10,
                 "price": 0.15, "log_period_min": 10, "restart_delay_s": 5, "min_off_s": 0,
                 "expect_w": 0, "expect_s": 10, "restarting": False},
    "sched": [{"enabled": i == 0, "days": 62 if i == 0 else 0, "hour": 7 if i == 0 else 0, "minute": 0,
               "on": i == 0} for i in range(8)],
    "cal": {"v_gain": 1.0, "i_gain": 1.0, "p_gain": 1.0},
    "oled": {"present": True, "lit": True, "policy": "auto", "timeout_s": 120},
    "files": {"2026-12-05.csv": 48213, "2026-12-06.csv": 20977, "daily.csv": 412, "events.csv": 1893},
}


def load_at(t):
    """Simulated load: on for 40 min of every hour, about 300 W with ripple.
    The cycle is anchored so that the load has been on for 20 min when the mock starts."""
    on = ((t - START + 1200) % 3600) < 2400
    watts = 300 + 40 * math.sin(t / 180.0) + 8 * math.sin(t / 7.0) if on else 0.0
    volts = 120.0 + 1.5 * math.sin(t / 900.0)
    return on, watts, volts, watts / volts / 0.97 if on else 0.0


def relay():
    left = max(0, int(state["timer_end"] - time.time())) if state["timer_end"] else 0
    if state["timer_end"] and not left:
        state.update(on=False, source="timer", since=int(time.time()), timer_end=0)
    return {"on": state["on"], "tripped": state["tripped"], "trip_cause": "overload" if state["tripped"] else "none",
            "trip_amps": 17.2 if state["tripped"] else 0, "zc": True, "source": state["source"],
            "start_wait_s": 0, "start_target": False, "min_off_left_s": 0, "crash_hold": False,
            "since": state["since"], "since_s": int(time.time()) - state["since"], "switches": 7, "timer_s": left}


def current():
    now = time.time()
    _, w, v, a = load_at(now)
    if not state["on"]:
        w, a = 0.0, 0.0
    return {"time_valid": True, "epoch": int(now), "iso": time.strftime("%Y-%m-%d %H:%M:%S"),
            "power_w": round(w, 1), "voltage_v": round(v, 1), "current_a": round(a, 3),
            "pf": 0.97 if w else 0.0, "freq_hz": 60.01, "mains": True, "energy_kwh": 123.456,
            "today_kwh": 1.234, "cost_today": round(1.234 * state["settings"]["price"], 2),
            "on_s_today": 15000, "load_seen": bool(w), "alarm_stuck": False, "alarm_no_load": False,
            "warn_zero_cross": False, "relay": relay()}


def series(rng):
    window = {"live": 7200, "day": 86400, "week": 7 * 86400}.get(rng, 7200)
    now = int(time.time())
    step = window // 720
    data = []
    for b in range(720):
        t = now - window + b * step + step // 2
        if rng == "week" and 300 < b < 330:
            continue  # a hole, as after a power cut
        _, w, v, a = load_at(t)
        data.append([t, round(w, 1), round(v, 1), round(a, 3)])
    return {"range": rng, "start": now - window, "end": now, "step_s": step, "data": data}


def events(since):
    now = int(time.time())
    ev, t = [], START - 1200 - 3600 * (int((START - 1200 - since) // 3600) + 1)
    while t < now:
        for off, on in ((0, 1), (2400, 0)):
            if since < t + off <= now:
                ev.append([int(t + off), on, "schedule"])
        t += 3600
    return {"now": now, "since": since, "on_at_since": load_at(since)[0], "on": state["on"], "events": ev}


def bringup():
    rows = [("psram", "Module memory (PSRAM)", "pass", "found"), ("flash", "Module flash", "pass", "16 MB"),
            ("eeprom", "EEPROM (U6)", "pass", "found"), ("rtc", "Clock chip (U4)", "pass", "found, time held"),
            ("oled", "Display on J7", "pass", "found"), ("sd", "microSD card", "pass", "mounted"),
            ("isr-cores", "Power interrupts on their core", "pass", "meter and zero-cross: core 1, relay timer: core 1 (want 1)"),
            ("task-cores", "Meter tasks on their core", "pass", "core 1 holds only the meter tasks"),
            ("zero-cross", "Zero-cross detector (ZC1)", "pass", "locked, pulse 1.48 ms, 0 refused"),
            ("frequency", "Mains frequency", "pass", "60.01 Hz"), ("voltage", "Meter: voltage", "pass", "120.9 V"),
            ("no-load", "Meter: reads zero with nothing drawn", "wait", "switch the relay off to check"),
            ("load", "Meter: power pulses with a load", "pass", "294.0 W: pulses reach the processor (U8)"),
            ("relay-timing", "Relay switched at a zero crossing", "pass", "last switch was timed"),
            ("clock", "Clock", "pass", "set"), ("wifi", "Wi-Fi", "pass", "-58 dBm"),
            ("temperature", "Board temperature", "pass", "34 C"), ("restart", "Last restart", "pass", "normal"),
            ("record", "Locked-in record", "wait", "none yet: lock in once every check passes on mains")]
    st = [r[2] for r in rows]
    return {"pass": st.count("pass"), "warn": st.count("warn"), "fail": st.count("fail"), "wait": st.count("wait"),
            "record": {"locked": False, "epoch": 0, "zc_width_us": 0, "noload_mw": 0, "voltage_dv": 0},
            "checks": [dict(zip(("id", "what", "status", "note"), r)) for r in rows]}


def health():
    return {"hostname": state["settings"]["hostname"], "version": "mock", "built": "Dec  6 2026 12:00:00",
            "idf": "v6.1.1", "slot": "ota_0", "uptime_s": int(time.time() - START) + 86400 * 3,
            "heap_free": 212000, "psram_free": 5900000, "ip": "192.168.1.57", "wifi_rssi": -58,
            "wifi_connected": not SETUP, "setup_mode": SETUP, "time_valid": True,
            "clock_source": "NTP", "rtc": False, "last_ntp": int(time.time()) - 1200, "sd_present": True, "sd_card": True,
            "sd_total": 31900000000, "sd_free": 31200000000, "ring_count": 60480, "ring_capacity": 131072,
            "mqtt_enabled": bool(state["settings"]["mqtt_uri"]), "mqtt_connected": False,
            "oled": state["oled"],
            "log": {"period_s": state["settings"].get("log_period_min", 10) * 60, "waiting": 37, "dropped": 0,
                    "writes": 431, "last_write": int(time.time()) - 290, "card_low": False},
            "zero_cross": {"locked": True, "width_us": 1480, "refused": 0, "refused_width_us": 0},
            "code_needed": True, "code_left_s": 0, "test_hooks": False,
            "cores": {"power": 1, "meter_isr": 1, "relay_timer": 1, "tasks": [
                {"name": n, "core": c, "prio": p, "stack_free": 1500} for n, c, p in [
                    ("esp_timer", 0, 22), ("httpd", 0, 5), ("ipc0", 0, 24), ("IDLE0", 0, 0), ("mdns", 0, 1),
                    ("mqtt_pub", 0, 4), ("mqtt_task", 0, 5), ("oled", 0, 3), ("sched", 0, 4), ("sys_evt", 0, 20),
                    ("tiT", 0, 18), ("Tmr Svc", 0, 1), ("ui", 0, 3), ("wifi", 0, 23),
                    ("bl0937", 1, 6), ("IDLE1", 1, 0), ("ipc1", 1, 24), ("meter", 1, 5)]]}}


def daily():
    days = [{"date": "2026-11-%02d" % d, "kwh": round(1.2 + 0.6 * math.sin(d), 3),
             "cost": round(0.15 * (1.2 + 0.6 * math.sin(d)), 2), "on_min": 300 + 20 * (d % 5)}
            for d in range(23, 31)]
    return {"days": days, "today": {"kwh": 1.234, "cost": 0.19, "on_min": 250}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if self.command != "GET":
            sys.stderr.write("%s %s\n" % (self.command, self.path))

    def reply(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def static(self, name, ctype):
        with open(os.path.join(WWW, name), "rb") as f:
            body = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self.static("index.html", "text/html")
        if u.path == "/measure":
            # For tools/render_web.sh: loads the page in a frame `w` pixels wide and
            # replaces itself with the page's full height, so a screenshot can fit it.
            body = ("<iframe id=f src=/ style='width:%dpx;height:900px;border:0'></iframe><script>"
                    "setTimeout(()=>{document.body.textContent='H='+"
                    "document.getElementById('f').contentDocument.documentElement.scrollHeight},3000)"
                    "</script>" % int(q.get("w", 1180))).encode()
        elif u.path == "/frame":
            # The page in a frame of exactly w x h pixels, enlarged to fill a window
            # `win` pixels wide (a headless browser window cannot be as narrow as a phone).
            w, h, win = int(q.get("w", 390)), int(q.get("h", 800)), int(q.get("win", 500))
            body = ("<body style='margin:0;overflow:hidden;background:#0d0d0d'><iframe src=/ style='width:%dpx;"
                    "height:%dpx;border:0;display:block;transform:scale(%.5f);transform-origin:0 0'></iframe>"
                    % (w, h, win / w)).encode()
        if u.path in ("/measure", "/frame"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            return self.wfile.write(body)
        if u.path in ("/app.js", "/chart.min.js"):
            return self.static(u.path[1:], "application/javascript")
        if u.path in ("/apple-touch-icon.png", "/icon-512.png"):
            return self.static(u.path[1:], "image/png")
        if u.path == "/icon.svg":
            return self.static("icon.svg", "image/svg+xml")
        if u.path == "/manifest.json":
            host = state["settings"]["hostname"]
            return self.reply({"name": host, "short_name": host, "start_url": "/", "display": "standalone",
                               "background_color": "#151515", "theme_color": "#f5c518",
                               "icons": [{"src": "/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"},
                                         {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png"}]})
        if u.path == "/logs":
            body = b"epoch,iso8601,relay,power_w,voltage_v,current_a,pf,energy_kwh,freq_hz\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/csv")
            self.send_header("Content-Disposition", 'attachment; filename="%s"' % q.get("name", "log.csv"))
            self.end_headers()
            return self.wfile.write(body)
        routes = {
            "/api/current": current, "/api/health": health, "/api/bringup": bringup, "/api/daily": daily,
            "/api/series": lambda: series(q.get("range", "live")),
            "/api/events": lambda: events(int(q.get("since", 0))),
            "/api/relay": lambda: {"relay": relay()},
            "/api/settings": lambda: state["settings"],
            "/api/schedule": lambda: {"entries": state["sched"]},
            "/api/cal": lambda: dict(state["cal"], voltage_v=current()["voltage_v"],
                                     current_a=current()["current_a"], power_w=current()["power_w"]),
            "/api/files": lambda: [{"name": n, "size": s} for n, s in state["files"].items()],
            "/api/wifi": lambda: {"ssid": "", "ap_ssid": "relay-b-1a2b", "setup_mode": SETUP,
                                  "connected": not SETUP, "ip": "192.168.4.1"},
            "/api/wifi/scan": lambda: [{"ssid": "HomeNet", "rssi": -48, "secure": True},
                                       {"ssid": "Guest \"cafe\" <b>", "rssi": -71, "secure": False}],
        }
        if u.path in routes:
            return self.reply(routes[u.path]())
        self.reply({"error": "not found"}, 404)

    def change(self):
        if not self.headers.get("X-Outlet"):
            self.reply({"error": "missing X-Outlet header"}, 403)
            return None
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b""
        try:
            return {k: v[0] for k, v in parse_qs(raw.decode(), keep_blank_values=True).items()}
        except UnicodeDecodeError:
            return {}

    def do_POST(self):
        u = urlparse(self.path)
        f = self.change()
        if f is None:
            return
        if u.path == "/api/relay":
            err = None
            if f.get("clear_trip") == "1":
                state["tripped"] = False
            if "timer" in f:
                m = int(float(f["timer"]))
                state["timer_end"] = time.time() + 60 * m if m > 0 else 0
                if m > 0:
                    state.update(on=True, source="timer", since=int(time.time()))
            if "on" in f:
                want = (not state["on"]) if f["on"] == "toggle" else f["on"] == "1"
                if want and state["tripped"]:
                    err = "Overload trip: clear it first"
                elif want != state["on"]:
                    state.update(on=want, source="web", since=int(time.time()))
                    if not want:
                        state["timer_end"] = 0
            out = {"relay": relay()}
            if err:
                out["error"] = err
            return self.reply(out)
        if u.path == "/api/settings":
            s = state["settings"]
            for k, v in f.items():
                if k == "mqtt_pass":
                    s["mqtt_pass_set"] = bool(v)
                elif k in s:
                    s[k] = type(s[k])(float(v)) if isinstance(s[k], (int, float)) and not isinstance(s[k], bool) \
                        else (v not in ("0", "")) if isinstance(s[k], bool) else v
            s["overload_a"] = min(float(s["overload_a"]), 20.0)  # as the firmware limits it
            return self.reply(s)
        if u.path == "/api/schedule":
            for i in range(8):
                if "e%d" % i in f:
                    en, days, h, m, on = [int(x) for x in f["e%d" % i].split(",")]
                    state["sched"][i] = {"enabled": bool(en), "days": days, "hour": h, "minute": m, "on": bool(on)}
            return self.reply({"entries": state["sched"]})
        if u.path == "/api/cal":
            c, cur = state["cal"], current()
            if f.get("reset") == "1":
                c.update(v_gain=1.0, i_gain=1.0, p_gain=1.0)
            for key, gain, reading in (("ref_v", "v_gain", "voltage_v"), ("ref_i", "i_gain", "current_a"),
                                       ("ref_p", "p_gain", "power_w")):
                if key in f and cur[reading] > 0:
                    c[gain] = round(c[gain] * float(f[key]) / cur[reading], 4)
            return self.reply(dict(c, voltage_v=cur["voltage_v"], current_a=cur["current_a"], power_w=cur["power_w"]))
        if u.path == "/api/oled":
            state["oled"].update({k: v for k, v in f.items() if k == "policy"})
            return self.reply(state["oled"])
        if u.path == "/api/wifi":
            return self.reply({"ok": True, "restarting": True, "hostname": state["settings"]["hostname"]})
        if u.path == "/api/time":
            return self.reply({"set": f.get("force") == "1", "time_valid": True,
                               "clock_source": "browser" if f.get("force") == "1" else "NTP",
                               "epoch": int(time.time())})
        if u.path in ("/api/energy/reset", "/api/restart", "/api/ota"):
            return self.reply({"ok": True, "restarting": u.path != "/api/energy/reset"})
        self.reply({"error": "not found"}, 404)

    def do_DELETE(self):
        u = urlparse(self.path)
        if self.change() is None:
            return
        name = parse_qs(u.query).get("name", [""])[0]
        ok = state["files"].pop(name, None) is not None
        self.reply({"ok": ok}, 200 if ok else 404)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    print("mock outlet on http://localhost:%d/  (Ctrl-C to stop)" % port)
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
