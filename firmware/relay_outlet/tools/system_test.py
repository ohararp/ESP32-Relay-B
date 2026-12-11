#!/usr/bin/env python3
"""Guided system tests for the relay_outlet firmware, on the real board.

Walks the tests of the firmware README ("System tests") in their stage order,
lowest risk first. What can be checked over the network is checked by the
script; for everything else it shows which test to do, waits, and asks for the
result. A dated report is written at the end.

    tools/system_test.py relay-b-1a2b.local            # every stage, in order
    tools/system_test.py 192.168.1.57 --stage 1        # one stage
    tools/system_test.py 192.168.1.57 --test ST-13a    # one test
    tools/system_test.py 192.168.1.57 --checks         # only the board checks

The steps and the pass conditions are in the README; this script does not
repeat them in full. Standard library only.
"""
import argparse
import datetime
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

# Stage order as in the README ("Order of testing"). Keep the two in step.
STAGES = {
    1: ("USB only, mains cord unplugged",
        "ST-1a ST-3a ST-2d ST-12a ST-12b ST-12c ST-14d ST-4b ST-4c ST-4e ST-4d ST-11a"),
    2: ("USB only, generator leads on R20 and RZ3",
        "ST-13b ST-13c ST-3c ST-3b"),
    3: ("Mains, lid closed, 100 W lamp",
        "ST-13a ST-14a ST-14b ST-14c ST-7a ST-7c ST-6a ST-6b ST-8b ST-1c ST-1d ST-1f ST-4a ST-2a ST-2b ST-2c "
        "ST-2e ST-5a ST-5b ST-5c"),
    4: ("Mains, lid closed, 1500 W heater",
        "ST-3f ST-3e ST-3d ST-6c ST-1e ST-10b ST-10a ST-10c ST-9a ST-11c"),
    5: ("Scope on the low-voltage side, or USB connected while on mains",
        "ST-7b ST-9b ST-9c ST-1b"),
    6: ("A deliberate fault or the full rated current",
        "ST-8a ST-8c ST-3h ST-11b ST-3g"),
}

TITLES = {
    "ST-1a": "Which core runs what",
    "ST-1b": "Timing under load (scope)",
    "ST-1c": "Log is written once per period",
    "ST-1d": "No card, card put in, full card",
    "ST-1e": "Early writes: hold C, restart, midnight, download, trip",
    "ST-1f": "Power cut during logging",
    "ST-2a": "Relay and schedule with no network",
    "ST-2b": "Rejoins a late network; MQTT reconnects",
    "ST-2c": "Wi-Fi retry times are spread",
    "ST-2d": "Default power-up rule is 'As before'",
    "ST-2e": "24 hours without a network",
    "ST-3a": "Overload limit capped at 20 A",
    "ST-3b": "Over-current signal trips at once (generator)",
    "ST-3c": "No false over-current trip at 20 A pulse rate (generator)",
    "ST-3d": "Trip survives every kind of restart",
    "ST-3e": "Clearing a trip: button, page, MQTT",
    "ST-3f": "Real overload trip (heater, 5 A limit)",
    "ST-3g": "Real over-current, low-voltage source only",
    "ST-3h": "One hour at 16 A and at 20 A: temperatures",
    "ST-4a": "Health columns in the day log",
    "ST-4b": "Old and new day-file headers",
    "ST-4c": "Settings file: written, downloaded, copied to a second outlet",
    "ST-4d": "Settings restored from the card after damaged flash",
    "ST-4e": "Card nearly full: clean stop and resume",
    "ST-5a": "Stalled meter task: watchdog restart",
    "ST-5b": "Three stalls in a row: relay held off",
    "ST-5c": "Stalled pulse task: 'Meter fault' trip",
    "ST-6a": "Schedule catch-up after a power cut",
    "ST-6b": "No second catch-up after a manual switch",
    "ST-6c": "Catch-up does not clear a trip",
    "ST-7a": "Restart delay after a power cut",
    "ST-7b": "Restart delay starts again after a second interruption (USB connected)",
    "ST-7c": "Minimum off time",
    "ST-8a": "Contact stuck alarm (jumper across the contact)",
    "ST-8b": "No false contact-stuck alarm",
    "ST-8c": "Contact stuck alarm survives a restart, clears by itself",
    "ST-9a": "Energy total survives ten power cuts",
    "ST-9b": "Mains lost with USB connected: relay drive opens",
    "ST-9c": "Supply hold-up time (scope)",
    "ST-10a": "Overload trips on time while the current is not measured",
    "ST-10b": "No false trip near the limit",
    "ST-10c": "Voltage and power factor stay right",
    "ST-11a": "Coil hold: pulls in and holds (not in the code yet)",
    "ST-11b": "Coil hold: timing and noise (not in the code yet)",
    "ST-11c": "Coil hold: temperature (not in the code yet)",
    "ST-12a": "Setup network has a password, shown on the display",
    "ST-12b": "Upload, restore and network settings need the access code",
    "ST-12c": "Switching and reading need no code",
    "ST-13a": "Zero-cross pulse width of this board",
    "ST-13b": "Wide zero-cross pulses still lock (generator)",
    "ST-13c": "7 ms pulses are refused and reported (generator)",
    "ST-14a": "No-load reading; 'load drawing' / 'no load seen'",
    "ST-14b": "'No load' alarm",
    "ST-14c": "No false 'No load' alarm",
    "ST-14d": "No 'No load' alarm without mains",
}


