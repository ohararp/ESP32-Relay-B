#!/usr/bin/env python3
import json, collections, sys
d = json.load(open(sys.argv[1]))
v = d["violations"]
print("violations:", dict(collections.Counter((x["type"], x["severity"]) for x in v)))
seen = collections.Counter()
lim = int(sys.argv[2]) if len(sys.argv) > 2 else 8
for x in v:
    if x["severity"] != "error" and "--warn" not in sys.argv: continue
    seen[x["type"]] += 1
    if seen[x["type"]] <= lim:
        items = " | ".join(i["description"][:60] for i in x["items"]); pos = x["items"][0]["pos"]
        print(f'  {x["type"]:22s} {x["description"][:70]:70s} :: {items} @ ({pos["x"]:.1f},{pos["y"]:.1f})')
print("parity:", dict(collections.Counter(x["type"] for x in d["schematic_parity"])))
for x in d["schematic_parity"][:6]: print("  ", x["type"], "|", x["description"][:120])
print("unconnected:", len(d["unconnected_items"]))
nets = collections.Counter()
for x in d["unconnected_items"]:
    nets[x["description"].split("'")[1] if "'" in x["description"] else x["description"][:30]] += 1
print("  by net:", dict(nets))
