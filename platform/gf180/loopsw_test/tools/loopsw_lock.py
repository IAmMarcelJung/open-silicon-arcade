#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""loopsw_lock.py <bel.v3.txt> <pips.txt> <bitStreamSpec.bin> > ../syn/loop_paths.json: the paths every B_ADR bit of
RF_BEL takes in the blank fabric (all config bits 0: each mux passes its default input), as nextpnr wire names, per
loop net of rtl/loopsw_top.sv. syn/lock_route.py binds them before routing. Exit 1 unless the blank sources are
B_ADR = {BD0, BD3, B2_BEL, BD1, BD0}."""
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from loopsw_fasm import Fabric, ns, trace  # noqa: E402
from loopsw_map import B2_BEL, RF_BEL  # noqa: E402

NETS = {"B_ADR0": ("lsw_b0", "BD0"), "B_ADR4": ("lsw_b0", "BD0"), "B_ADR1": ("lsw_b1", "BD1"),
        "B_ADR3": ("lsw_b3", "BD3"), "B_ADR2": ("lsw_b2", None)}


def main():
    bel, pips, spec = sys.argv[1:4]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump({"modules": {}}, f)                  # no design: every BEL free
    fab = Fabric(bel, pips, spec, f.name)
    os.unlink(f.name)
    tile, z = RF_BEL.split("/")
    ports = fab.bels[tile, z][1]
    b2 = fab.bels[tuple(B2_BEL.split("."))][1]["O"]
    out = {}
    for q, (net, bd) in NETS.items():
        src, p = trace(fab, {}, ports[q])
        if src != (ports[bd] if bd else b2):
            sys.exit(f"loopsw_lock: blank {RF_BEL}.{q} <- {src}, want {bd or B2_BEL}")
        out.setdefault(net, []).append({"sink": q, "ns": round(ns(fab, p), 3), "wires": [f"{t}/{w}" for t, w in p]})
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
