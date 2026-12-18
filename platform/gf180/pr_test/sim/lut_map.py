#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""lut_map.py <design_out.json>: the placed LUT columns of pr_test's 8 swappable LUTs = pico/pr_decode.py COL_LUTS."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pico"))
import pr_decode as pd  # noqa: E402

CELL = re.compile(r"u\.g_lut\[(\d+)\]\.lut$")
BEL = re.compile(r"X(\d+)Y(\d+)/")
cols = {}
for mod in json.load(open(sys.argv[1]))["modules"].values():
    for name, c in mod.get("cells", {}).items():
        m = CELL.match(name)
        if m:
            b = c["attributes"]["NEXTPNR_BEL"]
            x = int(BEL.match(b).group(1))
            cols[x] = cols.get(x, 0) | 1 << int(m.group(1))
            print("LUT %s at %s" % (m.group(1), b))
print("columns: %s" % " ".join("X%d=%02x" % kv for kv in sorted(cols.items())))
if cols != pd.COL_LUTS or sum(bin(v).count("1") for v in cols.values()) != pd.NLUT:
    sys.exit("MISMATCH with pr_decode.COL_LUTS %s" % pd.COL_LUTS)
print("LUT MAP OK")
