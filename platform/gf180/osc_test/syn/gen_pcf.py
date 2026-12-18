#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gen_pcf.py > osc_test.pcf: design pins + every other pad as nc[k] (high-Z IO cell in osc_test_top).
Pads: tools/gf180_pads.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from gf180_pads import write_pcf  # noqa: E402

DESIGN = {
    47: ("kick", "RP2040 GP8"),
    46: ("uart_tx", "RP2040 GP9 = UART1 RX"),
    45: ("rst_n", "RP2040 GP10"),
    44: ("mul_gp", "RP2040 GP11 = PWM5 B"),
    43: ("inject", "RP2040 GP12"),
    42: ("rf_gp", "RP2040 GP13 = PWM6 B"),
    41: ("mul_la", "J13.1 Bank3"),
    39: ("rf_la", "J13.2 Bank3"),
    37: ("mul_smp", "J13.3 Bank3"),
    35: ("rf_smp", "J13.4 Bank3"),
}

write_pcf(DESIGN)
