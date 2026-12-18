#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gl_prims.py <prims.v> > simprims.v: the LUT / carry / FF models of the fabric's prims.v that a post-synthesis
bounce netlist uses, plus a plain IO pad (tb_bounce_top.sv brings Global_Clock and WARMBOOT)."""
import re
import sys

CELLS = {"LUT1", "LUT2", "LUT3", "LUT4", "LUT4_HA", "LUTFF", "LUTFF_E", "LUTFF_SR", "LUTFF_SS", "LUTFF_ESR", "LUTFF_ESS"}
src = open(sys.argv[1]).read()
for m in re.finditer(r"(?ms)^module (\w+).*?^endmodule", src):
    if m.group(1) in CELLS:
        print(m.group(0) + "\n")
print("module IO_1_bidirectional_frame_config_pass (input CLK, T, I, output Q, O, inout PAD);\n"
      "  assign PAD = T ? 1'bz : I;\n  assign O = PAD;\nendmodule")
