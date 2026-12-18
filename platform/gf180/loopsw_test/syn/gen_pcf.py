#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Marcel Jung
# SPDX-License-Identifier: Apache-2.0
"""gen_pcf.py [--scope] > loopsw_test.pcf | loopsw_scope.pcf: design pins + every other pad as nc[k] (high-Z IO cell in
loopsw_top). --scope: the same pins, two nc pads carry the probe copies (loopsw_top SCOPE = 1). Pads: tools/gf180_pads.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from gf180_pads import write_pcf  # noqa: E402

DESIGN = {
    47: ("rx", "RP2040 GP8 = UART1 TX"),
    46: ("uart_tx", "RP2040 GP9 = UART1 RX"),
    45: ("rst_n", "RP2040 GP10"),
    44: ("probe_a_p", "RP2040 GP11 = PWM5 B"),
    43: ("inject", "RP2040 GP12"),
    42: ("probe_b_p", "RP2040 GP13 = PWM6 B"),
}

# loopsw_top SCOPE = 1: nc[SCOPE_A_NC] / nc[SCOPE_B_NC] (Pmod J5 = Bank1, pin 5 = GND)
SCOPE = {
    27: "J5 pin 1 (Bank1): probe A copy (loopsw_top SCOPE = 1)",
    25: "J5 pin 2 (Bank1): probe B copy (loopsw_top SCOPE = 1)",
}

write_pcf(DESIGN, SCOPE if sys.argv[1:] == ["--scope"] else None)