class Outlet:
    def __init__(self, host, code=""):
        self.base = "http://" + host
        self.code = code

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as r:
            return json.load(r)

    def post(self, path, params=None, code=None):
        """Returns (status, body). A refusal is a result here, not an error."""
        headers = {"X-Outlet": "1", "Content-Type": "application/x-www-form-urlencoded"}
        use = self.code if code is None else code
        if use:
            headers["X-Outlet-Code"] = use
        data = urllib.parse.urlencode(params or {}).encode()
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status, r.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")


class Result:
    def __init__(self, test, status, note=""):
        self.test, self.status, self.note = test, status, note


def ask(test):
    """Ask the person for the outcome of a test done by hand."""
    while True:
        a = input("  Result for %s: [p]ass, [f]ail, [n]ot done, [q]uit? " % test).strip().lower()
        if a in ("p", "f", "n", "q"):
            break
    if a == "q":
        raise KeyboardInterrupt
    note = input("  Note (measured values, what was seen; Enter for none): ").strip()
    return Result(test, {"p": "pass", "f": "FAIL", "n": "not done"}[a], note)


def confirm(text):
    return input("  " + text + " [y/N] ").strip().lower() == "y"


# ---- Tests the script can check by itself -----------------------------------------------
def board_checks(o):
    b = o.get("/api/bringup")
    for c in b["checks"]:
        print("    %-5s %-38s %s" % (c["status"], c["what"], c["note"]))
    note = "%d pass, %d warning, %d fail, %d waiting" % (b["pass"], b["warn"], b["fail"], b["wait"])
    return Result("board checks", "FAIL" if b["fail"] else "pass", note)


def st_1a(o):
    c = o.get("/api/health")["cores"]
    on_power = sorted(t["name"] for t in c["tasks"] if t["core"] == c["power"])
    free = sorted(t["name"] for t in c["tasks"] if t["core"] < 0)
    stray = [n for n in on_power if n not in ("bl0937", "meter") and not n.startswith(("IDLE", "ipc"))]
    ok = (c["meter_isr"] == c["power"] and c["relay_timer"] == c["power"] and
          "bl0937" in on_power and "meter" in on_power and not stray)
    note = "interrupts: meter core %d, relay timer core %d; core %d: %s; any core: %s" % (
        c["meter_isr"], c["relay_timer"], c["power"], ", ".join(on_power), ", ".join(free) or "-")
    return Result("ST-1a", "pass" if ok else "FAIL", note)


def st_2d(o):
    print("  This passes only on an outlet whose flash was erased before loading the firmware.")
    rule = o.get("/api/settings")["power_on"]
    if not confirm("Was the flash erased, and nothing saved since?"):
        return Result("ST-2d", "not done", "power-up rule now %d (2 = as before)" % rule)
    return Result("ST-2d", "pass" if rule == 2 else "FAIL", "power-up rule %d (2 = as before)" % rule)


