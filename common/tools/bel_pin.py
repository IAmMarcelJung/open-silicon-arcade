#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""bel_pin.py <design.json> <net>@<bel> ...: lock the cell that drives <net> (a synthesized yosys json, top module) to
<bel> (e.g. soc.qspi_sck@X1Y9/F) through the nextpnr BEL attribute; the json is rewritten in place. Fails unless
exactly one cell drives the net."""
import json
import sys

path, pins = sys.argv[1], sys.argv[2:]
d = json.load(open(path))
m = next(v for v in d["modules"].values() if v.get("attributes", {}).get("top"))
for pin in pins:
    net, bel = pin.split("@")
    bit = m["netnames"][net]["bits"][0]
    drv = [n for n, c in m["cells"].items()
           if any(c["port_directions"].get(p) == "output" and v == [bit] for p, v in c["connections"].items())]
    if len(drv) != 1:
        sys.exit(f"bel_pin: {net}: {len(drv)} drivers")
    m["cells"][drv[0]]["attributes"]["BEL"] = bel
    print(f"bel_pin: {net} driver {m['cells'][drv[0]]['type']} -> {bel}")
json.dump(d, open(path, "w"))
