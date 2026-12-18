#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gen_pcf.py > retention.pcf: design pins + every other pad as nc[k] (high-Z IO cell in retention_top).
Pads: tools/gf180_pads.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from gf180_pads import write_pcf  # noqa: E402

DESIGN = {
    47: ("rx", "RP2040 GP8 = UART1 TX"),
    46: ("uart_tx", "RP2040 GP9 = UART1 RX"),
    45: ("rst_n", "RP2040 GP10"),
}

write_pcf(DESIGN)