def st_3a(o):
    before = o.get("/api/settings")["overload_a"]
    status, _ = o.post("/api/settings", {"overload_a": 30})
    after = o.get("/api/settings")["overload_a"]
    o.post("/api/settings", {"overload_a": before})  # put it back
    ok = status == 200 and abs(after - 20.0) < 0.01
    note = "asked for 30 A, stored %.1f A; put back to %.1f A. Check the menu range by hand." % (after, before)
    return Result("ST-3a", "pass" if ok else "FAIL", note)


def st_12b(o):
    """Without a code and with a wrong one: refused, nothing changed. The right code is tried by hand."""
    if o.get("/api/health").get("setup_mode"):
        return Result("ST-12b", "not done", "the outlet is in setup mode, where no code is asked for")
    before = o.get("/api/settings")
    notes, ok = [], True
    for label, code in (("no code", ""), ("wrong code", "000000")):
        s1, _ = o.post("/api/settings", {"mqtt_uri": "mqtt://192.0.2.1:1883"}, code=code)
        s2, _ = o.post("/api/ota", {}, code=code)
        s3, _ = o.post("/api/settings/file", {}, code=code)
        ok = ok and s1 == 403 and s2 == 403 and s3 == 403
        notes.append("%s: settings %d, upload %d, restore %d" % (label, s1, s2, s3))
    unchanged = o.get("/api/settings")["mqtt_uri"] == before["mqtt_uri"]
    ok = ok and unchanged
    notes.append("MQTT setting %s" % ("unchanged" if unchanged else "CHANGED"))
    print("  " + "; ".join(notes))
    print("  Now by hand: hold B on the display's Network page, type the code under Device on the web page,")
    print("  and check that an upload, a restore and a change of the MQTT broker each work; then let the code")
    print("  run out (5 minutes) and check that they are refused again.")
    r = ask("ST-12b (the part done by hand)")
    if not ok:
        r.status = "FAIL"
    r.test = "ST-12b"
    r.note = "; ".join(notes) + ("; " + r.note if r.note else "")
    return r


def st_12c(o):
    notes, ok = [], True
    for path in ("/api/current", "/api/health", "/api/settings", "/api/schedule", "/api/cal", "/api/bringup"):
        try:
            o.get(path)
        except Exception as e:  # noqa: BLE001 - any failure is a failed read
            ok = False
            notes.append("%s: %s" % (path, e))
    if confirm("Switch the relay on and off again now (it clicks; anything plugged in is switched)?"):
        was = o.get("/api/current")["relay"]["on"]
        s1, _ = o.post("/api/relay", {"on": "toggle"}, code="")
        import time
        time.sleep(1.2)
        s2, _ = o.post("/api/relay", {"on": "1" if was else "0"}, code="")
        ok = ok and s1 == 200 and s2 == 200
        notes.append("relay toggled without a code: %d, %d" % (s1, s2))
    else:
        notes.append("relay not switched")
    return Result("ST-12c", "pass" if ok else "FAIL", "; ".join(notes) or "every page read without a code")


def st_13a(o):
    h = o.get("/api/health")
    z = h["zero_cross"]
    c = o.get("/api/current")
    ok = z["locked"] and 300 <= z["width_us"] < 5000 and 59.5 < c["freq_hz"] < 60.5
    note = "locked %s, pulse %.2f ms, %d refused, %.2f Hz" % (z["locked"], z["width_us"] / 1000, z["refused"],
                                                               c["freq_hz"])
    print("  " + note)
    print("  Also switch the relay once and check the page says nothing about 'not at a zero crossing'.")
    r = ask("ST-13a (relay switch logged as timed)")
    if not ok:
        r.status = "FAIL"
    r.test = "ST-13a"
    r.note = note + ("; " + r.note if r.note else "") + ". Write the pulse width into the README."
    return r


