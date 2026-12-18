#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""sram_clk.py <design.json>: connect a CLK port of every GF_SRAM_512x8 cell to the design clock (the net on most FF
CLK pins), in place, so nextpnr times the SRAM SetupHold arcs of sram_bels.py. The clock reaches the BEL over the
global-clock pseudo-pip: no fasm feature, the bitstream bits are those of an SRAM without the port."""
import json
import sys
from collections import Counter

SRAM = "GF_SRAM_512x8"
path = sys.argv[1]
d = json.load(open(path))
m = next(v for v in d["modules"].values() if v.get("attributes", {}).get("top"))
clks = Counter(c["connections"]["CLK"][0] for c in m["cells"].values() if "CLK" in c.get("connections", {}))
clk_bit = clks.most_common(1)[0][0]
n = 0
for c in m["cells"].values():
    if c["type"] == SRAM:
        c["connections"]["CLK"] = [clk_bit]
        c["port_directions"]["CLK"] = "input"
        n += 1
json.dump(d, open(path, "w"))
print(f"sram_clk: {n} SRAM cells, CLK = bit {clk_bit} ({clks[clk_bit]} CLK pins on it)")