def st_14d(o):
    c = o.get("/api/current")
    if c["mains"]:
        return Result("ST-14d", "not done", "the mains is connected: this test is for USB power only")
    s = o.get("/api/settings")
    if not s["expect_w"]:
        print("  'Expect a load' is off. Set it (20 W, 10 s) under Settings, switch the relay on with button A,")
        print("  wait a minute, then run this test again.")
        return Result("ST-14d", "not done", "expect a load is off")
    ok = c["relay"]["on"] and not c["alarm_no_load"]
    return Result("ST-14d", "pass" if ok else "FAIL",
                  "relay %s, no-load alarm %s, mains absent" % ("on" if c["relay"]["on"] else "OFF: switch it on",
                                                                 c["alarm_no_load"]))


AUTO = {"ST-1a": st_1a, "ST-2d": st_2d, "ST-3a": st_3a, "ST-12b": st_12b, "ST-12c": st_12c, "ST-13a": st_13a,
        "ST-14d": st_14d}


def run_test(o, test):
    print("\n%s  %s" % (test, TITLES.get(test, "")))
    if test in AUTO:
        try:
            r = AUTO[test](o)
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001 - report and carry on with the next test
            r = Result(test, "FAIL", "the script could not run it: %s" % e)
        print("  -> %s  %s" % (r.status, r.note))
        return r
    print("  By hand: steps and pass condition under %s in the README, section 'System tests'." % test)
    return ask(test)


def write_report(path, host, health, results):
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = ["# System test report", "",
             "Outlet `%s`, firmware %s (%s), %s." % (host, health.get("version", "?"), health.get("built", "?"), now),
             "", "| Test | Result | Note |", "|---|---|---|"]
    for r in results:
        lines.append("| %s | %s | %s |" % (r.test, r.status, r.note.replace("|", "/")))
    failed = [r.test for r in results if r.status == "FAIL"]
    lines += ["", "%d tests: %d pass, %d fail, %d not done." % (
        len(results), sum(r.status == "pass" for r in results), len(failed),
        sum(r.status == "not done" for r in results))]
    if failed:
        lines.append("Failed: " + ", ".join(failed) + ". Do not go on to the next stage.")
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")
    print("\nReport written to " + path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("host", help="the outlet's address or its .local name")
    ap.add_argument("--stage", type=int, choices=sorted(STAGES), help="run one stage")
    ap.add_argument("--test", help="run one test, e.g. ST-13a")
    ap.add_argument("--checks", action="store_true", help="only show the board checks")
    ap.add_argument("--code", default="", help="access code from the display, for requests that need it")
    ap.add_argument("--out", help="report file (default: system-test-<date>.md in this folder)")
    a = ap.parse_args()

    o = Outlet(a.host, a.code)
    try:
        health = o.get("/api/health")
    except Exception as e:  # noqa: BLE001
        sys.exit("Cannot reach the outlet at %s: %s" % (a.host, e))
    print("Outlet %s, firmware %s (%s)" % (health["hostname"], health["version"], health["built"]))
    if health.get("test_hooks"):
        print("This is a TEST-HOOK build: for ST-5a to ST-5c only.")

    results = []
    try:
        print("\nBoard checks")
        results.append(board_checks(o))
        if a.checks:
            return
        if a.test:
            name = a.test.strip()
            tests = [(None, [name[:3].upper() + name[3:].lower()])]
        else:
            stages = [a.stage] if a.stage else sorted(STAGES)
            tests = [(s, STAGES[s][1].split()) for s in stages]
        for stage, ids in tests:
            if stage:
                print("\n=== Stage %d: %s ===" % (stage, STAGES[stage][0]))
                if not confirm("Is the outlet set up for this stage?"):
                    break
            for t in ids:
                results.append(run_test(o, t))
            if stage and any(r.status == "FAIL" for r in results):
                print("\nA test has failed: the next stage is not started.")
                break
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
    finally:
        if results and not a.checks:
            out = a.out or "system-test-%s.md" % datetime.datetime.now().strftime("%Y%m%d-%H%M")
            write_report(out, a.host, health, results)


if __name__ == "__main__":
    main()
